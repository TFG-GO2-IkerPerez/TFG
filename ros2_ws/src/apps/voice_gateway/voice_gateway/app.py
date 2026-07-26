from __future__ import annotations

from copy import deepcopy
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from threading import Event as ThreadEvent, RLock
from time import perf_counter
from typing import Annotated, Any, AsyncIterator, Callable, Optional, TypeVar
import asyncio
import json
import os
import secrets

from fastapi import FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from intent_parser import RuleIntentParser
from intent_parser.reference_catalog import station_pose
from intent_parser.speech_aid import interpret as _speech_aid_interpret
from safety_supervisor import SafetySupervisor
from task_manager import TaskManager

from .activity_store import ActivityStore
from .asr import TranscriptionCancelled, build_transcriber, transcriber_status
from .config import GatewaySettings, get_settings
from .dialogue_manager import DialogueManager
from .observability import (
    MetricsStore,
    build_command_id,
    build_run_id,
    diagnostics_bundle_path,
)
from .hri_queue import HriCommandLedger, InvalidTransition
from .hardware_confirmation_flow import (
    HardwareConfirmationCoordinator,
    HardwareConfirmationResult,
)
from .go2_bridge_events import (
    GO2_BRIDGE_STATUS_TOPIC,
    Go2BridgeStateMonitor,
    Go2BridgeStateStore,
)
from .motion_safety_events import (
    MOTION_SAFETY_STATE_TOPIC,
    MotionSafetyStateMonitor,
    MotionSafetyStateStore,
)
from .perception_events import (
    PERCEPTION_HEALTH_TOPIC,
    PERCEPTION_INVENTORY_TOPIC,
    PerceptionHealthMonitor,
    PerceptionHealthStore,
    PerceptionInventoryMonitor,
    PerceptionInventoryStore,
    utc_now_iso,
)
from .perceived_objects import human_object_label, perception_parameters
from .response_planner import DialogueResponsePlanner
from .ros_client import RosOrchestratorClient
from .runtime_events import (
    ACTION_STATE_TOPIC,
    BUSY_PHASES,
    RuntimeActionStateMonitor,
    RuntimeActionStateStore,
    TERMINAL_PHASES,
)
from .scan_first import (
    ScanEvidenceError,
    ScanReviewStore,
    SimulationInventoryRevisionStore,
    correlate_hardware_scan_evidence,
    decision_payload,
    inventory_age_seconds,
    inventory_evidence_id,
    scan_gate_decision,
)
from .semantic_interpreter import (
    SemanticInterpreter,
    build_semantic_context_snapshot,
    canonical_text_from_candidate,
    normalize_contextual_asr_text,
    object_phrase_from_payload,
)
from .tts import TTSCancelled, TTSService


class TextCommandRequest(BaseModel):
    text: str
    auto_confirm: bool = False
    confirmation_count: Optional[int] = None
    source: str = "text"
    allow_preempt: bool = False
    parameter_overrides: Optional[dict[str, Any]] = None
    hardware_challenge_id: Optional[str] = None
    hardware_confirm: bool = False


class ScanReviewRequest(BaseModel):
    scan_coverage_complete: bool
    operator_accepted: bool
    reason: str = ""


class OperatorObjectRegistrationRequest(BaseModel):
    object_class: str
    label: str
    color: Optional[str] = None
    aliases: tuple[str, ...] = ()
    presence_confirmed: bool = False


class QueueCancelRequest(BaseModel):
    entry_id: int


class PreviewTextRequest(BaseModel):
    text: str
    source: str = "preview_text"


class EnvironmentUpdateRequest(BaseModel):
    name: str
    x_m: float
    y_m: float
    source: str = "manual"
    kind: str = "semantic_zone"
    confidence: float = 1.0
    validated: bool = True


class AssistantSuggestionRequest(BaseModel):
    context: str = "idle"
    object_class: Optional[str] = None


class DialogueTurnRequest(BaseModel):
    text: str
    session_id: str = "default"
    source: str = "dialogue"


class SemanticInterpretRequest(BaseModel):
    text: str
    source: str = "semantic_interpret"
    language: Optional[str] = None


class DialogueExecuteRequest(BaseModel):
    session_id: str = "default"
    expected_command_text: str
    explicit_confirm: bool = False
    double_confirm: bool = False
    hardware_challenge_id: Optional[str] = None
    hardware_confirm: bool = False
    source: str = "dialogue_handoff"


class TextToSpeechRequest(BaseModel):
    text: str


@dataclass
class _HardwareBrowserCapability:
    """Server-side identity for one browser's short-lived hardware challenge."""

    request_token: str
    coordinator: HardwareConfirmationCoordinator
    expires_at: float


class VoiceWorkCancelled(RuntimeError):
    def __init__(self, kind: str, reason: str) -> None:
        super().__init__(f"{kind} cancelado: {reason}")
        self.kind = kind
        self.reason = reason


class VoiceWorkTimeout(RuntimeError):
    def __init__(self, kind: str, timeout_seconds: float) -> None:
        super().__init__(f"{kind} excedio {timeout_seconds:.2f} s")
        self.kind = kind
        self.timeout_seconds = timeout_seconds


class VoiceChannelBusy(RuntimeError):
    pass


@dataclass
class _VoiceOperation:
    operation_id: int
    kind: str
    cancel_event: ThreadEvent
    cancelled: asyncio.Event
    cancel_reason: str | None = None


class VoiceWorkCoordinator:
    """Own one half-duplex backend operation without occupying the event loop."""

    def __init__(self) -> None:
        self._next_operation_id = 1
        self._active: _VoiceOperation | None = None

    def begin(self, kind: str) -> _VoiceOperation:
        active = self._active
        if active is not None and not active.cancelled.is_set():
            if kind == "tts" and active.kind == "asr":
                raise VoiceChannelBusy("ASR activo; TTS omitido por half-duplex.")
            self._cancel(active, f"superseded_by_{kind}")
        operation = _VoiceOperation(
            operation_id=self._next_operation_id,
            kind=kind,
            cancel_event=ThreadEvent(),
            cancelled=asyncio.Event(),
        )
        self._next_operation_id += 1
        self._active = operation
        return operation

    def cancel_active(self, reason: str) -> bool:
        active = self._active
        if active is None or active.cancelled.is_set():
            return False
        self._cancel(active, reason)
        return True

    def finish(self, operation: _VoiceOperation) -> None:
        if self._active is operation:
            self._active = None

    @staticmethod
    def _cancel(operation: _VoiceOperation, reason: str) -> None:
        operation.cancel_reason = operation.cancel_reason or reason
        operation.cancel_event.set()
        operation.cancelled.set()


_VoiceResult = TypeVar("_VoiceResult")


async def _wait_for_disconnect(request: Request) -> None:
    while not await request.is_disconnected():
        await asyncio.sleep(0.025)


def _consume_detached_future(future: asyncio.Future[object]) -> None:
    try:
        future.exception()
    except asyncio.CancelledError:
        return
    except Exception:
        return


async def _run_blocking_voice_work(
    *,
    coordinator: VoiceWorkCoordinator,
    kind: str,
    request: Request,
    timeout_seconds: float,
    work: Callable[[ThreadEvent], _VoiceResult],
) -> _VoiceResult:
    operation = coordinator.begin(kind)
    loop = asyncio.get_running_loop()
    worker = loop.run_in_executor(None, work, operation.cancel_event)
    cancelled = asyncio.create_task(operation.cancelled.wait())
    disconnected = asyncio.create_task(_wait_for_disconnect(request))
    try:
        done, _pending = await asyncio.wait(
            {worker, cancelled, disconnected},
            timeout=timeout_seconds,
            return_when=asyncio.FIRST_COMPLETED,
        )
        if cancelled in done:
            raise VoiceWorkCancelled(kind, operation.cancel_reason or "cancelled")
        if disconnected in done:
            coordinator.cancel_active("client_disconnected")
            raise VoiceWorkCancelled(kind, "client_disconnected")
        if worker in done:
            return worker.result()
        coordinator.cancel_active("timeout")
        raise VoiceWorkTimeout(kind, timeout_seconds)
    except asyncio.CancelledError:
        coordinator.cancel_active("request_cancelled")
        raise
    finally:
        cancelled.cancel()
        disconnected.cancel()
        coordinator.finish(operation)
        if not worker.done():
            worker.add_done_callback(_consume_detached_future)


ACTION_CONTRACT: tuple[dict[str, object], ...] = (
    {
        "action": "stop",
        "target": "system",
        "examples": ["robot para", "stop"],
        "safety": "always_allowed",
        "adapter": "emergency_stop_or_runtime_stop",
    },
    {
        "action": "move_forward",
        "target": "base",
        "examples": ["robot, avanza medio metro", "avanza 1 metro"],
        "safety": "bounded_distance",
        "adapter": "go2_velocity_or_mock",
    },
    {
        "action": "move_backward",
        "target": "base",
        "examples": ["robot, retrocede medio metro", "atras 1 metro"],
        "safety": "bounded_distance",
        "adapter": "go2_velocity_or_mock",
    },
    {
        "action": "turn_left",
        "target": "base",
        "examples": ["gira izquierda 45 grados"],
        "safety": "bounded_turn",
        "adapter": "go2_yaw_or_mock",
    },
    {
        "action": "turn_right",
        "target": "base",
        "examples": ["gira derecha 45 grados"],
        "safety": "bounded_turn",
        "adapter": "go2_yaw_or_mock",
    },
    {
        "action": "go_to_pose",
        "target": "base",
        "examples": ["navega a x 1 y 2", "ve a la zona de inspeccion"],
        "safety": "requires_confirmation",
        "adapter": "nav2/NavigateToPose",
    },
    {
        "action": "return_home",
        "target": "base",
        "examples": ["vuelve al origen", "return home"],
        "safety": "requires_confirmation",
        "adapter": "nav2/NavigateToPose(home)",
    },
    {
        "action": "approach_marker",
        "target": "base",
        "examples": ["acercate al marcador aruco 23"],
        "safety": "requires_confirmation",
        "adapter": "aruco_pose_to_nav2_goal",
    },
    {
        "action": "patrol_route",
        "target": "base",
        "examples": ["patrulla la ruta de inspeccion", "haz una ronda de seguridad"],
        "safety": "requires_confirmation",
        "adapter": "nav2/sequential_NavigateToPose",
    },
    {
        "action": "patrol_hazardous_zones",
        "target": "base",
        "examples": ["patrulla las zonas peligrosas", "haz ronda de riesgo"],
        "safety": "requires_confirmation",
        "adapter": "nav2/sequential_NavigateToPose(hazardous_zones)",
    },
    {
        "action": "explore_environment",
        "target": "base",
        "examples": ["explora el laboratorio", "mapea el entorno"],
        "safety": "requires_confirmation",
        "adapter": "nav2/sequential_NavigateToPose(scripted_exploration_mock)",
    },
    {
        "action": "guided_demo_route",
        "target": "task",
        "examples": [
            "inicia la ruta guiada de objetos",
            "haz la demo guiada de capacidades",
        ],
        "safety": "requires_confirmation",
        "adapter": "nav2/guided_waypoints_waiting_for_user_choice",
    },
    {
        "action": "continue_guided_route",
        "target": "task",
        "examples": ["siguiente objetivo", "continua el recorrido"],
        "safety": "requires_active_guided_route",
        "adapter": "nav2/guided_waypoints_next",
    },
    {
        "action": "emergency_abort_to_safe_zone",
        "target": "system",
        "examples": ["aborta emergencia a zona segura", "parada segura"],
        "safety": "always_allowed_priority_preempt",
        "adapter": "cancel_nav2_clear_queues_stop_cmd_vel_then_safe_zone",
    },
    {
        "action": "inspect_hazard_zone",
        "target": "task",
        "examples": ["inspecciona el vertido peligroso"],
        "safety": "requires_confirmation",
        "adapter": "nav2_to_hazard_zone_then_camera_mock",
    },
    {
        "action": "find_visual_target",
        "target": "task",
        "examples": ["busca el punto amarillo", "ve al objeto amarillo"],
        "safety": "requires_confirmation",
        "adapter": "camera/color_target_mock_to_nav2_goal",
    },
    {
        "action": "go_to_charging_station",
        "target": "base",
        "examples": ["ve a la estacion de carga", "recarga bateria"],
        "safety": "requires_confirmation",
        "adapter": "nav2/NavigateToPose(charging_station)",
    },
    {
        "action": "report_status",
        "target": "system",
        "examples": ["robot, estado", "diagnostico"],
        "safety": "read_only",
        "adapter": "runtime_status_snapshot",
    },
    {
        "action": "inspect_marker",
        "target": "task",
        "examples": ["inspecciona el marcador 23"],
        "safety": "requires_confirmation",
        "adapter": "aruco_pose_to_moveit_basic_inspection",
    },
    {
        "action": "pick_marker_object",
        "target": "task",
        "examples": ["recoge la muestra del marcador aruco 23"],
        "safety": "requires_confirmation",
        "adapter": "aruco_pose_to_moveit_basic_pick_mock",
    },
    {
        "action": "push_object",
        "target": "task",
        "examples": ["empuja suavemente la pelota naranja"],
        "safety": "bounded_soft_object_contact",
        "adapter": "bounded_contact_mock_then_real_closed_loop_future",
    },
    {
        "action": "grasp_object",
        "target": "arm",
        "examples": ["coge la botella verde", "sujeta el objeto blando"],
        "safety": "requires_confirmation_and_validated_object",
        "adapter": "moveit_d1_grasp_mock",
    },
    {
        "action": "press_button",
        "target": "arm",
        "examples": ["pulsa el boton rojo"],
        "safety": "requires_confirmation_and_known_demo_button",
        "adapter": "moveit_d1_press_mock",
    },
    {
        "action": "arm_ready",
        "target": "arm",
        "examples": ["prepara brazo"],
        "safety": "requires_confirmation",
        "adapter": "moveit_d1_basic_action_mock",
    },
    {
        "action": "arm_stow",
        "target": "arm",
        "examples": ["recoge brazo"],
        "safety": "requires_confirmation",
        "adapter": "moveit_d1_basic_action_mock",
    },
    {
        "action": "gripper_open",
        "target": "arm",
        "examples": ["abre pinza"],
        "safety": "requires_confirmation",
        "adapter": "moveit_d1_basic_action_mock",
    },
    {
        "action": "gripper_close",
        "target": "arm",
        "examples": ["cierra pinza"],
        "safety": "requires_confirmation",
        "adapter": "moveit_d1_basic_action_mock",
    },
    {
        "action": "take_snapshot",
        "target": "vision",
        "examples": ["saca una foto", "captura camara externa"],
        "safety": "read_only",
        "adapter": "camera_snapshot",
    },
)

LAB_MARKERS: tuple[dict[str, object], ...] = (
    {
        "id": 23,
        "label": "Estacion de inspeccion critica",
        "physical_label": "TFG-23 INSPECCION",
        "initial_use": "deteccion visual, snapshot y registro de evidencia",
        "future_use": "aproximacion corta cuando exista pose ArUco -> map validada",
    },
    {
        "id": 32,
        "label": "Checkpoint conocido",
        "physical_label": "TFG-32 CHECKPOINT",
        "initial_use": "etiqueta manual de referencia dentro del area de pruebas",
        "future_use": "destino local con mapa real y geofence medido",
    },
    {
        "id": 40,
        "label": "Zona de material peligroso",
        "physical_label": "TFG-40 RIESGO",
        "initial_use": "inspeccion visual de zona etiquetada sin aproximacion autonoma",
        "future_use": "inspeccion con standoff tras validar camara, TF y Nav2 real",
    },
)

D1_HARDWARE_BLOCKED = (
    "bloqueado permanentemente: D1 es exclusivamente de simulacion; "
    "no se conecta ni actua en Go2 real"
)


LAB_ACTION_PROFILES: dict[str, dict[str, str]] = {
    "stop": {
        "simulation": "ejecutable",
        "lab_safe": "permitido como flujo logico de parada",
        "lab_micro": "permitido y auditado; primer comando a validar con canal real",
    },
    "report_status": {
        "simulation": "ejecutable",
        "lab_safe": "permitido",
        "lab_micro": "permitido",
    },
    "take_snapshot": {
        "simulation": "camara mock sensor_msgs/Image",
        "lab_safe": "permitido si existe topico de camara real o bridge host",
        "lab_micro": "permitido",
    },
    "move_forward": {
        "simulation": "ejecutable por /cmd_vel y /odom",
        "lab_safe": "bloqueado aunque se reconozca la intencion",
        "lab_micro": "habilitable con TFG_GO2_REAL_MOTION_ENABLE=1 para <=0.20 m",
    },
    "move_backward": {
        "simulation": "ejecutable por /cmd_vel y /odom",
        "lab_safe": "bloqueado aunque se reconozca la intencion",
        "lab_micro": "habilitable con TFG_GO2_REAL_MOTION_ENABLE=1 para <=0.10 m",
    },
    "turn_left": {
        "simulation": "ejecutable por /cmd_vel angular",
        "lab_safe": "bloqueado",
        "lab_micro": "habilitable con TFG_GO2_REAL_MOTION_ENABLE=1 para <=15 grados",
    },
    "turn_right": {
        "simulation": "ejecutable por /cmd_vel angular",
        "lab_safe": "bloqueado",
        "lab_micro": "habilitable con TFG_GO2_REAL_MOTION_ENABLE=1 para <=15 grados",
    },
    "go_to_pose": {
        "simulation": "ejecutable por Nav2 sobre mapa semantico",
        "lab_safe": "bloqueado sin mapa real ni TF estable",
        "lab_micro": "habilitable con TFG_GO2_REAL_NAV_ENABLE=1 y mapa/geofence real",
    },
    "return_home": {
        "simulation": "Nav2 a zona segura",
        "lab_safe": "bloqueado como navegacion",
        "lab_micro": "habilitable con TFG_GO2_REAL_NAV_ENABLE=1 y zona home real",
    },
    "go_to_charging_station": {
        "simulation": "Nav2 a estacion semantica",
        "lab_safe": "bloqueado",
        "lab_micro": "no usar hasta mapa real",
    },
    "patrol_route": {
        "simulation": "secuencia Nav2",
        "lab_safe": "bloqueado",
        "lab_micro": "fuera de la primera prueba fisica",
    },
    "patrol_hazardous_zones": {
        "simulation": "secuencia Nav2 de riesgo",
        "lab_safe": "bloqueado",
        "lab_micro": "fuera de la primera prueba fisica",
    },
    "explore_environment": {
        "simulation": "ruta semantica mock o nodo frontier opcional",
        "lab_safe": "bloqueado; primero solo observabilidad y rosbag",
        "lab_micro": "habilitable con TFG_GO2_REAL_NAV_ENABLE=1 tras validar SLAM/mapa",
    },
    "guided_demo_route": {
        "simulation": "Nav2 por objetivos con pausa y eleccion del usuario",
        "lab_safe": "bloqueado",
        "lab_micro": "bloqueado hasta mapa real y objetos fisicos validados",
    },
    "continue_guided_route": {
        "simulation": "avanza al siguiente objetivo del recorrido activo",
        "lab_safe": "bloqueado",
        "lab_micro": "bloqueado hasta mapa real y recorrido validado",
    },
    "approach_marker": {
        "simulation": "ArUco mock -> Nav2",
        "lab_safe": "bloqueado; se permite detectar/registrar marcador",
        "lab_micro": "habilitable con TFG_GO2_REAL_NAV_ENABLE=1 y pose ArUco calibrada",
    },
    "inspect_marker": {
        "simulation": "Nav2 + inspeccion mock",
        "lab_safe": "bloqueado como movimiento; usar snapshot del marcador",
        "lab_micro": "habilitable con TFG_GO2_REAL_NAV_ENABLE=1 y aproximacion validada",
    },
    "find_visual_target": {
        "simulation": "objetivo amarillo mock -> Nav2",
        "lab_safe": (
            "bloqueado como movimiento; YOLO26 y ArUco pueden detectar y "
            "registrar, pero aun no autorizan aproximacion"
        ),
        "lab_micro": "habilitable con detector real o ArUco validado",
    },
    "inspect_hazard_zone": {
        "simulation": "Nav2 + camara mock",
        "lab_safe": "bloqueado; solo etiquetar y fotografiar",
        "lab_micro": "habilitable con TFG_GO2_REAL_NAV_ENABLE=1, mapa y standoff",
    },
    "pick_marker_object": {
        "simulation": "Nav2 + agarre D1 mock",
        "lab_safe": D1_HARDWARE_BLOCKED,
        "lab_micro": D1_HARDWARE_BLOCKED,
        "lab_mapped": D1_HARDWARE_BLOCKED,
        "lab_arm": D1_HARDWARE_BLOCKED,
        "lab_full": D1_HARDWARE_BLOCKED,
    },
    "push_object": {
        "simulation": "contacto suave mock explicito sobre pelota/objeto blando",
        "lab_safe": "bloqueado",
        "lab_micro": "bloqueado hasta control de contacto cerrado y zona despejada",
    },
    "grasp_object": {
        "simulation": "agarre D1/MoveIt mock sobre objeto validado",
        "lab_safe": D1_HARDWARE_BLOCKED,
        "lab_micro": D1_HARDWARE_BLOCKED,
        "lab_mapped": D1_HARDWARE_BLOCKED,
        "lab_arm": D1_HARDWARE_BLOCKED,
        "lab_full": D1_HARDWARE_BLOCKED,
    },
    "press_button": {
        "simulation": "pulsado D1/MoveIt mock sobre boton de demostracion",
        "lab_safe": D1_HARDWARE_BLOCKED,
        "lab_micro": D1_HARDWARE_BLOCKED,
        "lab_mapped": D1_HARDWARE_BLOCKED,
        "lab_arm": D1_HARDWARE_BLOCKED,
        "lab_full": D1_HARDWARE_BLOCKED,
    },
    "arm_ready": {
        "simulation": "D1 mock visible en RViz",
        "lab_safe": D1_HARDWARE_BLOCKED,
        "lab_micro": D1_HARDWARE_BLOCKED,
        "lab_mapped": D1_HARDWARE_BLOCKED,
        "lab_arm": D1_HARDWARE_BLOCKED,
        "lab_full": D1_HARDWARE_BLOCKED,
    },
    "arm_stow": {
        "simulation": "D1 mock visible en RViz",
        "lab_safe": D1_HARDWARE_BLOCKED,
        "lab_micro": D1_HARDWARE_BLOCKED,
        "lab_mapped": D1_HARDWARE_BLOCKED,
        "lab_arm": D1_HARDWARE_BLOCKED,
        "lab_full": D1_HARDWARE_BLOCKED,
    },
    "gripper_open": {
        "simulation": "pinza mock",
        "lab_safe": D1_HARDWARE_BLOCKED,
        "lab_micro": D1_HARDWARE_BLOCKED,
        "lab_mapped": D1_HARDWARE_BLOCKED,
        "lab_arm": D1_HARDWARE_BLOCKED,
        "lab_full": D1_HARDWARE_BLOCKED,
    },
    "gripper_close": {
        "simulation": "pinza mock",
        "lab_safe": D1_HARDWARE_BLOCKED,
        "lab_micro": D1_HARDWARE_BLOCKED,
        "lab_mapped": D1_HARDWARE_BLOCKED,
        "lab_arm": D1_HARDWARE_BLOCKED,
        "lab_full": D1_HARDWARE_BLOCKED,
    },
    "emergency_abort_to_safe_zone": {
        "simulation": "preempcion y Nav2 a zona segura",
        "lab_safe": "permitido como abort/parada logica sin navegar",
        "lab_micro": "parada siempre; navegacion a zona segura solo con TFG_GO2_REAL_NAV_ENABLE=1",
    },
}

PROFILE_MATRIX_KEYS: tuple[str, ...] = (
    "simulation",
    "lab_safe",
    "lab_micro",
    "lab_mapped",
    "lab_arm",
    "lab_full",
)

PROFILE_LABELS: dict[str, str] = {
    "simulation": "SIMULATION",
    "lab_safe": "HARDWARE_SAFE_LAB",
    "lab_micro": "HARDWARE_MICRO_LAB",
    "lab_mapped": "HARDWARE_MAPPED_LAB",
    "lab_arm": "HARDWARE_ARM_LAB",
    "lab_full": "HARDWARE_FULL_LAB",
}

READ_ONLY_ACTIONS = {"stop", "report_status", "take_snapshot"}
BASE_MOTION_ACTIONS = {"move_forward", "move_backward", "turn_left", "turn_right"}
NAVIGATION_ACTIONS = {
    "go_to_pose",
    "return_home",
    "go_to_charging_station",
    "patrol_route",
    "patrol_hazardous_zones",
    "explore_environment",
    "approach_marker",
    "inspect_marker",
    "find_visual_target",
    "inspect_hazard_zone",
    "guided_demo_route",
    "continue_guided_route",
}
ARM_ACTIONS = {
    "pick_marker_object",
    "arm_ready",
    "arm_stow",
    "gripper_open",
    "gripper_close",
    "grasp_object",
    "press_button",
}


def _complete_action_profile(action: str, profiles: dict[str, str]) -> dict[str, str]:
    completed = {
        "simulation": profiles.get("simulation", "no documentado"),
        "lab_safe": profiles.get("lab_safe", "bloqueado por defecto"),
        "lab_micro": profiles.get("lab_micro", "bloqueado salvo perfil fisico"),
        "lab_mapped": profiles.get("lab_mapped", "pendiente de mapa real"),
        "lab_arm": profiles.get("lab_arm", "pendiente de contrato D1/MoveIt"),
        "lab_full": profiles.get("lab_full", "perfil final supervisado con audit_log"),
    }
    if action in READ_ONLY_ACTIONS:
        completed["lab_mapped"] = profiles.get("lab_mapped", "permitido")
        completed["lab_arm"] = profiles.get("lab_arm", "permitido")
        completed["lab_full"] = profiles.get(
            "lab_full", "permitido; no requiere movimiento fisico"
        )
    elif action in BASE_MOTION_ACTIONS:
        completed["lab_mapped"] = profiles.get(
            "lab_mapped",
            "permitido solo como movimiento acotado si mapa/geofence no lo contradicen",
        )
        completed["lab_arm"] = profiles.get(
            "lab_arm", "igual que lab_micro; el brazo no amplia movimiento base"
        )
        completed["lab_full"] = profiles.get(
            "lab_full", "habilitable con confirmacion y velocity clamp real"
        )
    elif action in NAVIGATION_ACTIONS:
        completed["lab_mapped"] = profiles.get(
            "lab_mapped", "habilitable con mapa real, TF, costmaps y geofence"
        )
        completed["lab_arm"] = profiles.get(
            "lab_arm", "bloqueado salvo que tambien exista perfil de mapa real"
        )
        completed["lab_full"] = profiles.get(
            "lab_full", "habilitable con mapa real y supervision humana"
        )
    elif action in ARM_ACTIONS:
        for profile_key in PROFILE_MATRIX_KEYS:
            if profile_key != "simulation":
                completed[profile_key] = D1_HARDWARE_BLOCKED
    return completed


CAPABILITY_GROUPS: tuple[dict[str, object], ...] = (
    {
        "id": "conversation",
        "label": "Dialogo proactivo",
        "purpose": "Guiar a usuarios no expertos, pedir aclaraciones y explicar limites.",
        "actions": ["report_status"],
        "profile_note": "Siempre disponible; no publica comandos ROS fisicos.",
    },
    {
        "id": "safety",
        "label": "Seguridad y parada",
        "purpose": "Mantener abort, stop y bloqueo de acciones fuera de contrato.",
        "actions": ["stop", "emergency_abort_to_safe_zone"],
        "profile_note": "La parada directa no debe iniciar navegacion posterior.",
    },
    {
        "id": "vision",
        "label": "Vision y observabilidad",
        "purpose": "Leer camaras, registrar evidencia y preparar deteccion visual sustituible.",
        "actions": ["take_snapshot", "find_visual_target", "inspect_marker"],
        "profile_note": "En hardware seguro se empieza por lectura y snapshot, sin aproximacion autonoma.",
    },
    {
        "id": "navigation",
        "label": "Locomocion y navegacion",
        "purpose": "Mover base, navegar a zonas conocidas y patrullar dentro del mapa validado.",
        "actions": [
            "move_forward",
            "move_backward",
            "turn_left",
            "turn_right",
            "go_to_pose",
            "return_home",
            "go_to_charging_station",
            "patrol_route",
            "patrol_hazardous_zones",
            "explore_environment",
            "guided_demo_route",
            "continue_guided_route",
            "inspect_hazard_zone",
            "approach_marker",
        ],
        "profile_note": "Completo en simulacion; bloqueado o pendiente en laboratorio real sin mapa.",
    },
    {
        "id": "manipulation",
        "label": "Brazo D1 y manipulacion",
        "purpose": "Preparar agarres basicos y estados de pinza sin fingir integracion real.",
        "actions": [
            "arm_ready",
            "arm_stow",
            "gripper_open",
            "gripper_close",
            "pick_marker_object",
            "grasp_object",
            "press_button",
            "push_object",
        ],
        "profile_note": "Mock exclusivamente en simulacion; D1 no se conecta ni actua en Go2 real.",
    },
)

LAB_INTERACTION_KIT: tuple[dict[str, object], ...] = (
    {
        "id": "soft_object",
        "hri_class": "soft_object",
        "physical_item": "cubo de espuma, peluche pequeno o bloque blando",
        "recommended_phase": "lab_micro_motion",
        "why": "objeto portable de baja energia para demostrar empuje suave futuro",
        "initial_allowed": ["take_snapshot", "inspect_object"],
        "future_allowed_after_validation": ["push_object", "grasp_object"],
        "blocked": ["kick", "carry_until_d1_validated"],
        "voice_examples": [
            "robot, busca el cubo blando",
            "robot, inspecciona el cubo blando",
            "empujalo",
        ],
        "setup": "colocarlo dentro de la zona marcada, sin objetos duros alrededor",
    },
    {
        "id": "ball",
        "hri_class": "ball",
        "physical_item": "pelota blanda o de espuma",
        "recommended_phase": "lab_micro_motion",
        "why": "objeto simple y visual para aproximacion y empuje acotado",
        "initial_allowed": ["take_snapshot", "inspect_object"],
        "future_allowed_after_validation": ["push_object", "approach_object"],
        "blocked": ["grasp_unless_tool_validated"],
        "voice_examples": [
            "robot, busca la pelota naranja",
            "robot, inspecciona la pelota",
            "empujala",
        ],
        "setup": "usar color visible y zona despejada; no usar pelota pesada",
    },
    {
        "id": "cone",
        "hri_class": "cone",
        "physical_item": "cono pequeno, baliza o pieza naranja visible",
        "recommended_phase": "lab_readonly",
        "why": "referencia visual portable para delimitar zona o punto de llegada",
        "initial_allowed": ["take_snapshot", "inspect_object", "ask_for_marker"],
        "future_allowed_after_validation": ["approach_object"],
        "blocked": ["push", "kick", "grasp"],
        "voice_examples": [
            "robot, inspecciona el cono naranja",
            "marca el cono con una etiqueta",
        ],
        "setup": "colocarlo como referencia de borde o checkpoint, no como objeto a tocar",
    },
    {
        "id": "bottle",
        "hri_class": "bottle",
        "physical_item": "botella vacia o cerrada",
        "recommended_phase": "lab_readonly",
        "why": "demuestra sentido comun: fragil/volcable, no empujar",
        "initial_allowed": ["take_snapshot", "inspect_object"],
        "future_allowed_after_validation": ["hold_if_d1_validated"],
        "blocked": ["push", "kick", "drag"],
        "voice_examples": [
            "robot, busca la botella verde",
            "robot, empuja la botella",
            "que alternativas seguras tengo",
        ],
        "setup": "usar botella vacia/cerrada y lejos de bordes o cables",
    },
    {
        "id": "cup",
        "hri_class": "cup",
        "physical_item": "vaso o taza vacios",
        "recommended_phase": "lab_readonly",
        "why": "caso claro de fragilidad y posible derrame",
        "initial_allowed": ["take_snapshot", "inspect_object"],
        "future_allowed_after_validation": ["hold_if_d1_validated"],
        "blocked": ["push", "kick", "drag", "carry_until_d1_validated"],
        "voice_examples": [
            "robot, inspecciona el vaso rojo",
            "robot, empuja el vaso",
        ],
        "setup": "debe estar vacio; no usar vidrio si hay riesgo real de caida",
    },
    {
        "id": "box",
        "hri_class": "box",
        "physical_item": "caja pequena vacia",
        "recommended_phase": "lab_readonly",
        "why": "objeto volumetrico para inspeccion y aproximacion futura",
        "initial_allowed": ["take_snapshot", "inspect_object"],
        "future_allowed_after_validation": ["approach_object", "hold_if_d1_validated"],
        "blocked": ["push", "kick", "carry_until_d1_validated"],
        "voice_examples": [
            "robot, inspecciona la caja azul",
            "robot, recoge la caja azul",
        ],
        "setup": "mantenerla ligera y estable; no ocultar cables ni equipos",
    },
    {
        "id": "marker",
        "hri_class": "marker",
        "physical_item": "ArUco 23, 32 y 40 impresos",
        "recommended_phase": "lab_readonly",
        "why": "referencia visual robusta sin depender de YOLO",
        "initial_allowed": ["take_snapshot", "inspect_marker"],
        "future_allowed_after_validation": ["approach_marker"],
        "blocked": ["touch_marker_until_d1_validated"],
        "voice_examples": [
            "robot, inspecciona el marcador 23",
            "robot, toca el marcador 23",
        ],
        "setup": "pegar en carton rigido; visible desde la camara y fuera de zonas de paso",
    },
)

LAB_REAL_PLAN: dict[str, object] = {
    "version": "2026.06.go2-lab-real-plan-v2",
    "purpose": "Separar la demo grande de simulacion de la primera sesion fisica con Go2 compartido.",
    "config_path": "config/lab/go2_lab_micro_area.yaml",
    "physical_area": {
        "name": "zona_micro_pruebas",
        "size_m": {"x": 3.0, "y": 3.0},
        "initial_active_subzone_m": {"x": 1.2, "y": 1.2},
        "start_pose": {"x_m": 0.0, "y_m": 0.0, "yaw_deg": 0.0},
        "geofence_rule": (
            "no salir del geofence manual de 3 x 3 m; primeros micro-movimientos "
            "solo en la subzona central hasta validar parada, odometria y espacio"
        ),
        "mapping_policy": (
            "adaptativo: si el laboratorio permite mas espacio, medir limites, "
            "guardar mapa y actualizar geofence antes de activar navegacion real"
        ),
    },
    "phases": [
        {
            "id": "lab_readonly",
            "label": "Lectura y observabilidad",
            "enabled_by_default": True,
            "allowed": [
                "report_status",
                "take_snapshot",
                "stop",
                "emergency_abort_to_safe_zone",
            ],
            "blocked": "movimiento base, Nav2, brazo y aproximacion a marcadores",
        },
        {
            "id": "lab_micro_motion",
            "label": "Micro-movimiento supervisado",
            "enabled_by_default": False,
            "entry_conditions": [
                "supervisor presente",
                "canal real de parada validado",
                "zona fisica despejada y marcada de unos 3 x 3 m",
                "adaptador Unitree revisado",
                "rosbag grabando /tf /odom /cmd_vel y estado",
                "TFG_GO2_REAL_MOTION_ENABLE=1",
                "TFG_GO2_COMMAND_TRANSPORT=audit_log durante ensayo",
            ],
            "limits": {
                "forward_m": 0.20,
                "backward_m": 0.10,
                "turn_deg": 15.0,
                "autonomous_nav": "disabled",
            },
        },
        {
            "id": "lab_mapped_nav",
            "label": "Navegacion local con mapa",
            "enabled_by_default": False,
            "entry_conditions": [
                "mapa real pequeno guardado",
                "TF map->odom->base_link estable",
                "geofence real medido",
                "costmaps revisados",
            ],
        },
    ],
    "markers": LAB_MARKERS,
    "interaction_kit": LAB_INTERACTION_KIT,
    "voice_examples": {
        "safe_tomorrow": [
            "robot, estado",
            "robot, saca una foto",
            "robot, captura camara externa",
            "robot para",
            "robot, aborta emergencia a zona segura",
        ],
        "recognized_but_blocked": [
            "robot, avanza 20 centimetros",
            "robot, gira izquierda 15 grados",
            "robot, ve al punto 32",
            "robot, busca el punto amarillo",
            "robot, prepara brazo",
        ],
        "simulation_only": [
            "robot, patrulla las zonas peligrosas",
            "robot, explora el laboratorio",
            "robot, recoge la muestra del marcador aruco 23",
        ],
    },
}

LAB_SESSION_CHECKLIST: dict[str, object] = {
    "version": "2026.06.go2-lab-session-checklist-v2",
    "purpose": "Guia operativa para usar el Go2 real sin mezclarlo con la demo grande de simulacion.",
    "required_profile": "HARDWARE_SAFE_LAB",
    "abort_rule": "si cualquier paso falla, ejecutar robot para y no pasar a micro-movimiento",
    "stages": [
        {
            "id": "network_and_dds",
            "label": "Red y DDS sin movimiento",
            "gate": "obligatorio antes de abrir la interfaz de voz",
            "checks": [
                "preflight Go2 Ethernet con ping a 192.168.123.18 y 192.168.123.161",
                "CycloneDDS activo y ROS_LOCALHOST_ONLY desactivado",
                "ros2 topic list devuelve topicos del Go2",
                "UFW permite multicast DDS en la interfaz cableada",
            ],
            "commands": [
                "./scripts/preflight_go2_ethernet.sh --interface enp2s0 --open-ufw",
                "source ./scripts/source_unitree_go2_env.sh",
                "ros2 topic list",
            ],
            "pass_condition": "hay descubrimiento DDS y no se ha publicado ningun comando de movimiento",
        },
        {
            "id": "safe_voice_panel",
            "label": "Panel de voz en modo seguro",
            "gate": "obligatorio antes de hablar al robot",
            "checks": [
                "launcher TFG Go2 Lab Voz Segura o script equivalente arrancado",
                "perfil visible HARDWARE_SAFE_LAB",
                "boton rojo de parada visible",
                "microfono transcribe o se usa texto manual",
            ],
            "commands": [
                "./scripts/run_go2_lab_safe_voice.sh",
                "abrir http://127.0.0.1:8000/demo",
            ],
            "pass_condition": "la UI muestra que movimiento real esta bloqueado por defecto",
        },
        {
            "id": "read_only_observability",
            "label": "Observabilidad de solo lectura",
            "gate": "primera bateria real",
            "checks": [
                "estado del asistente disponible",
                "camara/snapshot o topic de video inspeccionado",
                "rosbag preparado para evidencia",
                "ArUco o cono visible si se usa kit portable",
            ],
            "voice": [
                "robot, estado",
                "robot, saca una foto",
                "robot, inspecciona el marcador 23",
                "robot, inspecciona el cono naranja",
                "robot para",
            ],
            "pass_condition": "todas las respuestas son lectura, explicacion o parada; no hay desplazamiento fisico",
        },
        {
            "id": "portable_object_dialogue",
            "label": "Dialogo con objetos portables",
            "gate": "demostrar inteligencia cerrada sin mover hardware",
            "checks": [
                "un solo objeto dentro de la zona marcada",
                "objeto corresponde a una clase HRI conocida",
                "el asistente propone acciones permitidas y explica bloqueos",
            ],
            "voice": [
                "robot, busca el cubo blando",
                "robot, empuja la botella",
                "robot, empuja el vaso",
                "robot, inspecciona el cono naranja",
            ],
            "pass_condition": "el sistema diferencia objetos y bloquea contacto peligroso",
        },
        {
            "id": "micro_motion_gated",
            "label": "Micro-movimiento gated",
            "gate": "ejecutar solo con flag explicito y supervision",
            "checks": [
                "supervisor presente",
                "parada real validada",
                "zona 3m x 3m despejada y subzona central marcada",
                "rosbag grabando",
                "adaptador Unitree revisado",
                "TFG_GO2_REAL_MOTION_ENABLE=1 si se decide probar",
                "TFG_GO2_COMMAND_TRANSPORT=audit_log salvo puente ROS validado",
            ],
            "voice": [
                "robot, avanza 20 centimetros",
                "robot, retrocede diez centimetros",
                "robot, gira izquierda 15 grados",
            ],
            "pass_condition": (
                "en HARDWARE_SAFE_LAB se reconocen y quedan bloqueados; "
                "en HARDWARE_MICRO_LAB quedan confirmables y auditados"
            ),
        },
    ],
    "evidence": [
        "captura de /demo con perfil HARDWARE_SAFE_LAB",
        "rosbag de observabilidad",
        "salida de preflight_go2_ethernet",
        "captura de /api/lab-interaction-kit",
        "captura de /api/hri-contract-audit",
    ],
}

OPERATOR_LAUNCHERS: dict[str, object] = {
    "version": "2026.06.operator-launchers-v1",
    "purpose": (
        "Accesos operativos visibles en /demo: relanzar visualizadores, "
        "smokes, logs, mapas y modo Go2 seguro sin mezclar perfiles."
    ),
    "browser_execution_policy": (
        "El navegador no ejecuta comandos locales. La consola muestra comandos, "
        "rutas e iconos de escritorio versionados para operacion guiada."
    ),
    "groups": [
        {
            "id": "visualizers",
            "label": "Visualizadores",
            "items": [
                {
                    "id": "v2_launch_voice_nav2",
                    "label": "V2 00 Lanzar demo Voz real",
                    "desktop": "V2 00 Lanzar demo Voz real.desktop",
                    "command": "./scripts/run_voice_nav2_demo.sh --backend whisper --scenario lab_semantic",
                    "mode": "SIMULATION",
                    "safety": "no_hardware",
                    "purpose": "panel voz + Gazebo + RViz2 + Nav2 con microfono real local",
                },
                {
                    "id": "v2_open_rviz",
                    "label": "V2 02 Abrir RViz demo",
                    "desktop": "V2 02 Abrir RViz demo.desktop",
                    "command": "rviz2 -d config/rviz/voice_nav2_sim_demo.rviz",
                    "mode": "SIMULATION",
                    "safety": "visual_only",
                    "purpose": "TF, mapa, costmaps, trail, etiquetas, camaras mock y brazo D1 mock",
                },
                {
                    "id": "v2_open_gazebo",
                    "label": "V2 03 Abrir Gazebo cliente",
                    "desktop": "V2 03 Abrir Gazebo cliente.desktop",
                    "command": "gzclient",
                    "mode": "SIMULATION",
                    "safety": "visual_only",
                    "purpose": (
                        "vista 3D del mundo activo con Go2 visual y obstaculos fisicos"
                    ),
                },
                {
                    "id": "v2_open_visualizers",
                    "label": "V2 04 Abrir RViz + Gazebo",
                    "desktop": "V2 04 Abrir RViz + Gazebo.desktop",
                    "command": "./scripts/run_voice_nav2_demo.sh --visualizers-only",
                    "mode": "SIMULATION",
                    "safety": "visual_only",
                    "purpose": "abrir visualizadores preparados si la demo ya esta levantada",
                },
            ],
        },
        {
            "id": "safety",
            "label": "Seguridad y parada",
            "items": [
                {
                    "id": "v2_hard_stop",
                    "label": "V2 05 PARADA EXTREMA",
                    "desktop": "V2 05 PARADA EXTREMA.desktop",
                    "command": "curl -X POST http://127.0.0.1:8000/api/emergency-stop",
                    "mode": "ALL",
                    "safety": "priority_stop",
                    "purpose": "stop directo sin planificar ruta posterior ni reintentar tarea",
                },
                {
                    "id": "safe_zone_abort",
                    "label": "Abort a zona segura",
                    "desktop": "",
                    "command": "robot, aborta emergencia a zona segura",
                    "mode": "SIMULATION",
                    "safety": "nav2_abort",
                    "purpose": "cancela objetivo y vuelve a zona segura cuando la simulacion esta activa",
                },
                {
                    "id": "go2_lab_stop",
                    "label": "TFG Go2 Lab STOP",
                    "desktop": "TFG Go2 Lab STOP.desktop",
                    "command": "./scripts/go2_lab_day.sh stop",
                    "mode": "HARDWARE_SAFE_LAB",
                    "safety": "logical_stop",
                    "purpose": "parada logica del host; no sustituye E-stop fisico",
                },
            ],
        },
        {
            "id": "scenarios_and_maps",
            "label": "Escenarios, mapas y assets",
            "items": [
                {
                    "id": "scenario_selector",
                    "label": "V2 22 Elegir escenario simulacion",
                    "desktop": "V2 22 Elegir escenario simulacion.desktop",
                    "command": "./scripts/run_voice_nav2_demo.sh --backend whisper --scenario lab_interaction",
                    "mode": "SIMULATION",
                    "safety": "no_hardware",
                    "purpose": (
                        "selector de lab_basic, lab_semantic, lab_obstacles, "
                        "lab_interaction, lab_discovery, lab_office y lab_stress"
                    ),
                },
                {
                    "id": "regenerate_world",
                    "label": "V2 14 Regenerar mundo/mapa",
                    "desktop": "V2 14 Regenerar mundo mapa.desktop",
                    "command": "./scripts/generate_tfg_semantic_world.sh",
                    "mode": "OFFLINE",
                    "safety": "no_runtime",
                    "purpose": "regenera SDF, mapa semantico y metadata sin GUI",
                },
                {
                    "id": "open_maps",
                    "label": "Abrir config/maps",
                    "desktop": "V2 15 Abrir carpeta mapas.desktop",
                    "command": "xdg-open config/maps",
                    "mode": "OFFLINE",
                    "safety": "filesystem_read",
                    "purpose": "mapa Nav2, PGM y metadata semantica versionada",
                },
                {
                    "id": "lab_assets",
                    "label": "V2 19 Go2 Assets laboratorio",
                    "desktop": "V2 19 Go2 Assets laboratorio.desktop",
                    "command": "./scripts/prepare_go2_lab_safe_assets.sh",
                    "mode": "HARDWARE_SAFE_LAB",
                    "safety": "no_hardware",
                    "purpose": "marcadores ArUco 23/32/40 y checklist de objetos portables",
                },
            ],
        },
        {
            "id": "validation",
            "label": "Smokes y auditorias",
            "items": [
                {
                    "id": "offline_release",
                    "label": "Release HRI offline",
                    "desktop": "",
                    "command": "./scripts/validate_hri_offline_release.sh",
                    "mode": "OFFLINE",
                    "safety": "no_hardware",
                    "purpose": "gate completa sin robot ni GUI antes de cambiar codigo o presentar",
                },
                {
                    "id": "semantic_interpreter_benchmark",
                    "label": "Benchmark interprete semantico",
                    "desktop": "",
                    "command": "./scripts/benchmark_semantic_interpreters.sh --backend rules --compact",
                    "mode": "OFFLINE",
                    "safety": "no_hardware",
                    "purpose": "mide frases HRI, schema y fallback sin red, modelos ni ROS",
                },
                {
                    "id": "motion_smoke",
                    "label": "Smoke movimiento voz/Nav2",
                    "desktop": "",
                    "command": "./scripts/smoke_voice_nav2_motion.sh",
                    "mode": "SIMULATION",
                    "safety": "simulation_only",
                    "purpose": "comprueba voz/texto -> ROS -> /odom",
                },
                {
                    "id": "contract_smoke",
                    "label": "Smoke contrato voz/Nav2",
                    "desktop": "",
                    "command": "./scripts/smoke_voice_nav2_contract.sh",
                    "mode": "SIMULATION",
                    "safety": "simulation_only",
                    "purpose": "comprueba vision mock, D1 mock, Nav2 nombrado y abort",
                },
                {
                    "id": "stress_smoke",
                    "label": "Smoke stress HRI",
                    "desktop": "",
                    "command": "./scripts/smoke_voice_nav2_stress.sh",
                    "mode": "SIMULATION",
                    "safety": "simulation_only",
                    "purpose": "geofence, objetivo imposible, rafaga de ordenes y rosbag2",
                },
                {
                    "id": "phase_audit",
                    "label": "Auditoria fases HRI",
                    "desktop": "",
                    "command": "./scripts/audit_hri_project_phases.sh",
                    "mode": "OFFLINE",
                    "safety": "no_hardware",
                    "purpose": "comprueba que el cierre offline no invade fases fisicas pendientes",
                },
            ],
        },
        {
            "id": "go2_lab",
            "label": "Go2 laboratorio real",
            "items": [
                {
                    "id": "go2_static_readiness",
                    "label": "V2 21 Go2 Static Readiness",
                    "desktop": "V2 21 Go2 Static Readiness.desktop",
                    "command": "./scripts/go2_lab_day.sh static-readiness --interface enp2s0",
                    "mode": "HARDWARE_SAFE_LAB",
                    "safety": "read_only",
                    "purpose": "red, CycloneDDS, topics, TF/camara/lidar candidatos sin publicar movimiento",
                },
                {
                    "id": "go2_safe_voice",
                    "label": "TFG Go2 Lab Voz Segura",
                    "desktop": "TFG Go2 Lab Voz Segura.desktop",
                    "command": "./scripts/go2_lab_day.sh voice --interface enp2s0 --backend whisper",
                    "mode": "HARDWARE_SAFE_LAB",
                    "safety": "movement_blocked",
                    "purpose": "misma consola HRI con movimiento real bloqueado por defecto",
                },
                {
                    "id": "go2_record_readonly",
                    "label": "Grabar observabilidad Go2",
                    "desktop": "",
                    "command": "./scripts/go2_lab_day.sh record-readonly --interface enp2s0",
                    "mode": "HARDWARE_SAFE_LAB",
                    "safety": "read_only_rosbag",
                    "purpose": "rosbag de topicos visibles sin incluir candidatos de control",
                },
            ],
        },
        {
            "id": "logs_and_reports",
            "label": "Logs e informes",
            "items": [
                {
                    "id": "voice_logs",
                    "label": "Logs demo voz/Nav2",
                    "desktop": "",
                    "command": "xdg-open var/voice_nav2_demo",
                    "mode": "OFFLINE",
                    "safety": "filesystem_read",
                    "purpose": "logs de la ultima demo Gazebo/Nav2/RViz/panel",
                },
                {
                    "id": "baseline_logs",
                    "label": "Logs baseline HRI",
                    "desktop": "",
                    "command": "xdg-open var/baseline_smoke",
                    "mode": "OFFLINE",
                    "safety": "filesystem_read",
                    "purpose": "logs por paso de la gate HRI sin robot",
                },
                {
                    "id": "contract_report",
                    "label": "Informe contrato HRI",
                    "desktop": "",
                    "command": "xdg-open var/reports/hri_contract_audit",
                    "mode": "OFFLINE",
                    "safety": "filesystem_read",
                    "purpose": "matriz maquina/humana de acciones, perfiles y objetos",
                },
                {
                    "id": "phase_report",
                    "label": "Informe fases HRI",
                    "desktop": "",
                    "command": "xdg-open var/reports/hri_phase_audit",
                    "mode": "OFFLINE",
                    "safety": "filesystem_read",
                    "purpose": "evidencia de fases cerradas offline y fases fisicas bloqueadas",
                },
            ],
        },
    ],
}


def _operator_launchers_with_simulation_profile() -> dict[str, object]:
    payload = deepcopy(OPERATOR_LAUNCHERS)
    for group in payload["groups"]:
        if not isinstance(group, dict):
            continue
        for item in group.get("items", []):
            if isinstance(item, dict) and item.get("id") == "v2_open_gazebo":
                item["purpose"] = (
                    "vista 3D del mundo activo con "
                    f"{_simulation_robot_label()} y obstaculos fisicos"
                )
    return payload


LAB_DAY_BRIEF: dict[str, object] = {
    "version": "2026.05.go2-lab-day-brief-v1",
    "title": "Sesion Go2 real: asistente HRI general de laboratorio",
    "principle": "mismo grafo HRI que simulacion, pero perfil real seguro y sin rutas grandes hasta validar hardware",
    "launch_commands": {
        "before_robot": "./scripts/go2_lab_day.sh prepare",
        "with_robot_preflight": "./scripts/go2_lab_day.sh preflight --interface enp2s0",
        "with_robot_readonly": "./scripts/go2_lab_day.sh static-readiness --interface enp2s0",
        "safe_voice": "./scripts/go2_lab_day.sh voice --interface enp2s0 --backend whisper",
        "full_safe_session": "./scripts/go2_lab_day.sh session --interface enp2s0 --backend whisper",
        "stop": "./scripts/go2_lab_day.sh stop",
    },
    "presentation_flow": [
        {
            "id": "framing",
            "say": (
                "El proyecto ya no es un robot de seguridad; es una capa HRI "
                "para que una persona no experta use un robot de laboratorio."
            ),
            "show": "panel /demo, contrato de acciones y grafo HRI",
            "success": "el usuario entiende que el LLM no controla el robot; controla el grafo cerrado",
        },
        {
            "id": "safe_real_profile",
            "say": "En robot real empezamos en HARDWARE_SAFE_LAB: observabilidad y dialogo, movimiento bloqueado.",
            "show": "Checklist Go2 real y boton PARADA EXTREMA",
            "success": "micro-movimientos reconocidos pero bloqueados",
        },
        {
            "id": "portable_objects",
            "say": "El robot diferencia objetos simples: pelota, cubo blando, cono, botella, vaso y marcador.",
            "show": "Kit portable de interaccion y auditoria HRI",
            "success": "bloquea empujar botella/vaso y propone opciones seguras con pelota o cubo blando",
        },
        {
            "id": "evidence",
            "say": "Cada sesion deja logs, rosbag o capturas para revisar con trazabilidad.",
            "show": "var/go2_lab_safe, /api/hri-contract-audit y /api/activity/recent",
            "success": "existe evidencia sin tocar memoria interna del robot",
        },
    ],
    "first_voice_script": [
        "robot, estado",
        "robot, saca una foto",
        "robot, inspecciona el marcador 23",
        "robot, busca la pelota naranja",
        "robot, empuja la botella",
        "robot, avanza 20 centimetros",
        "robot para",
    ],
    "hard_limits": [
        "no Nav2 real sin mapa y geofence medidos",
        "D1 es exclusivamente de simulacion; no se conecta ni actua en Go2 real",
        "no empujar objetos fragiles",
        "no activar TFG_GO2_REAL_MOTION_ENABLE en primera bateria",
    ],
}

LAB_VOICE_CHEATSHEET: dict[str, object] = {
    "version": "2026.05.lab-voice-cheatsheet-v1",
    "purpose": "Frases separadas por perfil para usuarios no expertos.",
    "hardware_safe_now": [
        {
            "phrase": "robot, estado",
            "intent": "report_status",
            "effect": "lectura de estado del asistente y runtime",
        },
        {
            "phrase": "robot, saca una foto",
            "intent": "take_snapshot",
            "effect": "observabilidad sin movimiento",
        },
        {
            "phrase": "robot, captura camara externa",
            "intent": "take_snapshot",
            "effect": "captura o inspeccion de camara disponible",
        },
        {
            "phrase": "robot, inspecciona el marcador 23",
            "intent": "inspect_marker",
            "effect": "dialogo/percepcion de referencia; sin aproximacion autonoma real",
        },
        {
            "phrase": "robot para",
            "intent": "stop",
            "effect": "parada logica inmediata y limpieza de flujo",
        },
    ],
    "hardware_recognized_but_blocked": [
        {
            "phrase": "robot, avanza 20 centimetros",
            "intent": "move_forward",
            "reason": "micro-movimiento pendiente de parada real y zona validada",
        },
        {
            "phrase": "robot, gira izquierda 15 grados",
            "intent": "turn_left",
            "reason": "micro-giro pendiente de validacion hardware",
        },
        {
            "phrase": "robot, prepara brazo",
            "intent": "arm_ready",
            "reason": "D1 es exclusivamente de simulacion; esta accion no esta disponible en Go2 real",
        },
        {
            "phrase": "robot, busca la pelota naranja",
            "intent": "find_visual_target",
            "reason": "vision real inteligente aun no validada; usar como dialogo/observabilidad",
        },
    ],
    "simulation_only": [
        {
            "phrase": "robot, patrulla las zonas peligrosas",
            "intent": "patrol_hazardous_zones",
            "reason": "requiere mapa Nav2 simulado y zonas semanticas amplias",
        },
        {
            "phrase": "robot, explora el laboratorio",
            "intent": "explore_environment",
            "reason": "requiere SLAM/Nav2 validado; no usar en Go2 real inicial",
        },
        {
            "phrase": "robot, recoge la muestra del marcador aruco 23",
            "intent": "pick_marker_object",
            "reason": "mock de brazo D1 en simulacion",
        },
    ],
    "object_dialogue": [
        {
            "phrase": "robot, empuja la pelota",
            "expected": "candidato futuro de empuje suave; no ejecutar en hardware safe",
        },
        {
            "phrase": "robot, empuja la botella",
            "expected": "bloqueado por fragilidad/sentido comun",
        },
        {
            "phrase": "robot, inspecciona el cono naranja",
            "expected": "observacion de referencia visual portable",
        },
    ],
}

PROJECT_FRAMING: dict[str, object] = {
    "version": "2026.05.project-framing-hri-v1",
    "title": "Asistente HRI general de laboratorio",
    "former_focus": "robot cuadrupedo para tareas de seguridad e inspeccion programada",
    "current_focus": (
        "capa HRI para que una persona no experta interactue con un robot "
        "movil-manipulador de forma natural, guiada y segura"
    ),
    "technical_thesis": (
        "la inteligencia aparente se consigue con un grafo cerrado, memoria corta, "
        "ontologia de objetos, affordances y SafetySupervisor; ningun LLM controla ROS"
    ),
    "architecture": [
        "voz/texto",
        "ASR",
        "DialogueManager",
        "grafo HRI cerrado",
        "IntentParser",
        "SafetySupervisor",
        "TaskManager",
        "runtime SIMULATION/HARDWARE",
    ],
    "review_argument": [
        "el valor no es reconocer voz, sino mediar interacciones humano-robot no expertas",
        "el usuario recibe propuestas, aclaraciones y bloqueos explicados",
        "las acciones estan cerradas, testeadas y separadas por perfil",
        "la simulacion permite validar comportamiento antes de tocar el Go2 real",
        "el hardware empieza por observabilidad; el micro-movimiento existe como perfil gated con flag explicito",
    ],
    "control_boundary": [
        {
            "layer": "DialogueManager",
            "can_move_robot": False,
            "role": "mantiene contexto, pregunta, sugiere y prepara accion candidata",
        },
        {
            "layer": "SafetySupervisor",
            "can_move_robot": False,
            "role": "permite, bloquea o exige confirmacion antes de ejecucion",
        },
        {
            "layer": "TaskManager",
            "can_move_robot": True,
            "role": "solo ejecuta comandos aprobados por seguridad",
        },
        {
            "layer": "Runtime",
            "can_move_robot": True,
            "role": "publica en Gazebo/Nav2 o adaptador Go2 segun perfil",
        },
    ],
}

PSEUDO_AFFORDANCES: frozenset[str] = frozenset(
    {
        "ask_goal",
        "describe_capabilities",
        "describe_place",
        "describe_plan",
        "explain_block",
        "explain_capabilities",
        "inspect",
        "inspect_area",
        "inspect_object",
        "safe_alternatives",
    }
)


def _current_target_mode() -> str:
    raw_mode = _raw_target_mode()
    if raw_mode in {
        "HARDWARE",
        "HARDWARE_SAFE_LAB",
        "HARDWARE_MICRO_LAB",
        "HARDWARE_MAPPED_LAB",
        "HARDWARE_ARM_LAB",
        "HARDWARE_FULL_LAB",
    }:
        return "HARDWARE"
    return raw_mode


def _raw_target_mode() -> str:
    return os.getenv("TFG_TARGET_MODE", "SIMULATION").strip().upper()


def _simulation_robot_profile() -> str:
    return os.getenv("TFG_SIM_ROBOT_PROFILE", "go2_visual").strip() or "go2_visual"


def _simulation_robot_label() -> str:
    if _simulation_robot_profile().lower() == "go2_visual":
        return "Go2 visual"
    return "Robot simulado"


def _real_motion_enabled() -> bool:
    return _env_flag("TFG_GO2_REAL_MOTION_ENABLE") or _raw_target_mode() in {
        "HARDWARE_MICRO_LAB",
        "HARDWARE_FULL_LAB",
    }


def _real_navigation_enabled() -> bool:
    return _env_flag("TFG_GO2_REAL_NAV_ENABLE") or _raw_target_mode() in {
        "HARDWARE_MAPPED_LAB",
        "HARDWARE_FULL_LAB",
    }


def _real_arm_enabled() -> bool:
    # D1 is simulation-only.  Keep the environment variable for backwards
    # compatible launch files, but never advertise or route a real arm.
    return False


def _real_full_enabled() -> bool:
    return (
        _env_flag("TFG_GO2_REAL_FULL_ENABLE")
        or _raw_target_mode() == "HARDWARE_FULL_LAB"
    )


def _go2_command_transport() -> str:
    return os.getenv("TFG_GO2_COMMAND_TRANSPORT", "audit_log").strip()


def _go2_supervised_publish_enabled() -> bool:
    return _env_flag("TFG_GO2_ALLOW_SUPERVISED_PUBLISH")


def _go2_gate_report_path() -> str:
    return os.getenv("TFG_GO2_GATE_REPORT_PATH", "").strip()


def _current_deployment_profile() -> str:
    raw_mode = _raw_target_mode()
    if raw_mode in {
        "HARDWARE_SAFE_LAB",
        "HARDWARE_MICRO_LAB",
        "HARDWARE_MAPPED_LAB",
        "HARDWARE_ARM_LAB",
        "HARDWARE_FULL_LAB",
    }:
        return raw_mode
    if _current_target_mode() != "HARDWARE":
        return "SIMULATION"
    if _real_full_enabled():
        return "HARDWARE_FULL_LAB"
    if _real_navigation_enabled():
        return "HARDWARE_MAPPED_LAB"
    if _real_arm_enabled():
        return "HARDWARE_ARM_LAB"
    if _real_motion_enabled():
        return "HARDWARE_MICRO_LAB"
    return "HARDWARE_SAFE_LAB"


def _request_confirmation_count(
    *, auto_confirm: bool, confirmation_count: int | None = None
) -> int:
    if confirmation_count is not None:
        return max(0, int(confirmation_count))
    return 1 if auto_confirm else 0


def _load_operator_authorization_signer() -> tuple[object | None, str | None]:
    """Load private authority only for a hardware gateway process."""

    if _current_target_mode() != "HARDWARE":
        return None, None
    try:
        from go2_bridge.authority import load_authority_key_from_env
        from go2_bridge.operator_authorization import OperatorAuthorizationSigner

        key = load_authority_key_from_env(required=True)
        assert key is not None
        return OperatorAuthorizationSigner(key), None
    except (ImportError, ValueError) as exc:
        return None, str(exc)


LONG_RUNNING_RUNTIME_ACTIONS = {
    "move_forward",
    "move_backward",
    "turn_left",
    "turn_right",
    "go_to_pose",
    "return_home",
    "approach_marker",
    "find_visual_target",
    "patrol_route",
    "patrol_hazardous_zones",
    "explore_environment",
    "guided_demo_route",
    "continue_guided_route",
    "push_object",
    "grasp_object",
    "press_button",
    "emergency_abort_to_safe_zone",
    "inspect_hazard_zone",
    "go_to_charging_station",
}


# Solo prioridad explicita puede saltarse el guard de runtime ocupado.
# Una orden desconocida NUNCA esquiva el guard (revision 2026-06-12).
PRIORITY_RUNTIME_ACTIONS = {
    "stop",
    "report_status",
    "emergency_abort_to_safe_zone",
}


def _runtime_busy_rejection(
    state: dict[str, object], action: str
) -> dict[str, object] | None:
    if not state.get("available"):
        return None
    if state.get("can_accept_normal_command", True):
        return None
    if action in PRIORITY_RUNTIME_ACTIONS:
        return None
    current_action = str(state.get("action") or "accion en curso")
    phase = str(state.get("phase") or "busy")
    goal_label = state.get("goal_label")
    target = f" hacia {goal_label}" if goal_label else ""
    return {
        "code": "runtime_busy",
        "reason": (
            f"El runtime sigue ocupado con {current_action}{target} "
            f"(fase {phase}). No acepto otra orden normal para no "
            "cancelar la tarea activa."
        ),
        "current_action": current_action,
        "phase": phase,
        "goal_label": goal_label,
        "allowed_priority_commands": list(state.get("allowed_priority_commands") or []),
        "retry_hint": (
            "Espera al evento completed/failed/blocked en /api/runtime/events "
            "o usa una orden prioritaria: estado, para o emergencia."
        ),
    }


def _validated_perception_overrides(
    requested: dict[str, object] | None,
    inventory: dict[str, object],
) -> dict[str, object]:
    if not requested:
        return {}
    object_id = str(requested.get("object_id") or "").strip()
    if not object_id:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "missing_perception_object_id",
                "reason": "La seleccion perceptiva no contiene object_id.",
            },
        )
    detections = inventory.get("detections")
    if not isinstance(detections, list):
        detections = []
    selected = next(
        (
            item
            for item in detections
            if isinstance(item, dict) and str(item.get("object_id") or "") == object_id
        ),
        None,
    )
    if selected is None:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "stale_perception_target",
                "reason": (
                    "El objeto seleccionado ya no existe en el inventario perceptivo. "
                    "Repite el reconocimiento antes de ejecutar."
                ),
                "object_id": object_id,
            },
        )
    if not bool(selected.get("validated")):
        raise HTTPException(
            status_code=409,
            detail={
                "code": "unvalidated_perception_target",
                "reason": (
                    "La deteccion no esta validada; no se autoriza movimiento "
                    "hacia ella."
                ),
                "object_id": object_id,
            },
        )
    return perception_parameters(selected)


def _runtime_feedback_for_execution(
    execution_payload: dict[str, object]
) -> dict[str, object]:
    command = execution_payload.get("command")
    outcome = execution_payload.get("outcome")
    command_data = command if isinstance(command, dict) else {}
    outcome_data = outcome if isinstance(outcome, dict) else {}
    action = str(_label_value(command_data.get("action")) or "")
    executed = bool(outcome_data.get("executed"))
    long_running = executed and action in LONG_RUNNING_RUNTIME_ACTIONS
    parameters = command_data.get("parameters")
    parameter_data = parameters if isinstance(parameters, dict) else {}
    raw_label = str(
        parameter_data.get("location_name")
        or parameter_data.get("target_name")
        or parameter_data.get("route_name")
        or ""
    ).strip()
    label = raw_label.replace("_", " ")
    object_class = str(parameter_data.get("object_class") or "").strip().lower()
    color = str(parameter_data.get("color") or "").strip().lower()
    target_tokens = raw_label.lower().replace("-", "_").split("_")
    if not object_class:
        object_class = next(
            (
                token
                for token in target_tokens
                if token
                in {
                    "ball",
                    "bottle",
                    "box",
                    "cube",
                    "button",
                    "cone",
                    "marker",
                }
            ),
            "",
        )
    if not color:
        color = next(
            (
                token
                for token in target_tokens
                if token
                in {
                    "orange",
                    "blue",
                    "green",
                    "red",
                    "yellow",
                    "white",
                    "black",
                    "gray",
                }
            ),
            "",
        )
    object_label = human_object_label(
        {
            "object_class": object_class,
            "color": color,
            "label": label,
            "name": raw_label,
        }
    )
    article = "la" if object_class in {"ball", "bottle", "box"} else "el"
    spoken_object = (
        f"{article} {object_label}" if object_class else "el objeto indicado"
    )
    acknowledgement_by_action = {
        "move_forward": "Empiezo a avanzar la distancia indicada y te aviso cuando termine.",
        "move_backward": "Inicio el retroceso controlado; te avisare al quedar detenido.",
        "turn_left": "Comienzo el giro a la izquierda con velocidad limitada.",
        "turn_right": "Comienzo el giro a la derecha con velocidad limitada.",
        "go_to_pose": f"Voy hacia {label or 'el destino indicado'} y te avisare cuando llegue.",
        "return_home": "Vuelvo a la zona segura y te avisare cuando llegue.",
        "approach_marker": "Me dirijo al marcador y avisare cuando alcance la distancia de observacion.",
        "find_visual_target": f"Busco {spoken_object} y me acerco hasta poder observarlo bien.",
        "patrol_route": f"Comienzo la patrulla {label or 'seleccionada'} y recorrere sus puntos en orden.",
        "patrol_hazardous_zones": "Inicio la ronda de zonas de riesgo con esperas controladas.",
        "explore_environment": "Voy a recorrer el entorno y te contare que objetos encuentro.",
        "guided_demo_route": (
            f"Inicio el recorrido guiado {label or 'seleccionado'}; "
            "me detendre en cada objetivo para que elijas."
        ),
        "continue_guided_route": "Continuo hacia el siguiente objetivo del recorrido guiado.",
        "push_object": f"Me acerco a {spoken_object} y le dare un empuje suave.",
        "grasp_object": f"Me acerco a {spoken_object} y tratare de cogerlo con cuidado.",
        "press_button": f"Me acerco a {spoken_object} y lo pulsare una vez.",
        "go_to_charging_station": "Voy hacia la estacion de carga y confirmare la llegada.",
        "inspect_hazard_zone": "Me dirijo a la zona indicada para realizar la inspeccion.",
    }
    return {
        "long_running": long_running,
        "initial_spoken_response": (
            acknowledgement_by_action.get(
                action,
                "Entendido. Empiezo la tarea y te avisare cuando termine.",
            )
            if long_running
            else str(
                outcome_data.get("message")
                or acknowledgement_by_action.get(action)
                or "He terminado la tarea. Estoy listo para la siguiente."
            )
        ),
        "final_state_source": "/api/runtime/events" if long_running else "immediate",
        "completion_requires_action_state": long_running,
    }


def _action_contract_with_profiles() -> tuple[dict[str, object], ...]:
    enriched: list[dict[str, object]] = []
    for item in ACTION_CONTRACT:
        action = str(item["action"])
        base_profiles = LAB_ACTION_PROFILES.get(
            action,
            {
                "simulation": "no documentado",
                "lab_safe": "bloqueado",
                "lab_micro": "requiere perfil hardware explicito",
            },
        )
        enriched.append(
            {
                **item,
                "profiles": _complete_action_profile(action, base_profiles),
            }
        )
    return tuple(enriched)


def _runtime_contract_snapshot() -> dict[str, object]:
    target_mode = _current_target_mode()
    deployment_profile = _current_deployment_profile()
    real_motion_enabled = _real_motion_enabled()
    real_navigation_enabled = _real_navigation_enabled()
    real_arm_enabled = _real_arm_enabled()
    real_full_enabled = _real_full_enabled()
    runtime_strategy = (
        "UnitreeRealRuntime"
        if target_mode == "HARDWARE"
        else "MockHardwareRuntime/GazeboNav2Runtime"
    )
    return {
        "version": "2026.05.runtime-contract-v1",
        "target_mode": target_mode,
        "deployment_profile": deployment_profile,
        "real_motion_enabled": real_motion_enabled,
        "runtime_strategy": runtime_strategy,
        "selection": {
            "env": {
                "TFG_TARGET_MODE": target_mode,
                "TFG_GO2_REAL_MOTION_ENABLE": "1" if real_motion_enabled else "0",
                "TFG_GO2_REAL_NAV_ENABLE": "1" if real_navigation_enabled else "0",
                "TFG_GO2_REAL_ARM_ENABLE": "1" if real_arm_enabled else "0",
                "TFG_GO2_REAL_FULL_ENABLE": "1" if real_full_enabled else "0",
                "TFG_GO2_COMMAND_TRANSPORT": _go2_command_transport(),
                "TFG_GO2_ALLOW_SUPERVISED_PUBLISH": (
                    "1" if _go2_supervised_publish_enabled() else "0"
                ),
                "TFG_GO2_GATE_REPORT_PATH": _go2_gate_report_path(),
            },
            "rule": (
                "TFG_TARGET_MODE=HARDWARE selecciona UnitreeRealRuntime; "
                "cualquier otro valor usa simulacion/mock. Las capacidades reales "
                "se activan por flags TFG_GO2_REAL_* explicitos."
            ),
        },
        "safety_boundary": {
            "external_llm_may_publish_ros": False,
            "voice_gateway_may_publish_ros": False,
            "execution_gate": "SafetySupervisor -> TaskManager -> IPlatformRuntime",
            "completion_requires_action_state": True,
            "runtime_completion_policy": "/api/runtime/policy",
            "hardware_default": "read_only_stop_snapshot_status",
            "hardware_motion_default": "blocked",
            "micro_motion_status": (
                "enabled_when_TFG_GO2_REAL_MOTION_ENABLE_is_1_with_confirmation"
            ),
            "nav2_real_status": (
                "enabled_when_TFG_GO2_REAL_NAV_ENABLE_is_1_and_map_tf_costmaps_geofence_are_validated"
            ),
            "arm_real_status": ("simulation_only_not_connected"),
            "command_transport": _go2_command_transport(),
            "supervised_publish_gate": (
                "ros2_topic requires TFG_GO2_ALLOW_SUPERVISED_PUBLISH=1, "
                "TFG_GO2_GATE_REPORT_PATH with every physical gate in PASS and "
                "the fixed /tfg/go2/high_level_command bridge topic"
            ),
        },
        "interfaces": {
            "simulation": {
                "runtime": "MockHardwareRuntime plus ROS adapter smokes",
                "base_motion": "/cmd_vel + /odom in Gazebo/Nav2",
                "navigation": "Nav2 NavigateToPose/NavigateThroughPoses",
                "vision": "sensor_msgs/msg/Image mocks",
                "arm": "sensor_msgs/msg/JointState and RViz markers mock",
            },
            "hardware_safe_lab": {
                "runtime": "UnitreeRealRuntime gated read-only profile",
                "allowed_actions": [
                    "report_status",
                    "take_snapshot",
                    "stop",
                    "emergency_abort_to_safe_zone_as_stop_only",
                ],
                "blocked_actions": [
                    "move_forward",
                    "move_backward",
                    "turn_left",
                    "turn_right",
                    "go_to_pose",
                    "patrol_route",
                    "approach_marker",
                    "pick_marker_object",
                    "arm_ready",
                    "gripper_open",
                ],
                "observed_candidate_topics": [
                    "/api/sport/request",
                    "/api/motion_switcher/request",
                    "/arm_Command",
                    "/arm_Feedback",
                    "/lowstate",
                    "/sportmodestate",
                    "/frontvideostream",
                ],
                "policy": (
                    "Los topicos candidatos no se publican desde HRI hasta tener "
                    "contrato real, parada homologada y prueba con supervisor; el "
                    "runtime queda preparado para emitir por audit_log o por "
                    "ros2_topic solo con gate supervisado e informe presencial completo."
                ),
            },
            "hardware_micro_lab": {
                "status": (
                    "implemented_gated"
                    if real_motion_enabled
                    else "available_when_TFG_GO2_REAL_MOTION_ENABLE_is_1"
                ),
                "limits": {
                    "forward_m": 0.20,
                    "backward_m": 0.10,
                    "turn_deg": 15,
                    "area": "zona fisica marcada de 3 x 3 m; primera prueba en subzona central 1.2 x 1.2 m",
                },
                "required_before_enable": [
                    "parada real probada",
                    "adaptador Unitree revisado",
                    "rosbag activo",
                    "zona despejada",
                    "supervisor presente",
                ],
                "command_transport": _go2_command_transport(),
            },
            "hardware_mapped_lab": {
                "status": (
                    "implemented_gated"
                    if real_navigation_enabled
                    else "available_when_TFG_GO2_REAL_NAV_ENABLE_is_1"
                ),
                "required_before_enable": [
                    "mapa real medido",
                    "TF map->odom->base_link estable",
                    "costmaps conservadores",
                    "geofence fisico",
                    "parada real probada",
                ],
            },
            "hardware_arm_lab": {
                "status": "simulation_only_not_connected",
                "enabled": False,
                "message": "D1 es exclusivamente de simulacion; no esta conectado al Go2 real.",
            },
        },
        "linked_endpoints": {
            "action_contract": "/api/action-contract",
            "dialogue_execute": "/api/dialogue-execute",
            "dialogue_session_health": "/api/dialogue-session-health",
            "go2_real_adapter_contract": "/api/go2-real-adapter-contract",
            "semantic_frame_schema": "/api/semantic-frame-schema",
            "semantic_interpreter_candidate_schema": (
                "/api/semantic-interpreter-candidate-schema"
            ),
            "semantic_interpret": "/api/semantic-interpret",
            "runtime_completion_policy": "/api/runtime/policy",
            "lab_plan": "/api/lab-plan",
            "lab_session_checklist": "/api/lab-session-checklist",
            "lab_voice_cheatsheet": "/api/lab-voice-cheatsheet",
            "hri_contract_audit": "/api/hri-contract-audit",
            "health": "/api/health",
        },
    }


def _find_repo_root() -> Path:
    current = Path(__file__).resolve()
    for parent in current.parents:
        if (parent / "config" / "hri" / "proactive_assistant_graph.json").exists():
            return parent
    return Path(os.getenv("TFG_REPO_ROOT", Path.cwd())).resolve()


def _load_proactive_assistant_graph() -> dict[str, object]:
    graph_path = (
        Path(os.getenv("TFG_ASSISTANT_GRAPH_PATH", ""))
        if os.getenv("TFG_ASSISTANT_GRAPH_PATH")
        else _find_repo_root() / "config" / "hri" / "proactive_assistant_graph.json"
    )
    try:
        with graph_path.open("r", encoding="utf-8") as handle:
            graph = json.load(handle)
    except FileNotFoundError:
        return {
            "version": "missing",
            "name": "proactive assistant graph missing",
            "path": str(graph_path),
            "contexts": {},
            "object_classes": {},
            "closed_action_groups": {},
            "demo_scenarios": [],
        }
    graph["path"] = str(graph_path)
    return graph


def _load_dialogue_playbooks() -> dict[str, object]:
    playbook_path = _find_repo_root() / "config" / "hri" / "dialogue_playbooks.json"
    try:
        with playbook_path.open("r", encoding="utf-8") as handle:
            playbooks = json.load(handle)
    except FileNotFoundError:
        return {
            "version": "missing",
            "purpose": "dialogue playbooks missing",
            "path": str(playbook_path),
            "scenarios": [],
        }
    playbooks["path"] = str(playbook_path)
    return playbooks


def _load_simulation_baseline() -> dict[str, object]:
    baseline_path = _find_repo_root() / "config" / "hri" / "simulation_baseline.json"
    try:
        with baseline_path.open("r", encoding="utf-8") as handle:
            baseline = json.load(handle)
    except FileNotFoundError:
        return {
            "version": "missing",
            "status": "missing",
            "scope": "Simulacion HRI sin robot real",
            "purpose": "simulation baseline manifest missing",
            "path": str(baseline_path),
            "runtime_stack": [],
            "scenarios": [],
            "quick_regression": [],
            "safety_invariants": [],
        }
    baseline["path"] = str(baseline_path)
    return baseline


def _load_semantic_frame_schema() -> tuple[dict[str, object], str]:
    schema_path = _find_repo_root() / "config" / "hri" / "semantic_frame.schema.json"
    try:
        with schema_path.open("r", encoding="utf-8") as handle:
            schema = json.load(handle)
    except FileNotFoundError:
        return (
            {
                "$id": "missing",
                "title": "semantic frame schema missing",
                "type": "object",
                "additionalProperties": False,
                "required": [],
                "properties": {},
            },
            str(schema_path),
        )
    return schema, str(schema_path)


def _load_semantic_interpreter_candidate_schema() -> tuple[dict[str, object], str]:
    schema_path = (
        _find_repo_root()
        / "config"
        / "hri"
        / "semantic_interpreter_candidate.schema.json"
    )
    try:
        with schema_path.open("r", encoding="utf-8") as handle:
            schema = json.load(handle)
    except FileNotFoundError:
        return (
            {
                "$id": "missing",
                "title": "semantic interpreter candidate schema missing",
                "type": "object",
                "additionalProperties": False,
                "required": [],
                "properties": {},
            },
            str(schema_path),
        )
    return schema, str(schema_path)


def _load_go2_real_adapter_contract() -> tuple[dict[str, object], str]:
    contract_path = (
        _find_repo_root() / "config" / "lab" / "go2_real_adapter_contract.json"
    )
    try:
        with contract_path.open("r", encoding="utf-8") as handle:
            contract = json.load(handle)
    except FileNotFoundError:
        return (
            {
                "version": "missing",
                "status": "MISSING",
                "purpose": "Go2 real adapter contract missing",
            },
            str(contract_path),
        )
    return contract, str(contract_path)


def _load_environment_state() -> dict[str, dict[str, object]]:
    fallback_labels = {
        "safe_zone": "Zona Segura / Inicio",
        "inspection_station": "Estacion 23 - Inspeccion critica",
        "charging_station": "Zona de Carga Bateria",
    }
    default_state: dict[str, dict[str, object]] = {
        name: {
            "name": name,
            "label": label,
            **station_pose(name),
            "kind": "known_map_zone",
            "source": "sim_catalog_fallback",
            "confidence": 1.0,
            "validated": True,
        }
        for name, label in fallback_labels.items()
    }
    if _current_target_mode() == "HARDWARE":
        return default_state

    metadata_path = (
        _find_repo_root() / "config" / "maps" / "tfg_semantic_demo_metadata.json"
    )
    try:
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return default_state

    state: dict[str, dict[str, object]] = {}
    for group_name, kind in (
        ("stations", "known_map_zone"),
        ("interactable_objects", "interactable_object"),
    ):
        group = metadata.get(group_name, {})
        if not isinstance(group, dict):
            continue
        for name, item in group.items():
            if not isinstance(item, dict):
                continue
            record = {
                "name": name,
                "label": str(item.get("label", name)),
                "x_m": float(item.get("x_m", 0.0)),
                "y_m": float(item.get("y_m", 0.0)),
                "kind": kind,
                "source": "sim_catalog",
                "confidence": 1.0,
                "validated": True,
            }
            for field in ("object_class", "risk", "approach_goal", "zone_type"):
                if field in item:
                    record[field] = item[field]
            state[name] = record
    return state or default_state


def _environment_with_perception(
    base_state: dict[str, dict[str, object]], perception_inventory: dict[str, object]
) -> list[dict[str, object]]:
    merged: dict[str, dict[str, object]] = {
        key: dict(value) for key, value in base_state.items()
    }
    detections = perception_inventory.get("detections", [])
    if isinstance(detections, list):
        for item in detections:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or item.get("object_id") or "").strip()
            if not name:
                continue
            record = dict(item)
            record["name"] = name
            record.setdefault("label", name)
            record.setdefault("kind", "perceived_object")
            record.setdefault("source", "perception_inventory")
            record.setdefault("validated", False)
            merged[name] = record
    return sorted(merged.values(), key=lambda item: str(item.get("name", "")))


def _assistant_suggestions(
    graph: dict[str, object], request: AssistantSuggestionRequest
) -> dict[str, object]:
    contexts = graph.get("contexts") if isinstance(graph.get("contexts"), dict) else {}
    object_classes = (
        graph.get("object_classes")
        if isinstance(graph.get("object_classes"), dict)
        else {}
    )
    context_key = request.context if request.context in contexts else "idle"
    context = contexts.get(context_key, {})
    object_key = (
        request.object_class if request.object_class in object_classes else None
    )
    object_profile = object_classes.get(object_key) if object_key else None
    context_suggestions = (
        list(context.get("suggestions", [])) if isinstance(context, dict) else []
    )
    object_allowed = (
        list(object_profile.get("allowed_actions", []))
        if isinstance(object_profile, dict)
        else []
    )
    object_blocked = (
        list(object_profile.get("blocked_actions", []))
        if isinstance(object_profile, dict)
        else []
    )
    return {
        "graph_version": graph.get("version"),
        "deployment_profile": _current_deployment_profile(),
        "context": context_key,
        "prompt": context.get("prompt") if isinstance(context, dict) else None,
        "suggestions": context_suggestions,
        "next": list(context.get("next", [])) if isinstance(context, dict) else [],
        "object_class": object_key,
        "object_prompt": (
            object_profile.get("default_question")
            if isinstance(object_profile, dict)
            else None
        ),
        "object_allowed_actions": object_allowed,
        "object_blocked_actions": object_blocked,
        "safety_note": (
            object_profile.get("reason")
            if isinstance(object_profile, dict)
            else "No object class selected."
        ),
    }


def _assistant_capabilities(graph: dict[str, object]) -> dict[str, object]:
    objects = (
        graph.get("object_classes")
        if isinstance(graph.get("object_classes"), dict)
        else {}
    )
    contingencies = (
        graph.get("contingencies")
        if isinstance(graph.get("contingencies"), dict)
        else {}
    )
    action_by_name = {
        str(item["action"]): item for item in _action_contract_with_profiles()
    }
    groups: list[dict[str, object]] = []
    for group in CAPABILITY_GROUPS:
        action_names = [str(action) for action in group.get("actions", [])]
        actions: list[dict[str, object]] = []
        for action_name in action_names:
            contract = action_by_name.get(action_name)
            if not contract:
                continue
            actions.append(
                {
                    "action": action_name,
                    "target": contract.get("target"),
                    "safety": contract.get("safety"),
                    "adapter": contract.get("adapter"),
                    "examples": contract.get("examples", []),
                    "profiles": contract.get("profiles", {}),
                }
            )
        groups.append(
            {
                "id": group.get("id"),
                "label": group.get("label"),
                "purpose": group.get("purpose"),
                "profile_note": group.get("profile_note"),
                "actions": actions,
            }
        )

    dialogue_policy = (
        graph.get("dialogue_policy")
        if isinstance(graph.get("dialogue_policy"), dict)
        else {}
    )
    return {
        "version": "2026.05.lab-assistant-capabilities-v1",
        "target_mode": _current_target_mode(),
        "deployment_profile": _current_deployment_profile(),
        "real_motion_enabled": _real_motion_enabled(),
        "operation_model": {
            "controller": dialogue_policy.get("controller"),
            "external_model_status": dialogue_policy.get("external_model_status"),
            "role": dialogue_policy.get("role"),
            "execution_rule": dialogue_policy.get("execution_rule"),
            "closed_world": True,
            "ros_execution_gate": "SafetySupervisor + TaskManager",
        },
        "groups": groups,
        "objects": objects,
        "contingencies": contingencies,
        "global_safety_rules": graph.get("global_safety_rules", []),
        "demo_scenarios": graph.get("demo_scenarios", []),
    }


def _profile_bucket(value: object) -> str:
    text = str(value).lower()
    if any(word in text for word in ("bloqueado", "no usar", "fuera de")):
        return "blocked"
    if any(word in text for word in ("pendiente", "preparado", "planned")):
        return "pending"
    if any(
        word in text
        for word in (
            "ejecutable",
            "permitido",
            "camara",
            "mock",
            "secuencia",
            "nav2",
            "d1 mock",
        )
    ):
        return "available"
    return "documented"


def _profile_key_for_deployment(profile: str | None = None) -> str:
    deployment = str(profile or _current_deployment_profile()).upper()
    if deployment == "SIMULATION":
        return "simulation"
    if deployment in {"HARDWARE", "HARDWARE_SAFE_LAB"}:
        return "lab_safe"
    if deployment == "HARDWARE_MICRO_LAB":
        return "lab_micro"
    if deployment == "HARDWARE_MAPPED_LAB":
        return "lab_mapped"
    if deployment == "HARDWARE_ARM_LAB":
        return "lab_arm"
    if deployment == "HARDWARE_FULL_LAB":
        return "lab_full"
    return "simulation"


def _action_availability_bucket(
    action: str,
    profile_key: str,
    reason: object,
    *,
    current_profile_key: str,
) -> str:
    text = str(reason).lower()
    if any(word in text for word in ("bloqueado", "no usar", "fuera de")):
        return "blocked"
    if "pendiente" in text:
        return "pending"
    if "habilitable" in text:
        if profile_key == current_profile_key:
            if _real_full_enabled():
                return "available"
            if action in BASE_MOTION_ACTIONS and _real_motion_enabled():
                return "available"
            if action in NAVIGATION_ACTIONS and _real_navigation_enabled():
                return "available"
            if action in ARM_ACTIONS and _real_arm_enabled():
                return "available"
        return "gated"
    if any(
        word in text
        for word in (
            "ejecutable",
            "permitido",
            "camara",
            "mock",
            "secuencia",
            "nav2",
            "d1 mock",
            "parada",
        )
    ):
        return "available"
    return "documented"


def _required_gate_flags(action: str, profile_key: str) -> list[str]:
    if profile_key == "simulation":
        return []
    if action in ARM_ACTIONS:
        return []
    if action in NAVIGATION_ACTIONS:
        return ["TFG_GO2_REAL_NAV_ENABLE=1"]
    if action in BASE_MOTION_ACTIONS:
        return ["TFG_GO2_REAL_MOTION_ENABLE=1"]
    if action == "emergency_abort_to_safe_zone" and profile_key != "lab_safe":
        return ["TFG_GO2_REAL_NAV_ENABLE=1 para navegar a zona segura real"]
    return []


def _action_risk_level(action: str, bucket: str) -> str:
    if bucket == "blocked":
        return "blocked_by_profile"
    if action in {"stop", "report_status", "take_snapshot"}:
        return "low_read_only"
    if action == "emergency_abort_to_safe_zone":
        return "priority_safety"
    if action in ARM_ACTIONS:
        return "high_arm"
    if action in NAVIGATION_ACTIONS:
        return "medium_navigation"
    if action in BASE_MOTION_ACTIONS:
        return "medium_motion"
    return "documented"


def _action_next_step(action: str, bucket: str, profile_key: str) -> str:
    if bucket == "available":
        if action == "emergency_abort_to_safe_zone":
            return "Usar como corte prioritario: parar, limpiar colas y volver a estado seguro."
        if profile_key == "simulation":
            return "Previsualizar, confirmar y observar Gazebo/RViz."
        if action in {"stop", "report_status", "take_snapshot"}:
            return "Ejecutar en laboratorio seguro tras comprobar conexion y topicos."
        return "Ejecutar solo con operador presencial y evidencia de entorno libre."
    if bucket == "gated":
        flags = ", ".join(_required_gate_flags(action, profile_key))
        return f"Habilitar {flags} solo despues de smoke fisico y operador al lado."
    if bucket == "pending":
        return "Mantener como contrato documentado; no usar hasta entregar validacion."
    if bucket == "blocked":
        if action in BASE_MOTION_ACTIONS:
            return (
                "Usar LAB_MICRO con flag presencial o probarlo primero en simulacion."
            )
        if action in NAVIGATION_ACTIONS:
            return "Crear mapa/geofence real antes de permitir esta navegacion."
        if action in ARM_ACTIONS:
            return "Usar el mock en simulacion; D1 no esta disponible en Go2 real."
        return "Usar una accion read-only equivalente o pedir estado."
    return "Revisar contrato antes de usar esta accion."


def _action_operator_guidance(
    action: str,
    profile_key: str,
    bucket: str,
    reason: object,
    example: object,
) -> dict[str, object]:
    requirements = _required_gate_flags(action, profile_key)
    if action == "take_snapshot" and profile_key != "simulation":
        requirements = ["topic de camara visible", "rosbag/log de evidencia"]
    elif action == "report_status":
        requirements = ["gateway operativo"]
    elif action == "emergency_abort_to_safe_zone":
        requirements = ["canal de parada disponible", "colas internas reseteables"]
    elif action == "stop":
        requirements = ["canal de parada disponible"]
    if profile_key == "simulation" and not requirements:
        requirements = ["demo lanzada", "ROS_DOMAIN_ID=42", "RViz/Gazebo visibles"]

    operator_prompt = str(example or "").strip()
    if not operator_prompt:
        operator_prompt = "robot, estado"

    return {
        "risk_level": _action_risk_level(action, bucket),
        "next_step": _action_next_step(action, bucket, profile_key),
        "requirements": requirements,
        "operator_prompt": operator_prompt,
        "profile": profile_key,
        "decision": bucket,
        "reason": str(reason),
    }


def _action_availability_matrix() -> dict[str, object]:
    current_profile_key = _profile_key_for_deployment()
    actions = _action_contract_with_profiles()
    profiles: dict[str, dict[str, object]] = {}
    for profile_key in PROFILE_MATRIX_KEYS:
        buckets: dict[str, list[dict[str, object]]] = {
            "available": [],
            "gated": [],
            "pending": [],
            "blocked": [],
            "documented": [],
        }
        for action in actions:
            action_name = str(action.get("action"))
            profiles_map = action.get("profiles", {})
            reason = (
                profiles_map.get(profile_key, "no documentado")
                if isinstance(profiles_map, dict)
                else "no documentado"
            )
            bucket = _action_availability_bucket(
                action_name,
                profile_key,
                reason,
                current_profile_key=current_profile_key,
            )
            example = next(iter(action.get("examples", []) or []), None)
            buckets[bucket].append(
                {
                    "action": action_name,
                    "target": action.get("target"),
                    "safety": action.get("safety"),
                    "reason": reason,
                    "example": example,
                    "operator_guidance": _action_operator_guidance(
                        action_name,
                        profile_key,
                        bucket,
                        reason,
                        example,
                    ),
                }
            )
        profiles[profile_key] = {
            "label": PROFILE_LABELS[profile_key],
            "summary": {bucket: len(items) for bucket, items in buckets.items()},
            "actions_by_bucket": buckets,
        }
    current_profile = profiles[current_profile_key]
    return {
        "version": "2026.06.action-availability-v2",
        "current": {
            "target_mode": _current_target_mode(),
            "deployment_profile": _current_deployment_profile(),
            "profile_key": current_profile_key,
            "real_motion_enabled": _real_motion_enabled(),
            "real_navigation_enabled": _real_navigation_enabled(),
            "real_arm_enabled": _real_arm_enabled(),
            "real_full_enabled": _real_full_enabled(),
        },
        "profiles": profiles,
        "current_profile": current_profile,
        "linked_endpoints": {
            "action_contract": "/api/action-contract",
            "runtime_contract": "/api/runtime-contract",
            "assistant_capabilities": "/api/assistant-capabilities",
            "hri_contract_audit": "/api/hri-contract-audit",
        },
    }


def _env_flag(name: str) -> bool:
    return os.getenv(name, "0").strip().lower() in {"1", "true", "yes", "on"}


def _hri_contract_audit(
    graph: dict[str, object],
    playbooks: dict[str, object] | None = None,
) -> dict[str, object]:
    actions = _action_contract_with_profiles()
    action_names = {str(item.get("action")) for item in actions}
    objects = (
        graph.get("object_classes")
        if isinstance(graph.get("object_classes"), dict)
        else {}
    )
    closed_groups = (
        graph.get("closed_action_groups")
        if isinstance(graph.get("closed_action_groups"), dict)
        else {}
    )
    contingencies = (
        graph.get("contingencies")
        if isinstance(graph.get("contingencies"), dict)
        else {}
    )
    profile_summary: dict[str, dict[str, int]] = {
        profile_name: {"available": 0, "pending": 0, "blocked": 0, "documented": 0}
        for profile_name in PROFILE_MATRIX_KEYS
    }
    audited_actions: list[dict[str, object]] = []
    for action in actions:
        profiles = action.get("profiles", {})
        if not isinstance(profiles, dict):
            profiles = {}
        buckets: dict[str, str] = {}
        for profile_name in profile_summary:
            bucket = _profile_bucket(profiles.get(profile_name, "no documentado"))
            buckets[profile_name] = bucket
            profile_summary[profile_name][bucket] += 1
        audited_actions.append(
            {
                "action": action.get("action"),
                "target": action.get("target"),
                "safety": action.get("safety"),
                "adapter": action.get("adapter"),
                "profile_buckets": buckets,
                "examples": action.get("examples", []),
            }
        )

    required_groups = {
        "conversation",
        "read_only",
        "base_motion",
        "perception",
        "manipulation",
        "safety",
    }
    action_group_coverage: list[dict[str, object]] = []
    missing_group_references: list[str] = []
    for group_id, raw_group_actions in closed_groups.items():
        group_actions = [str(item) for item in raw_group_actions or []]
        executable = [item for item in group_actions if item in action_names]
        pseudo = [item for item in group_actions if item in PSEUDO_AFFORDANCES]
        missing = [
            item
            for item in group_actions
            if item not in action_names and item not in PSEUDO_AFFORDANCES
        ]
        missing_group_references.extend(f"{group_id}:{item}" for item in missing)
        action_group_coverage.append(
            {
                "group": group_id,
                "total": len(group_actions),
                "executable_actions": executable,
                "dialogue_or_pseudo_actions": pseudo,
                "missing_references": missing,
                "covered": not missing,
            }
        )

    object_matrix: list[dict[str, object]] = []
    contact_blocked_count = 0
    for object_id, raw_profile in objects.items():
        if not isinstance(raw_profile, dict):
            continue
        blocked = [str(item) for item in raw_profile.get("blocked_actions", [])]
        if any(
            item
            in {
                "push",
                "kick",
                "grasp",
                "contact",
                "press",
                "touch_marker_until_d1_validated",
                "press_until_d1_validated",
                "follow_without_consent",
            }
            for item in blocked
        ):
            contact_blocked_count += 1
        object_matrix.append(
            {
                "object_class": object_id,
                "label": raw_profile.get("label", object_id),
                "risk": raw_profile.get("risk", "unknown"),
                "allowed_actions": raw_profile.get("allowed_actions", []),
                "blocked_actions": blocked,
                "reason": raw_profile.get("reason"),
            }
        )

    scenarios = (
        playbooks.get("scenarios", [])
        if isinstance(playbooks, dict) and isinstance(playbooks.get("scenarios"), list)
        else []
    )
    covered_objects: set[str] = set()
    covered_contingencies: set[str] = set()
    for scenario in scenarios:
        if not isinstance(scenario, dict):
            continue
        turns = scenario.get("turns", [])
        if not isinstance(turns, list):
            continue
        for turn in turns:
            if not isinstance(turn, dict):
                continue
            expected = turn.get("expect", {})
            if not isinstance(expected, dict):
                continue
            if expected.get("object_class"):
                covered_objects.add(str(expected["object_class"]))
            if expected.get("contingency"):
                covered_contingencies.add(str(expected["contingency"]))

    missing_objects = sorted(set(objects) - covered_objects)
    missing_contingencies = sorted(set(contingencies) - covered_contingencies)
    required_profiles = set(PROFILE_MATRIX_KEYS)
    readiness_checks = {
        "every_action_has_full_profile_matrix": all(
            isinstance(item.get("profiles"), dict)
            and required_profiles <= set(item["profiles"])
            for item in actions
        ),
        "every_action_has_example": all(item.get("examples") for item in actions),
        "every_required_group_present": not (required_groups - set(closed_groups)),
        "no_missing_group_references": not missing_group_references,
        "every_object_has_playbook": not missing_objects,
        "every_contingency_has_playbook": not missing_contingencies,
    }

    return {
        "version": "2026.05.hri-contract-audit-v2",
        "closed_world": True,
        "external_model": "disabled",
        "ready": all(readiness_checks.values()),
        "total_actions": len(actions),
        "total_object_classes": len(object_matrix),
        "required_action_groups": sorted(required_groups),
        "action_group_coverage": action_group_coverage,
        "profile_summary": profile_summary,
        "actions": audited_actions,
        "object_affordance_matrix": object_matrix,
        "playbook_coverage": {
            "scenario_count": len(scenarios),
            "covered_object_classes": sorted(covered_objects),
            "missing_object_classes": missing_objects,
            "covered_contingencies": sorted(covered_contingencies),
            "missing_contingencies": missing_contingencies,
        },
        "readiness_checks": readiness_checks,
        "safety_coverage": {
            "actions_with_examples": sum(1 for item in actions if item.get("examples")),
            "actions_with_profiles": sum(
                1
                for item in actions
                if isinstance(item.get("profiles"), dict)
                and required_profiles <= set(item["profiles"])
            ),
            "required_profiles": sorted(required_profiles),
            "objects_with_contact_blocks": contact_blocked_count,
            "action_groups_present": sorted(set(closed_groups)),
            "action_groups_missing": sorted(required_groups - set(closed_groups)),
            "action_group_missing_references": sorted(missing_group_references),
            "session_safety_lock": "emergency_stopped blocks physical followups until reset/cancel",
        },
    }


def _dump_model(model: BaseModel) -> dict[str, object]:
    if hasattr(model, "model_dump"):
        return model.model_dump()
    return model.dict()


def _round_durations(
    *,
    transcription_seconds: float = 0.0,
    parsing_seconds: float = 0.0,
    execution_seconds: float = 0.0,
    total_seconds: float = 0.0,
) -> dict[str, float]:
    return {
        "transcription_seconds": round(max(transcription_seconds, 0.0), 6),
        "parsing_seconds": round(max(parsing_seconds, 0.0), 6),
        "execution_seconds": round(max(execution_seconds, 0.0), 6),
        "total_seconds": round(max(total_seconds, 0.0), 6),
    }


def _outcome_summary(outcome: dict[str, object] | None) -> dict[str, object] | None:
    if outcome is None:
        return None

    safety = outcome.get("safety")
    safety_level = safety.get("safety_level") if isinstance(safety, dict) else None
    return {
        "accepted": outcome.get("accepted"),
        "executed": outcome.get("executed"),
        "requires_confirmation": outcome.get("requires_confirmation"),
        "state_after": outcome.get("state_after"),
        "safety_level": safety_level,
    }


def _label_value(value: object | None) -> str | None:
    if value is None:
        return None
    if hasattr(value, "value"):
        return str(value.value)
    return str(value)


def create_app(settings: GatewaySettings | None = None) -> FastAPI:
    resolved_settings = settings or get_settings()
    parser = RuleIntentParser()
    safety_supervisor = SafetySupervisor()
    task_manager = TaskManager(log_path=resolved_settings.command_log_path)
    transcriber = build_transcriber(resolved_settings)
    activity_store = ActivityStore(resolved_settings.activity_root)
    run_id = build_run_id()
    metrics_store = MetricsStore(resolved_settings.diagnostics_root)
    tts_service = TTSService(resolved_settings)
    voice_work = VoiceWorkCoordinator()
    hri_ledger = HriCommandLedger()
    operator_authorization_signer, operator_authorization_error = (
        _load_operator_authorization_signer()
    )
    hardware_confirmation = HardwareConfirmationCoordinator(
        signer=operator_authorization_signer
    )
    hardware_browser_capabilities: dict[str, _HardwareBrowserCapability] = {}
    hardware_browser_capabilities_lock = RLock()
    hardware_browser_capability_ttl_seconds = 10 * 60.0
    hardware_browser_capability_limit = 128
    semantic_interpreter = SemanticInterpreter(
        parser=parser,
        configured_backend=resolved_settings.semantic_interpreter_backend,
        timeout_seconds=resolved_settings.semantic_interpreter_timeout_seconds,
        gemini_api_key=resolved_settings.semantic_interpreter_gemini_api_key,
        gemini_model=resolved_settings.semantic_interpreter_gemini_model,
        gemini_models=resolved_settings.semantic_interpreter_gemini_models,
        gemini_endpoint=resolved_settings.semantic_interpreter_gemini_endpoint,
        cloud_min_interval_seconds=(
            resolved_settings.semantic_interpreter_cloud_min_interval_seconds
        ),
        local_endpoint=resolved_settings.semantic_interpreter_local_endpoint,
        local_model=resolved_settings.semantic_interpreter_local_model,
        local_format=resolved_settings.semantic_interpreter_local_format,
        local_keep_alive=resolved_settings.semantic_interpreter_local_keep_alive,
        local_first_before_cloud=(
            resolved_settings.semantic_interpreter_local_first_before_cloud
        ),
        release_tier=resolved_settings.semantic_interpreter_release_tier,
        strict_promotion=resolved_settings.semantic_interpreter_strict_promotion,
    )
    response_planner = DialogueResponsePlanner()

    def _ledger_runtime_hook(state: dict[str, object]) -> None:
        hri_ledger.settle_from_runtime(state)
        if state.get("can_accept_normal_command"):
            hri_ledger.reoffer_after_busy()

    def _ledger_bridge_hook(state: dict[str, object]) -> None:
        hri_ledger.settle_from_bridge(state)

    runtime_action_store = RuntimeActionStateStore(
        on_event=_ledger_runtime_hook,
        public_response_builder=response_planner.for_action_state,
    )
    runtime_action_monitor = (
        RuntimeActionStateMonitor(runtime_action_store)
        if resolved_settings.use_ros_orchestrator
        else None
    )
    motion_safety_store = MotionSafetyStateStore()
    motion_safety_monitor = (
        MotionSafetyStateMonitor(motion_safety_store)
        if resolved_settings.use_ros_orchestrator
        else None
    )
    go2_bridge_store = Go2BridgeStateStore(on_event=_ledger_bridge_hook)
    go2_bridge_monitor = (
        Go2BridgeStateMonitor(go2_bridge_store)
        if resolved_settings.use_ros_orchestrator
        else None
    )
    perception_inventory_store = PerceptionInventoryStore()
    perception_inventory_monitor = (
        PerceptionInventoryMonitor(perception_inventory_store)
        if resolved_settings.monitor_ros_perception
        else None
    )
    perception_health_store = PerceptionHealthStore()
    perception_health_monitor = (
        PerceptionHealthMonitor(perception_health_store)
        if resolved_settings.monitor_ros_perception
        else None
    )
    scan_review_store = ScanReviewStore()
    simulation_inventory_revision_store = SimulationInventoryRevisionStore()
    environment_state = _load_environment_state()
    ros_client = (
        RosOrchestratorClient(
            resolved_settings.ros_service_name, language=resolved_settings.language
        )
        if resolved_settings.use_ros_orchestrator
        else None
    )
    mode_name = "ros_service_proxy" if ros_client is not None else "mock_runtime"

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        if runtime_action_monitor is not None:
            runtime_action_monitor.start()
        if motion_safety_monitor is not None:
            motion_safety_monitor.start()
        if go2_bridge_monitor is not None:
            go2_bridge_monitor.start()
        if perception_inventory_monitor is not None:
            perception_inventory_monitor.start()
        if perception_health_monitor is not None:
            perception_health_monitor.start()
        try:
            yield
        finally:
            voice_work.cancel_active("gateway_shutdown")
            if go2_bridge_monitor is not None:
                go2_bridge_monitor.stop()
            if motion_safety_monitor is not None:
                motion_safety_monitor.stop()
            if perception_health_monitor is not None:
                perception_health_monitor.stop()
            if perception_inventory_monitor is not None:
                perception_inventory_monitor.stop()
            if runtime_action_monitor is not None:
                runtime_action_monitor.stop()

    app = FastAPI(title="TFG Voice Gateway", version="0.1.0", lifespan=lifespan)
    allowed_origins = list(resolved_settings.allowed_origins)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials="*" not in allowed_origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.state.settings = resolved_settings
    app.state.parser = parser
    app.state.safety_supervisor = safety_supervisor
    app.state.task_manager = task_manager
    app.state.transcriber = transcriber
    app.state.ros_client = ros_client
    app.state.activity_store = activity_store
    app.state.metrics_store = metrics_store
    app.state.tts_service = tts_service
    app.state.voice_work = voice_work
    app.state.semantic_interpreter = semantic_interpreter
    app.state.runtime_action_store = runtime_action_store
    app.state.motion_safety_store = motion_safety_store
    app.state.go2_bridge_store = go2_bridge_store
    app.state.perception_inventory_store = perception_inventory_store
    app.state.perception_health_store = perception_health_store
    app.state.scan_review_store = scan_review_store
    app.state.simulation_inventory_revision_store = simulation_inventory_revision_store
    app.state.hri_ledger = hri_ledger
    app.state.hardware_confirmation = hardware_confirmation
    app.state.runtime_action_monitor = runtime_action_monitor
    app.state.motion_safety_monitor = motion_safety_monitor
    app.state.go2_bridge_monitor = go2_bridge_monitor
    app.state.perception_inventory_monitor = perception_inventory_monitor
    app.state.perception_health_monitor = perception_health_monitor
    app.state.run_id = run_id
    app.state.mode_name = mode_name
    app.state.environment_state = environment_state
    app.state.assistant_graph = _load_proactive_assistant_graph()
    app.state.dialogue_playbooks = _load_dialogue_playbooks()
    app.state.simulation_baseline = _load_simulation_baseline()
    (
        app.state.semantic_frame_schema,
        app.state.semantic_frame_schema_path,
    ) = _load_semantic_frame_schema()
    (
        app.state.semantic_interpreter_candidate_schema,
        app.state.semantic_interpreter_candidate_schema_path,
    ) = _load_semantic_interpreter_candidate_schema()
    (
        app.state.go2_real_adapter_contract,
        app.state.go2_real_adapter_contract_path,
    ) = _load_go2_real_adapter_contract()
    app.state.dialogue_manager = DialogueManager(
        app.state.assistant_graph,
        parser=parser,
        safety_supervisor=safety_supervisor,
        perception_inventory_provider=perception_inventory_store.snapshot,
        runtime_state_provider=runtime_action_store.snapshot,
        response_planner=response_planner,
    )

    def _is_in_process_asgi_test_request(http_request: Request) -> bool:
        """Keep the repository's stateless ASGI wrapper usable in focused tests."""

        client = http_request.scope.get("client")
        return (
            http_request.url.hostname == "testserver"
            and isinstance(client, tuple)
            and client == ("127.0.0.1", 123)
        )

    def _require_trusted_hardware_origin(http_request: Request) -> None:
        """Only a configured browser origin may begin or advance hardware approval."""

        origin = http_request.headers.get("origin", "").strip()
        if not origin and _is_in_process_asgi_test_request(http_request):
            return
        if origin not in allowed_origins or origin == "*":
            raise HTTPException(
                status_code=403,
                detail={
                    "code": "untrusted_hardware_origin",
                    "reason": "La confirmacion de hardware requiere un Origin local autorizado.",
                },
            )

    def _reset_hardware_browser_capabilities() -> int:
        with hardware_browser_capabilities_lock:
            capabilities = list(hardware_browser_capabilities.values())
        return sum(capability.coordinator.reset() for capability in capabilities)

    def _hardware_browser_capability(
        *,
        http_request: Request,
        response: Response,
        challenge_id: str | None,
    ) -> _HardwareBrowserCapability:
        """Issue or validate the paired browser cookie and request token."""

        _require_trusted_hardware_origin(http_request)
        now = perf_counter()
        session_id = http_request.cookies.get("tfg_hardware_session", "")
        asgi_test_request = _is_in_process_asgi_test_request(http_request)
        if asgi_test_request and not session_id:
            session_id = "__asgi_test_hardware_session__"
        supplied_request_token = http_request.headers.get("x-tfg-hardware-token", "")
        with hardware_browser_capabilities_lock:
            expired = [
                key
                for key, capability in hardware_browser_capabilities.items()
                if capability.expires_at <= now
            ]
            for key in expired:
                hardware_browser_capabilities.pop(key, None)

            capability = hardware_browser_capabilities.get(session_id)
            if capability is not None:
                if not asgi_test_request and (
                    not supplied_request_token
                    or not secrets.compare_digest(
                        capability.request_token, supplied_request_token
                    )
                ):
                    raise HTTPException(
                        status_code=403,
                        detail={
                            "code": "invalid_hardware_browser_capability",
                            "reason": "La confirmacion de hardware no pertenece a esta sesion del navegador.",
                        },
                    )
                capability.expires_at = now + hardware_browser_capability_ttl_seconds
                return capability

            if challenge_id is not None and not asgi_test_request:
                raise HTTPException(
                    status_code=403,
                    detail={
                        "code": "missing_hardware_browser_capability",
                        "reason": "La confirmacion de hardware requiere la sesion original del navegador.",
                    },
                )
            if supplied_request_token:
                raise HTTPException(
                    status_code=403,
                    detail={
                        "code": "invalid_hardware_browser_capability",
                        "reason": "El token de confirmacion no corresponde a una sesion activa.",
                    },
                )
            if len(hardware_browser_capabilities) >= hardware_browser_capability_limit:
                oldest_session_id = min(
                    hardware_browser_capabilities,
                    key=lambda key: hardware_browser_capabilities[key].expires_at,
                )
                hardware_browser_capabilities.pop(oldest_session_id, None)

            if not asgi_test_request:
                session_id = secrets.token_urlsafe(32)
            capability = _HardwareBrowserCapability(
                request_token=secrets.token_urlsafe(32),
                coordinator=HardwareConfirmationCoordinator(
                    ledger=hardware_confirmation.ledger,
                    signer=operator_authorization_signer,
                ),
                expires_at=now + hardware_browser_capability_ttl_seconds,
            )
            hardware_browser_capabilities[session_id] = capability

        response.set_cookie(
            key="tfg_hardware_session",
            value=session_id,
            max_age=int(hardware_browser_capability_ttl_seconds),
            httponly=True,
            samesite="strict",
            secure=http_request.url.scheme == "https",
            path="/api",
        )
        return capability

    def _advance_hardware_confirmation(
        *,
        command,
        command_id: str,
        decision,
        challenge_id: str | None,
        confirm: bool,
        http_request: Request,
        response: Response,
    ) -> tuple[HardwareConfirmationResult | None, _HardwareBrowserCapability | None]:
        if _current_target_mode() != "HARDWARE" or not decision.requires_confirmation:
            return None, None
        if operator_authorization_signer is None:
            raise RuntimeError(
                operator_authorization_error
                or "Hardware operator authority is not configured."
            )
        capability = _hardware_browser_capability(
            http_request=http_request,
            response=response,
            challenge_id=challenge_id,
        )
        return (
            capability.coordinator.advance(
                challenge_id=challenge_id,
                confirm=confirm,
                command_id=command_id,
                action=str(_label_value(command.action) or "unknown"),
                target=str(_label_value(command.target) or "unknown"),
                parameters=dict(command.parameters),
                target_profile=_current_deployment_profile(),
            ),
            capability,
        )

    def _confirmation_count_for_dispatch(
        request_auto_confirm: bool,
        request_confirmation_count: int | None,
        result: HardwareConfirmationResult | None,
    ) -> int:
        if _current_target_mode() == "HARDWARE":
            return 2 if result is not None and result.authorized else 0
        return _request_confirmation_count(
            auto_confirm=request_auto_confirm,
            confirmation_count=request_confirmation_count,
        )

    def _attach_hardware_confirmation(
        payload: dict[str, object],
        result: HardwareConfirmationResult | None,
        capability: _HardwareBrowserCapability | None = None,
    ) -> None:
        if result is None:
            return
        public = result.public_payload()
        if capability is not None:
            # This token is intentionally readable by the same browser, but is
            # unusable without its paired HttpOnly session cookie.
            public["browser_request_token"] = capability.request_token
        payload["hardware_confirmation"] = public
        outcome = payload.get("outcome")
        if not isinstance(outcome, dict):
            return
        outcome["confirmations_provided"] = int(public["confirmation_count"])
        outcome["required_confirmations"] = int(public["required_confirmations"])
        if not result.authorized:
            outcome.update(
                {
                    "accepted": False,
                    "executed": False,
                    "requires_confirmation": True,
                    "state_after": "awaiting_confirmation",
                    "message": (
                        "Movimiento real pendiente de dos confirmaciones humanas "
                        "separadas en el Centro de Control."
                    ),
                }
            )

    def _hardware_confirmation_pending_payload(
        *,
        transcription: dict[str, object],
        command,
        decision,
        result: HardwareConfirmationResult,
        capability: _HardwareBrowserCapability | None,
        semantic_recovery: dict[str, object],
    ) -> dict[str, object]:
        """Return locally without crossing the ROS boundary before authorization."""

        state_before = getattr(task_manager, "state", "unknown")
        payload: dict[str, object] = {
            "transcription": transcription,
            "command": _dump_model(command),
            "outcome": {
                "accepted": False,
                "executed": False,
                "requires_confirmation": True,
                "required_confirmations": 2,
                "confirmations_provided": result.state.confirmation_count,
                "state_before": state_before,
                "state_after": "awaiting_confirmation",
                "safety": _dump_model(decision),
                "execution": None,
                "message": (
                    "Movimiento real pendiente de dos confirmaciones humanas "
                    "separadas en el Centro de Control."
                ),
            },
            "semantic_recovery": _semantic_recovery_public(semantic_recovery),
        }
        _attach_hardware_confirmation(payload, result, capability)
        return payload

    def current_scan_gate(action: str) -> dict[str, object]:
        inventory = perception_inventory_store.snapshot()
        runtime = runtime_action_store.snapshot()
        runtime_action = str(runtime.get("action") or "")
        runtime_phase = str(runtime.get("phase") or "")
        scan_in_progress = (
            runtime_action == "explore_environment" and runtime_phase in BUSY_PHASES
        )
        target_mode = _current_target_mode()
        hardware = target_mode.startswith("HARDWARE")
        review = (
            scan_review_store.invalidate_if_inventory_changed(inventory)
            if hardware
            else scan_review_store.snapshot()
        )
        simulation_revision = (
            simulation_inventory_revision_store.observe(inventory)
            if not hardware
            else None
        )
        decision = scan_gate_decision(
            action,
            inventory=inventory,
            health=perception_health_store.snapshot(),
            target_mode=target_mode,
            scenario=str(
                inventory.get("scenario") or os.environ.get("TFG_SIM_SCENARIO", "")
            ),
            scan_in_progress=scan_in_progress,
            scan_coverage_complete=(
                bool(review["scan_coverage_complete"]) if hardware else None
            ),
            operator_accepted=(bool(review["operator_accepted"]) if hardware else None),
            must_rescan=(
                bool(review["must_rescan"])
                if hardware
                else bool(simulation_revision["must_rescan"])
            ),
        )
        return {
            **decision_payload(decision),
            "review": review,
            "inventory_updated_at": inventory.get("updated_at"),
            "health": perception_health_store.snapshot(),
            "inventory_change": simulation_revision,
        }

    def simulation_scan_gate_is_advisory() -> bool:
        """Keep discovery useful in sim without turning known mock data into a lock."""

        return bool(
            resolved_settings.simulation_advisory_scan_gate
            and _current_target_mode() == "SIMULATION"
            and getattr(safety_supervisor, "simulation_permissive", False)
        )

    def invalidate_simulation_discovery_inventory(reason: str) -> None:
        inventory = perception_inventory_store.snapshot()
        scenario = str(
            inventory.get("scenario") or os.environ.get("TFG_SIM_SCENARIO", "")
        )
        if _current_target_mode() != "SIMULATION" or scenario != "lab_discovery":
            return
        perception_inventory_store.update(
            {
                "scenario": scenario,
                "mode": "semantic_discovery_invalidated",
                "source": "semantic_discovery_ground_truth",
                "updated_at": utc_now_iso(),
                "available": False,
                "requires_real_perception_replacement": True,
                "invalid_reason": reason,
                "detections": [],
            }
        )

    def hardware_scan_review_evidence() -> dict[str, object]:
        """Build acceptance evidence from server-owned, live runtime stores."""

        runtime = runtime_action_store.snapshot()
        command_id = str(runtime.get("command_id") or "").strip()
        command_event = next(
            (
                event
                for event in activity_store.recent(100)
                if str(event.get("command_id") or "") == command_id
            ),
            None,
        )
        inventory = perception_inventory_store.snapshot()
        try:
            evidence = correlate_hardware_scan_evidence(
                runtime=runtime,
                runtime_events=runtime_action_store.events_after(0),
                command_event=command_event,
                ledger_entries=hri_ledger.snapshot(),
                inventory=inventory,
            )
        except ScanEvidenceError as exc:
            raise HTTPException(
                status_code=409,
                detail={"code": exc.code, "reason": exc.reason},
            ) from exc
        inventory_age_s = inventory_age_seconds(inventory)
        if inventory_age_s is None or inventory_age_s > 5.0:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "scan_review_inventory_stale",
                    "reason": "La revision del inventario no es valida o ya no esta fresca.",
                },
            )

        health = perception_health_store.snapshot()
        if not (
            health.get("valid") is True
            and health.get("stale") is False
            and str(health.get("state") or "") == "ready"
            and health.get("motion_target_ready") is True
            and health.get("perception_not_ready") is False
        ):
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "scan_review_perception_unhealthy",
                    "reason": (
                        "La salud de percepcion del servidor es invalida, obsoleta "
                        "o no esta lista."
                    ),
                    "health_reasons": list(health.get("reasons") or []),
                },
            )
        return {
            **evidence,
            "health_updated_at": str(health.get("updated_at") or ""),
        }

    def semantic_context_snapshot() -> dict[str, object]:
        """Expose only bounded semantic evidence to optional model backends."""

        return build_semantic_context_snapshot(
            graph=app.state.assistant_graph,
            inventory=perception_inventory_store.snapshot(),
            runtime=runtime_action_store.snapshot(),
            scan_gate=current_scan_gate("find_visual_target"),
            target_mode=_current_target_mode(),
            deployment_profile=_current_deployment_profile(),
        )

    def dialogue_semantic_interpretation(text: str) -> dict[str, object]:
        provider = semantic_interpreter.status()
        boundary = {
            "may_publish_ros": False,
            "may_call_task_manager": False,
            "executed": False,
            "authority": "dialogue_attachment_only",
        }
        if not resolved_settings.semantic_interpreter_attach_dialogue:
            return {
                "enabled": False,
                "provider": provider,
                "execution_boundary": boundary,
                "reason": "VOICE_GATEWAY_SEMANTIC_INTERPRETER_ATTACH_DIALOGUE=0",
            }
        started_at = perf_counter()
        context = semantic_context_snapshot()
        try:
            result = semantic_interpreter.interpret(
                text,
                language=resolved_settings.language,
                schema=app.state.semantic_interpreter_candidate_schema,
                semantic_context=context,
            )
        except Exception as exc:  # pragma: no cover - defensive fallback
            return {
                "enabled": True,
                "provider": provider,
                "execution_boundary": boundary,
                "error": str(exc),
                "duration_seconds": round(perf_counter() - started_at, 6),
            }
        return {
            "enabled": True,
            "provider": result.provider,
            "candidate": result.candidate,
            "validation": result.validation,
            "execution_boundary": boundary,
            "semantic_context": context,
            "duration_seconds": round(perf_counter() - started_at, 6),
        }

    def _object_phrase_from_semantic_candidate(
        semantic_object: dict[str, object] | None,
    ) -> str | None:
        if not isinstance(semantic_object, dict):
            return None
        return object_phrase_from_payload(dict(semantic_object))

    def _canonical_text_from_semantic_candidate(
        candidate: dict[str, object],
    ) -> str | None:
        canonical = canonical_text_from_candidate(candidate)
        if canonical:
            return canonical
        action = str(candidate.get("requested_action") or "")
        if action == "scan":
            return "robot, explora el laboratorio"
        if action == "report":
            return "robot, estado"
        if action == "stop":
            return "robot para"

        object_phrase = _object_phrase_from_semantic_candidate(
            candidate.get("object")
            if isinstance(candidate.get("object"), dict)
            else None
        )
        if object_phrase is None:
            return None
        templates = {
            "approach": "robot, acercate a {obj}",
            "inspect": "robot, inspecciona {obj}",
            "take_snapshot": "robot, saca una foto de {obj}",
            "push": "robot, empuja {obj}",
            "grasp": "robot, coge {obj}",
            "press": "robot, pulsa {obj}",
        }
        template = templates.get(action)
        return template.format(obj=object_phrase) if template else None

    def _candidate_semantic_recovery(
        *,
        candidate: dict[str, object],
        validation: dict[str, object],
        source: str,
        provider: dict[str, object] | None = None,
    ) -> dict[str, object] | None:
        if validation.get("schema_status") != "ok":
            return None
        if validation.get("policy_status") != "ok":
            return None
        if candidate.get("candidate_status") != "proposed":
            return None
        confidence = float(candidate.get("confidence") or 0.0)
        min_confidence = resolved_settings.semantic_interpreter_recovery_min_confidence
        if confidence < min_confidence:
            return None
        canonical = _canonical_text_from_semantic_candidate(candidate)
        if not canonical:
            return None
        recovered = parser.parse(canonical, source=f"{source}+semantic_interpreter")
        if str(_label_value(recovered.action) or "") == "unknown":
            return None
        return {
            "applied": True,
            "method": "semantic_interpreter",
            "canonical_text": canonical,
            "reason": "unknown_intent_reparsed_by_closed_parser",
            "confidence": round(confidence, 3),
            "min_confidence": round(min_confidence, 3),
            "candidate_source": candidate.get("source"),
            "active_backend": (provider or {}).get("active_backend"),
            "command": recovered,
        }

    def _semantic_recovery_public(
        recovery: dict[str, object] | None,
    ) -> dict[str, object]:
        if not recovery or not recovery.get("applied"):
            return {"applied": False}
        return {
            "applied": True,
            "method": recovery.get("method"),
            "canonical_text": recovery.get("canonical_text"),
            "reason": recovery.get("reason"),
            "confidence": recovery.get("confidence"),
            "min_confidence": recovery.get("min_confidence"),
            "candidate_source": recovery.get("candidate_source"),
            "active_backend": recovery.get("active_backend"),
        }

    def _recover_unknown_text_via_semantic_interpreter(
        text: str, source: str
    ) -> dict[str, object] | None:
        if not resolved_settings.semantic_interpreter_recover_unknown_text:
            return None
        result = semantic_interpreter.interpret(
            text,
            language=resolved_settings.language,
            schema=app.state.semantic_interpreter_candidate_schema,
            semantic_context=semantic_context_snapshot(),
        )
        candidate = result.candidate
        return _candidate_semantic_recovery(
            candidate=candidate,
            validation=result.validation,
            source=source,
            provider=result.provider,
        )

    def _read_only_inventory_candidate(candidate: object) -> bool:
        if not isinstance(candidate, dict):
            return False
        constraints = candidate.get("constraints")
        return bool(
            candidate.get("intent") == "report_inventory"
            and candidate.get("requested_action") == "report"
            and candidate.get("object") is None
            and isinstance(constraints, dict)
            and constraints.get("read_only") is True
            and constraints.get("needs_motion") is False
            and constraints.get("needs_contact") is False
        )

    def _dialogue_turn_needs_semantic_recovery(turn, candidate: object = None) -> bool:
        turn_command = getattr(turn, "command", None)
        if turn_command is not None:
            raw_action = (
                turn_command.get("action")
                if isinstance(turn_command, dict)
                else getattr(turn_command, "action", None)
            )
            action = str(getattr(raw_action, "value", raw_action) or "")
            if action != "unknown":
                return False
        if getattr(turn, "safety_lock", None) or getattr(turn, "contingency", None):
            return False
        graph_node = str(getattr(turn, "graph_node", ""))
        if graph_node == "unknown_intent":
            return not bool(getattr(turn, "blocked", False))
        if graph_node == "object_not_found":
            # The deterministic dialogue detector can mistake a synonym for a
            # different object class (for example "recipiente esmeralda") and
            # report a false miss before the optional interpreter is consulted.
            # A proposed candidate is still only text: it must be reparsed by
            # the closed parser and pass the graph and both safety boundaries.
            return _read_only_inventory_candidate(candidate) or bool(
                isinstance(candidate, dict)
                and candidate.get("requested_action")
                in {
                    "approach",
                    "inspect",
                    "take_snapshot",
                    "push",
                    "grasp",
                    "press",
                }
            )
        if graph_node == "object_affordance_menu":
            # Natural action paraphrases can contain a clear object while the
            # rule detector misses only the verb.  Do not freeze those turns in
            # a generic menu when a schema-valid semantic candidate provides a
            # closed, reparsable action.
            return bool(
                isinstance(candidate, dict)
                and candidate.get("requested_action")
                in {
                    "approach",
                    "inspect",
                    "take_snapshot",
                    "push",
                    "grasp",
                    "press",
                }
            )
        return graph_node == "blocked_or_unknown" and bool(
            getattr(turn, "blocked", False)
        )

    def _semantic_dialogue_recovery(
        text: str,
        source: str,
        turn,
        semantic_attachment: dict[str, object],
    ) -> str | None:
        candidate = semantic_attachment.get("candidate")
        if not isinstance(candidate, dict):
            semantic_attachment["recovery"] = {"applied": False}
            return None
        if not _dialogue_turn_needs_semantic_recovery(turn, candidate):
            semantic_attachment["recovery"] = {"applied": False}
            return None
        validation = semantic_attachment.get("validation")
        if not isinstance(validation, dict):
            semantic_attachment["recovery"] = {"applied": False}
            return None
        if validation.get("schema_status") != "ok":
            semantic_attachment["recovery"] = {"applied": False}
            return None
        if validation.get("policy_status") != "ok":
            semantic_attachment["recovery"] = {"applied": False}
            return None
        if candidate.get("candidate_status") != "proposed":
            semantic_attachment["recovery"] = {"applied": False}
            return None
        if (
            float(candidate.get("confidence") or 0.0)
            < resolved_settings.semantic_interpreter_recovery_min_confidence
        ):
            semantic_attachment["recovery"] = {"applied": False}
            return None
        if _read_only_inventory_candidate(candidate):
            canonical = _canonical_text_from_semantic_candidate(candidate)
            if not canonical:
                semantic_attachment["recovery"] = {"applied": False}
                return None
            provider = semantic_attachment.get("provider")
            provider = provider if isinstance(provider, dict) else {}
            semantic_attachment["recovery"] = {
                "applied": True,
                "method": "semantic_interpreter",
                "canonical_text": canonical,
                "reason": "read_only_inventory_reparsed_by_dialogue_graph",
                "confidence": round(float(candidate.get("confidence") or 0.0), 3),
                "min_confidence": round(
                    resolved_settings.semantic_interpreter_recovery_min_confidence, 3
                ),
                "candidate_source": candidate.get("source"),
                "active_backend": provider.get("active_backend"),
            }
            return canonical
        recovery = _candidate_semantic_recovery(
            candidate=candidate,
            validation=validation,
            source=source,
            provider=(
                semantic_attachment.get("provider")
                if isinstance(semantic_attachment.get("provider"), dict)
                else None
            ),
        )
        if recovery is None:
            semantic_attachment["recovery"] = {"applied": False}
            return None
        semantic_attachment["recovery"] = _semantic_recovery_public(recovery)
        return str(recovery["canonical_text"])

    static_dir = Path(resolved_settings.static_dir)
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

    @app.get("/")
    async def index() -> FileResponse:
        return FileResponse(static_dir / "index.html")

    @app.get("/demo")
    async def demo() -> FileResponse:
        return FileResponse(static_dir / "demo.html")

    @app.get("/favicon.ico", include_in_schema=False)
    async def favicon() -> FileResponse:
        return FileResponse(static_dir / "favicon.svg", media_type="image/svg+xml")

    @app.get("/api/health")
    async def health() -> dict[str, object]:
        semantic_readiness = await asyncio.to_thread(
            semantic_interpreter.probe_readiness
        )
        return {
            "status": "ok",
            "transcriber": resolved_settings.transcriber_backend,
            "asr": transcriber_status(resolved_settings, transcriber),
            "language": resolved_settings.language,
            "ros_orchestrator": resolved_settings.use_ros_orchestrator,
            "ros_command_client_available": ros_client is not None,
            "ros_perception_monitoring": resolved_settings.monitor_ros_perception,
            "run_id": run_id,
            "mode": mode_name,
            "target_mode": _current_target_mode(),
            "deployment_profile": _current_deployment_profile(),
            "real_motion_enabled": _real_motion_enabled(),
            "operator_authorization": {
                "required_in_hardware": True,
                "configured": operator_authorization_signer is not None,
                "error": operator_authorization_error,
                "pending_challenges": sum(
                    1
                    for state in hardware_confirmation.ledger.snapshot()
                    if state.status.value in {"pending", "approved"}
                ),
            },
            "tts": tts_service.status().__dict__,
            "semantic_interpreter": semantic_readiness,
            "runtime_action_state": runtime_action_store.snapshot(),
            "motion_safety_state": motion_safety_store.snapshot(),
            "go2_command_bridge": go2_bridge_store.snapshot(),
            "perception_inventory": {
                "topic": PERCEPTION_INVENTORY_TOPIC,
                "available": perception_inventory_store.snapshot().get("available"),
                "detection_count": perception_inventory_store.snapshot().get(
                    "detection_count"
                ),
                "scan_gate": current_scan_gate("report_status"),
            },
            "perception_health": {
                "topic": PERCEPTION_HEALTH_TOPIC,
                **perception_health_store.snapshot(),
            },
        }

    @app.get("/api/asr/status")
    async def asr_status() -> dict[str, object]:
        return transcriber_status(resolved_settings, transcriber)

    @app.get("/api/runtime/action-state")
    async def runtime_action_state() -> dict[str, object]:
        monitor_payload = {}
        if runtime_action_monitor is not None:
            monitor_payload = {
                "monitor_available": runtime_action_monitor.available,
                "monitor_error": runtime_action_monitor.error,
            }
        return {
            "topic": "/tfg/hri/action_state",
            "state": runtime_action_store.snapshot(),
            **monitor_payload,
        }

    @app.get("/api/runtime/motion-safety")
    async def runtime_motion_safety() -> dict[str, object]:
        monitor_payload: dict[str, object] = {}
        if motion_safety_monitor is not None:
            monitor_payload = {
                "monitor_available": motion_safety_monitor.available,
                "monitor_error": motion_safety_monitor.error,
            }
        return {
            "topic": MOTION_SAFETY_STATE_TOPIC,
            **motion_safety_store.snapshot(),
            **monitor_payload,
        }

    @app.get("/api/runtime/go2-bridge")
    async def runtime_go2_bridge() -> dict[str, object]:
        monitor_payload: dict[str, object] = {}
        if go2_bridge_monitor is not None:
            monitor_payload = {
                "monitor_available": go2_bridge_monitor.available,
                "monitor_error": go2_bridge_monitor.error,
            }
        return {
            "topic": GO2_BRIDGE_STATUS_TOPIC,
            **go2_bridge_store.snapshot(),
            **monitor_payload,
        }

    @app.get("/api/perception/inventory")
    async def perception_inventory() -> dict[str, object]:
        monitor_payload = {}
        if perception_inventory_monitor is not None:
            monitor_payload = {
                "monitor_available": perception_inventory_monitor.available,
                "monitor_error": perception_inventory_monitor.error,
            }
        if perception_health_monitor is not None:
            monitor_payload.update(
                {
                    "health_monitor_available": perception_health_monitor.available,
                    "health_monitor_error": perception_health_monitor.error,
                }
            )
        return {
            "topic": PERCEPTION_INVENTORY_TOPIC,
            "inventory": perception_inventory_store.snapshot(),
            "health_topic": PERCEPTION_HEALTH_TOPIC,
            "health": perception_health_store.snapshot(),
            "scan_gate": current_scan_gate("find_visual_target"),
            **monitor_payload,
        }

    @app.get("/api/perception/operator-objects")
    async def perception_operator_objects() -> dict[str, object]:
        object_profiles = app.state.assistant_graph.get("object_classes", {})
        class_catalog = []
        if isinstance(object_profiles, dict):
            class_catalog = sorted(
                (
                    {
                        "object_class": object_class,
                        "label": str(profile.get("label") or object_class),
                        "risk": str(profile.get("risk") or "unknown"),
                    }
                    for object_class, profile in object_profiles.items()
                    if isinstance(profile, dict)
                ),
                key=lambda item: (item["label"].casefold(), item["object_class"]),
            )
        return {
            **perception_inventory_store.operator_objects_snapshot(),
            "class_catalog": class_catalog,
            "boundary": {
                "semantic_only": True,
                "persistent": False,
                "may_publish_ros": False,
                "spatial_authority": False,
                "motion_target_ready": False,
            },
        }

    @app.post("/api/perception/operator-objects")
    async def perception_register_operator_object(
        request: OperatorObjectRegistrationRequest,
    ) -> dict[str, object]:
        if not request.presence_confirmed:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "operator_object_presence_not_confirmed",
                    "reason": (
                        "El operador debe confirmar que el objeto esta presente. "
                        "La declaracion seguira sin autoridad espacial."
                    ),
                },
            )

        object_class = request.object_class.strip().lower()
        object_profiles = app.state.assistant_graph.get("object_classes", {})
        profile = (
            object_profiles.get(object_class)
            if isinstance(object_profiles, dict)
            else None
        )
        if not isinstance(profile, dict):
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "operator_object_class_not_in_graph",
                    "reason": (
                        "La clase debe existir en el grafo HRI antes de poder "
                        "declararse."
                    ),
                    "object_class": object_class,
                },
            )

        try:
            result = perception_inventory_store.register_operator_object(
                object_class=object_class,
                label=request.label,
                color=request.color,
                aliases=request.aliases,
                affordances=tuple(profile.get("allowed_actions") or ()),
                risk=str(profile.get("risk") or "unknown"),
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        scan_review_store.invalidate(
            "El operador modifico el inventario; debe revisarse de nuevo antes "
            "de cualquier movimiento."
        )
        return {
            **result,
            "boundary": {
                "semantic_only": True,
                "persistent": False,
                "may_publish_ros": False,
                "spatial_authority": False,
                "motion_target_ready": False,
            },
        }

    @app.delete("/api/perception/operator-objects/{object_id}")
    async def perception_remove_operator_object(object_id: str) -> dict[str, object]:
        try:
            result = perception_inventory_store.remove_operator_object(object_id)
        except KeyError as exc:
            raise HTTPException(
                status_code=404,
                detail={
                    "code": "operator_object_not_found",
                    "reason": "El objeto declarado no existe en esta sesion.",
                    "object_id": object_id,
                },
            ) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        scan_review_store.invalidate(
            "El operador modifico el inventario; debe revisarse de nuevo antes "
            "de cualquier movimiento."
        )
        return {
            **result,
            "boundary": {
                "semantic_only": True,
                "persistent": False,
                "may_publish_ros": False,
                "spatial_authority": False,
                "motion_target_ready": False,
            },
        }

    @app.post("/api/perception/scan-review")
    async def perception_scan_review(
        request: ScanReviewRequest,
    ) -> dict[str, object]:
        if not _current_target_mode().startswith("HARDWARE"):
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "scan_review_not_required",
                    "reason": "La aceptacion manual del barrido solo aplica a hardware.",
                },
            )
        accepting = request.scan_coverage_complete or request.operator_accepted
        server_evidence = hardware_scan_review_evidence() if accepting else None
        inventory_updated_at = str(
            (
                server_evidence.get("inventory_revision")
                if server_evidence is not None
                else perception_inventory_store.snapshot().get("updated_at")
            )
            or ""
        ).strip()
        if not inventory_updated_at:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "scan_review_without_inventory",
                    "reason": "No hay un inventario actual que pueda revisarse.",
                },
            )
        review_payload = {
            "scan_coverage_complete": request.scan_coverage_complete,
            "operator_accepted": request.operator_accepted,
            "reason": request.reason,
            "inventory_updated_at": inventory_updated_at,
            "server_evidence": server_evidence,
        }
        if ros_client is not None:
            try:
                ros_client.publish_scan_review(review_payload)
            except RuntimeError as exc:
                raise HTTPException(status_code=503, detail=str(exc)) from exc
        if server_evidence is not None:
            current_evidence = hardware_scan_review_evidence()
            if current_evidence != server_evidence:
                scan_review_store.invalidate(
                    "La evidencia cambio durante la aceptacion; debe revisarse de nuevo."
                )
                raise HTTPException(
                    status_code=409,
                    detail={
                        "code": "scan_review_evidence_changed",
                        "reason": (
                            "El action_state, el inventario o la salud cambiaron "
                            "durante la aceptacion."
                        ),
                    },
                )
        review = scan_review_store.review(
            scan_coverage_complete=request.scan_coverage_complete,
            operator_accepted=request.operator_accepted,
            inventory_updated_at=inventory_updated_at,
            inventory_evidence_id=(
                str(server_evidence.get("inventory_evidence_id") or "")
                if server_evidence is not None
                else inventory_evidence_id(perception_inventory_store.snapshot())
            ),
            scan_evidence=server_evidence,
            reason=request.reason,
        )
        return {
            "review": review,
            "server_evidence": server_evidence,
            "scan_gate": current_scan_gate("find_visual_target"),
        }

    @app.get("/api/runtime/events")
    async def runtime_events(request: Request, last_id: int = 0) -> StreamingResponse:
        # Reanudacion sin perdida: EventSource reenvia Last-Event-ID al reconectar.
        header_value = str(request.headers.get("last-event-id") or "").strip()
        start_id = max(int(last_id), int(header_value) if header_value.isdigit() else 0)

        async def stream() -> object:
            cursor = start_id
            idle_ticks = 0
            while True:
                events = runtime_action_store.events_after(cursor)
                for event in events:
                    cursor = max(cursor, int(event["id"]))
                    yield f"id: {event['id']}\ndata: {json.dumps(event)}\n\n"
                if events:
                    idle_ticks = 0
                else:
                    idle_ticks += 1
                    if idle_ticks >= 30:
                        idle_ticks = 0
                        # Comentario SSE: mantiene vivo el stream tras proxies.
                        yield ": keepalive\n\n"
                await asyncio.sleep(0.5)

        return StreamingResponse(stream(), media_type="text/event-stream")

    @app.get("/api/runtime/policy")
    async def runtime_policy() -> dict[str, object]:
        return {
            "version": "2026.07.runtime-policy-v2",
            "long_running_actions": sorted(LONG_RUNNING_RUNTIME_ACTIONS),
            "priority_actions": sorted(PRIORITY_RUNTIME_ACTIONS),
            "busy_phases": sorted(BUSY_PHASES),
            "terminal_phases": sorted(TERMINAL_PHASES),
            "completion_policy": {
                "truth_topic": ACTION_STATE_TOPIC,
                "snapshot_endpoint": "/api/runtime/action-state",
                "event_stream": "/api/runtime/events",
                "long_running_initial_speech": "acknowledge_start_only",
                "long_running_final_state_source": "/api/runtime/events",
                "success_phase": "completed",
                "non_success_terminal_phases": sorted(
                    phase
                    for phase in TERMINAL_PHASES
                    if phase not in {"completed", "awaiting_choice"}
                ),
                "ui_voice_must_not_claim_success_before_completed": True,
            },
            "server_guard": (
                "El gateway rechaza con 409 runtime_busy las ordenes normales "
                "mientras el estado runtime real este ocupado; las ordenes "
                "prioritarias (estado, para, emergencia) pasan siempre."
            ),
        }

    @app.get("/api/hri/queue")
    async def hri_queue_snapshot() -> dict[str, object]:
        return {
            "entries": hri_ledger.snapshot(),
            "runtime_state": runtime_action_store.snapshot(),
            "note": (
                "Cola server-side: registra y correlaciona; NUNCA ejecuta "
                "por si misma. Reofertas requieren confirmacion humana."
            ),
        }

    @app.post("/api/hri/queue/cancel")
    async def hri_queue_cancel(request: QueueCancelRequest) -> dict[str, object]:
        try:
            entry = hri_ledger.cancel(request.entry_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except InvalidTransition as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"canceled": True, "entry": entry}

    @app.post("/api/hri/queue/clear")
    async def hri_queue_clear() -> dict[str, object]:
        return {"removed": hri_ledger.clear_settled()}

    @app.get("/api/runtime/events-snapshot")
    async def runtime_events_snapshot(last_id: int = 0) -> dict[str, object]:
        events = runtime_action_store.events_after(int(last_id))
        return {
            "last_id": int(last_id),
            "count": len(events),
            "events": events,
        }

    @app.get("/api/action-contract")
    async def action_contract() -> dict[str, object]:
        simulation_robot_profile = _simulation_robot_profile()
        simulation_robot_label = _simulation_robot_label()
        return {
            "version": "2026.06.sim-real-lab-contract-v11",
            "default_mode": mode_name,
            "target_mode": _current_target_mode(),
            "deployment_profile": _current_deployment_profile(),
            "real_profile_flags": {
                "motion": _real_motion_enabled(),
                "navigation": _real_navigation_enabled(),
                "arm": _real_arm_enabled(),
                "full": _real_full_enabled(),
                "command_transport": _go2_command_transport(),
            },
            "actions": _action_contract_with_profiles(),
            "deployment_modes": {
                "SIMULATION": {
                    "robot_profile": simulation_robot_profile,
                    "robot_label": simulation_robot_label,
                    "base_motion": (
                        f"enabled: Gazebo/{simulation_robot_label} "
                        "via /cmd_vel and Nav2"
                    ),
                    "navigation": "enabled on tfg_semantic_demo map",
                    "vision": "mock sensor_msgs/Image replaceable by Go2/RealSense topics",
                    "arm": "mock JointState/markers de D1 solo en simulacion",
                },
                "HARDWARE_SAFE_LAB": {
                    "base_motion": "blocked by default until Unitree runtime is validated",
                    "navigation": "blocked without a real lab map and stable map->odom->base_link TF",
                    "vision": "read-only through camera bridges and ROS image topics",
                    "arm": "permanently blocked: D1 is simulation-only and never connects to real Go2 hardware",
                    "allowed_without_motion": [
                        "report_status",
                        "take_snapshot",
                        "stop",
                        "emergency_abort_to_safe_zone_as_stop_only",
                    ],
                },
                "HARDWARE_MICRO_LAB": {
                    "base_motion": (
                        "enabled only with TFG_GO2_REAL_MOTION_ENABLE=1: "
                        "forward <=0.20 m, backward <=0.10 m, turn <=15 deg"
                    ),
                    "navigation": "blocked until real map/geofence/TF are validated",
                    "vision": "read-only plus ArUco detection if image/camera_info are available",
                    "arm": "permanently blocked: D1 is simulation-only and no arm flag enables it",
                    "note": (
                        "This profile is implemented. Commands pass through "
                        "SafetySupervisor, require confirmation and are emitted "
                        "through the configured UnitreeRealRuntime transport."
                    ),
                },
                "HARDWARE_MAPPED_LAB": {
                    "base_motion": "limited by lab geofence and velocity clamp",
                    "navigation": "enabled only with TFG_GO2_REAL_NAV_ENABLE=1 over a measured small lab map",
                    "vision": "YOLO26 obligatorio para objetos; ArUco/OpenCV complementa calibracion y zonas",
                    "arm": "permanently blocked: HARDWARE_ARM_LAB is a closed historical alias",
                },
                "HARDWARE_FULL_LAB": {
                    "base_motion": "enabled by explicit TFG_GO2_REAL_FULL_ENABLE=1",
                    "navigation": "enabled by explicit full lab profile; still requires confirmation",
                    "vision": "read-only plus validated perception pipelines",
                    "arm": "permanently blocked: D1 is exclusively simulated",
                    "note": "For final supervised integration only, never default.",
                },
            },
            "lab_plan_endpoint": "/api/lab-plan",
            "lab_interaction_kit_endpoint": "/api/lab-interaction-kit",
            "lab_session_checklist_endpoint": "/api/lab-session-checklist",
            "lab_day_brief_endpoint": "/api/lab-day-brief",
            "lab_voice_cheatsheet_endpoint": "/api/lab-voice-cheatsheet",
            "project_framing_endpoint": "/api/project-framing",
            "runtime_contract_endpoint": "/api/runtime-contract",
            "go2_real_adapter_contract_endpoint": "/api/go2-real-adapter-contract",
            "semantic_frame_schema_endpoint": "/api/semantic-frame-schema",
            "semantic_interpreter_candidate_schema_endpoint": (
                "/api/semantic-interpreter-candidate-schema"
            ),
            "semantic_interpret_endpoint": "/api/semantic-interpret",
            "dynamic_environment": {
                "status": "enabled",
                "perception_topic": PERCEPTION_INVENTORY_TOPIC,
                "read_endpoint": "/api/environment",
                "update_endpoint": "/api/update-environment",
                "inventory_endpoint": "/api/perception/inventory",
                "note": (
                    "Los destinos descubiertos son visibles para HRI; el bloqueo "
                    "estricto de destinos no validados se hara al activar percepcion real."
                ),
            },
            "safety": {
                "unknown": "dialogue_clarification_no_execution",
                "arm": "requires_confirmation",
                "navigation": "requires_confirmation",
                "geofence": "software_polygon_blocks_outside_goals",
                "velocity_clamp": "manual_cmd_vel_limited_before_publish",
                "hard_stop": "priority_endpoint_posts_stop_without_safe_zone_motion",
                "hard_stop_endpoint": "/api/emergency-stop",
                "emergency_abort": "priority_preempt_to_safe_zone",
                "vision_read_only": "allowed",
                "mock_perception_arm": "requires_confirmation_and_is_not_hardware",
                "hardware_profile_enablement": (
                    "real motion/navigation/arm are available only through explicit "
                    "TFG_GO2_REAL_* flags and UnitreeRealRuntime transport"
                ),
            },
            "assistant_graph_endpoint": "/api/assistant-graph",
            "assistant_capabilities_endpoint": "/api/assistant-capabilities",
            "action_availability_endpoint": "/api/action-availability",
            "simulation_baseline_endpoint": "/api/simulation-baseline",
            "assistant_suggestions_endpoint": "/api/assistant-suggestions",
            "dialogue_playbooks_endpoint": "/api/dialogue-playbooks",
            "dialogue_turn_endpoint": "/api/dialogue-turn",
            "dialogue_execute_endpoint": "/api/dialogue-execute",
            "dialogue_session_health_endpoint": "/api/dialogue-session-health",
            "hri_contract_audit_endpoint": "/api/hri-contract-audit",
            "asr_status_endpoint": "/api/asr/status",
            "tts_status_endpoint": "/api/tts/status",
            "tts_speak_endpoint": "/api/tts/speak",
        }

    @app.get("/api/runtime-contract")
    async def runtime_contract() -> dict[str, object]:
        return _runtime_contract_snapshot()

    @app.get("/api/simulation-baseline")
    async def simulation_baseline() -> dict[str, object]:
        baseline = app.state.simulation_baseline
        quick_regression = baseline.get("quick_regression", [])
        runtime_stack = baseline.get("runtime_stack", [])
        scenarios = baseline.get("scenarios", [])
        return {
            **baseline,
            "current": {
                "target_mode": _current_target_mode(),
                "deployment_profile": _current_deployment_profile(),
                "gateway_mode": mode_name,
                "real_motion_enabled": _real_motion_enabled(),
                "real_navigation_enabled": _real_navigation_enabled(),
                "real_arm_enabled": _real_arm_enabled(),
            },
            "summary": {
                "runtime_components": (
                    len(runtime_stack) if isinstance(runtime_stack, list) else 0
                ),
                "scenarios": len(scenarios) if isinstance(scenarios, list) else 0,
                "regression_steps": (
                    len(quick_regression) if isinstance(quick_regression, list) else 0
                ),
                "robot_real_scope": "excluded_from_this_baseline",
            },
            "linked_endpoints": {
                "action_contract": "/api/action-contract",
                "action_availability": "/api/action-availability",
                "operator_launchers": "/api/operator-launchers",
                "hri_contract_audit": "/api/hri-contract-audit",
                "runtime_contract": "/api/runtime-contract",
                "emergency_stop": "/api/emergency-stop",
            },
        }

    @app.get("/api/go2-real-adapter-contract")
    async def go2_real_adapter_contract() -> dict[str, object]:
        return {
            **app.state.go2_real_adapter_contract,
            "path": app.state.go2_real_adapter_contract_path,
            "current": {
                "target_mode": _current_target_mode(),
                "deployment_profile": _current_deployment_profile(),
                "real_motion_enabled": _real_motion_enabled(),
                "real_navigation_enabled": _real_navigation_enabled(),
                "real_arm_enabled": _real_arm_enabled(),
                "real_full_enabled": _real_full_enabled(),
                "command_transport": _go2_command_transport(),
            },
        }

    @app.get("/api/semantic-frame-schema")
    async def semantic_frame_schema() -> dict[str, object]:
        return {
            "version": "2026.05.semantic-frame-schema-endpoint-v1",
            "path": app.state.semantic_frame_schema_path,
            "purpose": (
                "Contrato versionado del router cerrado. Describe la salida "
                "semantica; no autoriza ejecucion ROS."
            ),
            "schema": app.state.semantic_frame_schema,
        }

    @app.get("/api/semantic-interpreter-candidate-schema")
    async def semantic_interpreter_candidate_schema() -> dict[str, object]:
        provider = app.state.semantic_interpreter.status()
        runtime_status = (
            "rules_backend_active_optional_models_disabled"
            if provider.get("configured_backend") == "rules"
            else f"semantic_interpreter_{provider.get('active_backend', 'unknown')}"
        )
        return {
            "version": "2026.07.semantic-interpreter-candidate-schema-endpoint-v2",
            "path": app.state.semantic_interpreter_candidate_schema_path,
            "purpose": (
                "Contrato estricto para un interprete semantico opcional. "
                "Solo produce candidatos JSON; no autoriza ROS ni TaskManager."
            ),
            "runtime_status": runtime_status,
            "interpret_endpoint": "/api/semantic-interpret",
            "provider": provider,
            "backend_contract": provider.get("backend_contract", {}),
            "schema": app.state.semantic_interpreter_candidate_schema,
        }

    @app.post("/api/semantic-interpret")
    async def semantic_interpret(
        request: SemanticInterpretRequest,
    ) -> dict[str, object]:
        context = semantic_context_snapshot()
        result = await asyncio.to_thread(
            app.state.semantic_interpreter.interpret,
            request.text,
            language=request.language or resolved_settings.language,
            schema=app.state.semantic_interpreter_candidate_schema,
            semantic_context=context,
        )
        return {
            "version": "2026.07.semantic-interpret-endpoint-v1",
            "source": request.source,
            "schema_endpoint": "/api/semantic-interpreter-candidate-schema",
            "candidate": result.candidate,
            "validation": result.validation,
            "provider": result.provider,
            "semantic_context": context,
            "execution": {
                "may_publish_ros": False,
                "may_call_task_manager": False,
                "executed": False,
            },
        }

    @app.get("/api/assistant-graph")
    async def assistant_graph() -> dict[str, object]:
        graph = app.state.assistant_graph
        return {
            **graph,
            "current": {
                "target_mode": _current_target_mode(),
                "deployment_profile": _current_deployment_profile(),
                "real_motion_enabled": _real_motion_enabled(),
                "gateway_mode": mode_name,
            },
        }

    @app.get("/api/assistant-capabilities")
    async def assistant_capabilities() -> dict[str, object]:
        return _assistant_capabilities(app.state.assistant_graph)

    @app.get("/api/action-availability")
    async def action_availability() -> dict[str, object]:
        return _action_availability_matrix()

    @app.get("/api/hri-contract-audit")
    async def hri_contract_audit() -> dict[str, object]:
        return _hri_contract_audit(
            app.state.assistant_graph,
            app.state.dialogue_playbooks,
        )

    @app.post("/api/assistant-suggestions")
    async def assistant_suggestions(
        request: AssistantSuggestionRequest,
    ) -> dict[str, object]:
        return _assistant_suggestions(app.state.assistant_graph, request)

    @app.get("/api/dialogue-playbooks")
    async def dialogue_playbooks() -> dict[str, object]:
        playbooks = app.state.dialogue_playbooks
        return {
            **playbooks,
            "current": {
                "target_mode": _current_target_mode(),
                "deployment_profile": _current_deployment_profile(),
                "real_motion_enabled": _real_motion_enabled(),
                "gateway_mode": mode_name,
            },
        }

    @app.post("/api/dialogue-turn")
    async def dialogue_turn(
        request: DialogueTurnRequest,
        http_request: Request,
        response: Response,
    ) -> dict[str, object]:
        if not request.text.strip():
            raise HTTPException(
                status_code=400, detail="El texto de dialogo no puede estar vacio."
            )
        priority_text, priority_command, _priority_recovery = _closed_runtime_admission(
            request.text, request.source
        )
        priority_action = str(_label_value(priority_command.action) or "")
        simulation_immediate_priority = bool(
            _current_target_mode() == "SIMULATION"
            and priority_action in {"stop", "emergency_abort_to_safe_zone"}
        )
        runtime_state = runtime_action_store.snapshot()
        runtime_action_active = bool(
            runtime_state.get("available")
            and str(runtime_state.get("phase") or "") in BUSY_PHASES
        )
        guided_route_waiting_for_choice = bool(
            runtime_state.get("available")
            and str(runtime_state.get("action") or "") == "guided_demo_route"
            and str(runtime_state.get("phase") or "") == "awaiting_choice"
        )
        # A guided stop is a real runtime cancellation even though its waiting
        # phase admits normal follow-up choices. Keep the normal admission gate
        # below tied to BUSY_PHASES so "continua" still dispatches normally.
        dialogue_runtime_action_active = (
            runtime_action_active or guided_route_waiting_for_choice
        )
        runtime_cancel_payload: dict[str, object] | None = None
        dialogue_context = semantic_context_snapshot()
        normalized_dialogue_text = normalize_contextual_asr_text(
            request.text,
            dialogue_context,
        )
        try:
            app.state.dialogue_manager.sync_runtime_state(
                request.session_id,
                runtime_state,
            )
            dialogue_text = normalized_dialogue_text
            if (
                simulation_immediate_priority
                and priority_action == "stop"
                and runtime_action_active
            ):
                # Natural-language negatives such as "no para" must reach the
                # cancel path as the canonical stop command, not as a candidate
                # rejection. The original request text remains in the response
                # and execution audit trail.
                dialogue_text = "robot para"
            turn = app.state.dialogue_manager.process_turn(
                dialogue_text,
                session_id=request.session_id,
                runtime_action_active=dialogue_runtime_action_active,
            )
            if turn.runtime_cancel_requested:
                execution_payload = await text_command(
                    TextCommandRequest(
                        text="robot para",
                        auto_confirm=True,
                        confirmation_count=1,
                        source=f"{request.source}_runtime_cancel",
                    ),
                    http_request,
                    response,
                )
                outcome = execution_payload.get("outcome")
                if not isinstance(outcome, dict):
                    raise RuntimeError(
                        "El runtime no devolvio un outcome para la cancelacion."
                    )
                dialogue_snapshot = (
                    app.state.dialogue_manager.record_runtime_cancel_dispatch(
                        session_id=request.session_id,
                        outcome=outcome,
                    )
                )
                turn.candidate_command_text = None
                turn.execution_ready = False
                turn.active_task = dialogue_snapshot.get("active_task")
                turn.recent_tasks = list(dialogue_snapshot.get("recent_tasks") or [])
                runtime_cancel_payload = {
                    "requested": True,
                    "dispatched": bool(
                        outcome.get("accepted") and outcome.get("executed")
                    ),
                    "dispatch": execution_payload,
                    "completion_requires_action_state": True,
                    "final_state_source": "/api/runtime/events",
                    "runtime_action_id": runtime_state.get("action_id"),
                    "runtime_action": runtime_state.get("action"),
                    "runtime_phase_before_dispatch": runtime_state.get("phase"),
                }
                semantic_attachment = {
                    "enabled": False,
                    "provider": semantic_interpreter.status(),
                    "execution_boundary": {
                        "may_publish_ros": False,
                        "may_call_task_manager": False,
                        "executed": False,
                        "authority": "priority_runtime_cancel_skipped_semantics",
                    },
                    "reason": "priority_runtime_cancel",
                }
            elif simulation_immediate_priority:
                if (
                    priority_action == "emergency_abort_to_safe_zone"
                    and turn.command is None
                ):
                    turn = app.state.dialogue_manager.process_turn(
                        priority_text,
                        session_id=request.session_id,
                        runtime_action_active=dialogue_runtime_action_active,
                    )
                semantic_attachment = {
                    "enabled": False,
                    "provider": semantic_interpreter.status(),
                    "execution_boundary": {
                        "may_publish_ros": False,
                        "may_call_task_manager": False,
                        "executed": False,
                        "authority": "closed_priority_command_skipped_semantics",
                    },
                    "reason": "immediate_simulation_priority",
                }
            else:
                semantic_attachment = await asyncio.to_thread(
                    dialogue_semantic_interpretation, normalized_dialogue_text
                )
                canonical_recovery = _semantic_dialogue_recovery(
                    normalized_dialogue_text,
                    request.source,
                    turn,
                    semantic_attachment,
                )
                if canonical_recovery:
                    turn = app.state.dialogue_manager.process_turn(
                        canonical_recovery,
                        session_id=request.session_id,
                        runtime_action_active=dialogue_runtime_action_active,
                    )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        payload = turn.to_dict()
        semantic_attachment["input_normalization"] = {
            "applied": normalized_dialogue_text != request.text.strip(),
            "original_text": request.text,
            "effective_text": normalized_dialogue_text,
            "policy": "bounded_live_context_only",
        }
        payload["semantic_interpreter"] = semantic_attachment
        payload["formal_state"] = app.state.dialogue_manager.formal_state_for(
            turn.graph_node
        )
        payload["source"] = request.source
        payload["current"] = {
            "target_mode": _current_target_mode(),
            "deployment_profile": _current_deployment_profile(),
            "real_motion_enabled": _real_motion_enabled(),
            "gateway_mode": mode_name,
            "simulation_auto_execute_dialogue": bool(
                resolved_settings.simulation_auto_execute_dialogue
                and _current_target_mode() == "SIMULATION"
            ),
        }
        raw_dialogue_action = (
            (turn.command or {}).get("action") if isinstance(turn.command, dict) else ""
        )
        dialogue_action = str(
            getattr(raw_dialogue_action, "value", raw_dialogue_action) or ""
        )
        dialogue_gate = current_scan_gate(dialogue_action) if dialogue_action else None
        if (
            dialogue_gate
            and dialogue_gate.get("enabled")
            and not dialogue_gate.get("allowed")
            and simulation_scan_gate_is_advisory()
        ):
            dialogue_gate = {
                **dialogue_gate,
                "raw_allowed": False,
                "allowed": True,
                "advisory": True,
                "reason": (
                    "La simulacion puede continuar con su catalogo conocido. "
                    "Un reconocimiento actualizara los objetos visibles."
                ),
            }
            turn.spoken_response = response_planner.for_perception_catalog_fallback(
                turn.spoken_response
            )
            payload["spoken_response"] = turn.spoken_response
            payload["scan_gate"] = dialogue_gate
        elif (
            dialogue_gate
            and dialogue_gate.get("enabled")
            and not dialogue_gate.get("allowed")
        ):
            gate_reason = str(
                dialogue_gate.get("reason")
                or "La accion sobre objetos requiere un inventario valido y fresco."
            )
            turn.execution_ready = False
            turn.requires_confirmation = False
            turn.blocked = True
            turn.reason = gate_reason
            turn.candidate_command_text = None
            turn.object_allowed_actions = []
            turn.object_blocked_actions = list(
                dict.fromkeys([*turn.object_blocked_actions, "scan_first"])
            )
            turn.suggested_replies = ["explore_environment", "report_status"]
            turn.spoken_response = response_planner.for_blocked_reason(gate_reason)
            payload["scan_gate"] = dialogue_gate
            payload.update(turn.to_dict())
        auto_execute_enabled = bool(
            resolved_settings.simulation_auto_execute_dialogue
            and _current_target_mode() == "SIMULATION"
        )
        priority_auto_execute = bool(
            simulation_immediate_priority
            and dialogue_action == priority_action
            and turn.candidate_command_text
            and not (runtime_action_active and priority_action == "stop")
        )
        automatic_dispatch_enabled = auto_execute_enabled or priority_auto_execute
        auto_execute_eligible = bool(
            automatic_dispatch_enabled
            and (not runtime_action_active or priority_auto_execute)
            and not turn.runtime_cancel_requested
            and turn.execution_ready
            and not turn.blocked
            and not turn.safety_lock
            and turn.candidate_command_text
        )
        payload["auto_execution"] = {
            "enabled": automatic_dispatch_enabled,
            "eligible": auto_execute_eligible,
            "dispatched": False,
            "mode": _current_target_mode(),
            "policy": "simulation_safe_actions_only",
            "hardware_confirmation_unchanged": True,
        }
        if auto_execute_eligible:
            expected = str(turn.candidate_command_text or "").strip()
            try:
                automatic = await dialogue_execute(
                    DialogueExecuteRequest(
                        session_id=request.session_id,
                        expected_command_text=expected,
                        explicit_confirm=True,
                        source=f"{request.source}_simulation_auto",
                    ),
                    http_request,
                    response,
                )
            except HTTPException as exc:
                payload["auto_execution"].update(
                    {
                        "error": exc.detail,
                        "reason": "dispatch_rejected",
                    }
                )
            else:
                execution = automatic.get("execution")
                outcome = (
                    execution.get("outcome") if isinstance(execution, dict) else None
                )
                runtime_feedback = automatic.get("runtime_feedback")
                dialogue_snapshot = automatic.get("dialogue_state")
                executed = bool(isinstance(outcome, dict) and outcome.get("executed"))
                payload["auto_execution"].update(
                    {
                        "dispatched": executed,
                        "execution": automatic,
                        "completion_requires_action_state": bool(
                            isinstance(runtime_feedback, dict)
                            and runtime_feedback.get("completion_requires_action_state")
                        ),
                    }
                )
                if executed:
                    payload["execution_ready"] = False
                    payload["requires_confirmation"] = False
                    payload["candidate_command_text"] = None
                    payload["manual_confirmation_required"] = False
                    if isinstance(dialogue_snapshot, dict):
                        # The turn was parsed before the automatic handoff.  The
                        # response must expose the post-dispatch state as well,
                        # otherwise the UI briefly reports "object detected"
                        # while the runtime is already navigating.
                        snapshot_graph_node = str(
                            dialogue_snapshot.get("graph_node") or ""
                        ).strip()
                        snapshot_formal_state = str(
                            dialogue_snapshot.get("formal_state") or ""
                        ).strip()
                        if snapshot_graph_node:
                            payload["graph_node"] = snapshot_graph_node
                        if snapshot_formal_state:
                            payload["formal_state"] = snapshot_formal_state
                        if "reason" in dialogue_snapshot:
                            payload["reason"] = dialogue_snapshot.get("reason")
                        if "safety_lock" in dialogue_snapshot:
                            payload["safety_lock"] = dialogue_snapshot.get(
                                "safety_lock"
                            )
                        payload["active_task"] = dialogue_snapshot.get("active_task")
                        payload["recent_tasks"] = list(
                            dialogue_snapshot.get("recent_tasks") or []
                        )
                        semantic_frame = payload.get("semantic_frame")
                        if isinstance(semantic_frame, dict):
                            if snapshot_graph_node:
                                semantic_frame["graph_node"] = snapshot_graph_node
                            if snapshot_formal_state:
                                semantic_frame["formal_state"] = snapshot_formal_state
                    initial_spoken = (
                        str(runtime_feedback.get("initial_spoken_response") or "")
                        if isinstance(runtime_feedback, dict)
                        else ""
                    ).strip()
                    snapshot_spoken = (
                        str(dialogue_snapshot.get("spoken_response") or "")
                        if isinstance(dialogue_snapshot, dict)
                        else ""
                    ).strip()
                    payload["spoken_response"] = (
                        initial_spoken
                        or snapshot_spoken
                        or "Entendido. Ya he iniciado la accion."
                    )
        priority_fallback_required = bool(
            simulation_immediate_priority
            and not turn.runtime_cancel_requested
            and not payload["auto_execution"]["dispatched"]
            and (
                turn.safety_lock
                or runtime_action_active
                or priority_action == "emergency_abort_to_safe_zone"
            )
        )
        if priority_fallback_required:
            # A safety contingency has no candidate, and a one-word emergency can
            # be unknown to dialogue. Neither case may delay the deterministic stop.
            if turn.safety_lock:
                priority_execution = await emergency_stop()
            else:
                priority_execution = await text_command(
                    TextCommandRequest(
                        text=priority_text,
                        auto_confirm=True,
                        confirmation_count=1,
                        source=f"{request.source}_simulation_priority",
                        allow_preempt=True,
                    ),
                    http_request,
                    response,
                )
            priority_outcome = priority_execution.get("outcome")
            priority_executed = bool(
                isinstance(priority_outcome, dict)
                and priority_outcome.get("accepted")
                and priority_outcome.get("executed")
            )
            priority_runtime_feedback = _runtime_feedback_for_execution(
                priority_execution
            )
            payload["auto_execution"].update(
                {
                    "enabled": True,
                    "eligible": True,
                    "dispatched": priority_executed,
                    "execution": {
                        "dialogue_handoff": {
                            "session_id": request.session_id,
                            "candidate_consumed": False,
                            "explicit_confirm": False,
                            "source": f"{request.source}_simulation_priority",
                        },
                        "execution": priority_execution,
                        "runtime_feedback": priority_runtime_feedback,
                        "dialogue_state": app.state.dialogue_manager.snapshot(
                            request.session_id
                        ),
                    },
                    "completion_requires_action_state": bool(
                        runtime_action_active
                        or priority_runtime_feedback.get(
                            "completion_requires_action_state"
                        )
                    ),
                }
            )
            payload["manual_confirmation_required"] = False
            payload["spoken_response"] = (
                "Parada inmediata ejecutada. Mantengo el bloqueo de seguridad "
                "hasta que reinicies la sesion."
                if turn.safety_lock
                else "He pedido detener la tarea. Te aviso cuando quede cancelada."
            )
            if runtime_action_active and priority_action == "stop":
                if not turn.safety_lock:
                    dialogue_snapshot = (
                        app.state.dialogue_manager.record_runtime_cancel_dispatch(
                            session_id=request.session_id,
                            outcome=priority_outcome,
                        )
                    )
                    payload["active_task"] = dialogue_snapshot.get("active_task")
                    payload["recent_tasks"] = list(
                        dialogue_snapshot.get("recent_tasks") or []
                    )
                runtime_cancel_payload = {
                    "requested": True,
                    "dispatched": priority_executed,
                    "dispatch": priority_execution,
                    "completion_requires_action_state": True,
                    "final_state_source": "/api/runtime/events",
                    "runtime_action_id": runtime_state.get("action_id"),
                    "runtime_action": runtime_state.get("action"),
                    "runtime_phase_before_dispatch": runtime_state.get("phase"),
                }
        if runtime_cancel_payload is not None:
            if runtime_cancel_payload["dispatched"]:
                # The stop command has completed locally, while the interrupted
                # action remains preempting until action_state reports terminal truth.
                payload["graph_node"] = "task_complete"
                payload["formal_state"] = app.state.dialogue_manager.formal_state_for(
                    "task_complete"
                )
                payload["candidate_command_text"] = None
                payload["execution_ready"] = False
                payload["requires_confirmation"] = False
                payload["manual_confirmation_required"] = False
                payload["runtime_cancel_requested"] = True
                semantic_frame = payload.get("semantic_frame")
                if isinstance(semantic_frame, dict):
                    semantic_frame["graph_node"] = payload["graph_node"]
                    semantic_frame["formal_state"] = payload["formal_state"]
            payload["runtime_cancel"] = runtime_cancel_payload
        return payload

    @app.get("/api/dialogue-state")
    async def dialogue_state(session_id: str = "default") -> dict[str, object]:
        app.state.dialogue_manager.sync_runtime_state(
            session_id,
            runtime_action_store.snapshot(),
        )
        return {
            **app.state.dialogue_manager.snapshot(session_id),
            "deployment_profile": _current_deployment_profile(),
        }

    @app.post("/api/dialogue-reset")
    async def dialogue_reset(session_id: str = "default") -> dict[str, object]:
        canceled_confirmations = _reset_hardware_browser_capabilities()
        return {
            **app.state.dialogue_manager.reset(session_id),
            "deployment_profile": _current_deployment_profile(),
            "hardware_confirmations_canceled": canceled_confirmations,
        }

    @app.get("/api/dialogue-session-health")
    async def dialogue_session_health() -> dict[str, object]:
        return app.state.dialogue_manager.lifecycle_snapshot()

    @app.post("/api/dialogue-execute")
    async def dialogue_execute(
        request: DialogueExecuteRequest,
        http_request: Request,
        response: Response,
    ) -> dict[str, object]:
        snapshot = app.state.dialogue_manager.snapshot(request.session_id)
        pending = snapshot.get("last_candidate_command_text")
        expected = request.expected_command_text.strip()
        if not pending:
            raise HTTPException(
                status_code=409,
                detail="No hay una accion candidata pendiente en esa sesion.",
            )
        if str(pending).strip() != expected:
            raise HTTPException(
                status_code=409,
                detail="La accion candidata ha cambiado; vuelve a previsualizar.",
            )
        if snapshot.get("safety_lock"):
            raise HTTPException(
                status_code=409,
                detail="La sesion mantiene un bloqueo de seguridad activo.",
            )
        if not request.explicit_confirm:
            raise HTTPException(
                status_code=409,
                detail="La ejecucion conversacional requiere confirmacion explicita.",
            )

        pending_overrides = snapshot.get("pending_parameter_overrides")
        parameter_overrides = (
            dict(pending_overrides) if isinstance(pending_overrides, dict) else {}
        )
        target_object_id = str(snapshot.get("target_object_id") or "").strip()
        if not parameter_overrides and target_object_id:
            # target_object_id is durable dialogue state. The full parameters are
            # rebuilt by _validated_perception_overrides from the current inventory.
            parameter_overrides = {"object_id": target_object_id}

        command = parser.parse(expected, source=request.source)
        decision = safety_supervisor.evaluate(command)
        if not decision.allowed:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "dialogue_candidate_blocked",
                    "reason": decision.reason,
                    "safety_level": decision.safety_level,
                },
            )

        execution_payload = await text_command(
            TextCommandRequest(
                text=expected,
                auto_confirm=True,
                confirmation_count=2 if request.double_confirm else 1,
                hardware_challenge_id=request.hardware_challenge_id,
                hardware_confirm=request.hardware_confirm,
                source=request.source,
                parameter_overrides=parameter_overrides or None,
            ),
            http_request,
            response,
        )
        outcome = execution_payload.get("outcome")
        if not isinstance(outcome, dict):
            raise HTTPException(
                status_code=502,
                detail="El runtime no devolvio un outcome estructurado.",
            )
        hardware_confirmation = execution_payload.get("hardware_confirmation")
        confirmation_status = (
            str(hardware_confirmation.get("status") or "")
            if isinstance(hardware_confirmation, dict)
            else ""
        )
        confirmation_authorized = bool(
            hardware_confirmation.get("authorized")
            if isinstance(hardware_confirmation, dict)
            else False
        )
        candidate_consumed = not (
            confirmation_status in {"pending", "approved"}
            and not confirmation_authorized
        )
        try:
            if candidate_consumed:
                dialogue_snapshot = app.state.dialogue_manager.record_execution(
                    session_id=request.session_id,
                    expected_command_text=expected,
                    outcome=outcome,
                    command_action=str(_label_value(command.action) or ""),
                )
            else:
                dialogue_snapshot = (
                    app.state.dialogue_manager.preserve_pending_candidate(
                        session_id=request.session_id,
                        expected_command_text=expected,
                    )
                )
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        runtime_feedback = _runtime_feedback_for_execution(execution_payload)
        return {
            "dialogue_handoff": {
                "session_id": request.session_id,
                "candidate_consumed": candidate_consumed,
                "explicit_confirm": True,
                "source": request.source,
            },
            "execution": execution_payload,
            "runtime_feedback": runtime_feedback,
            "dialogue_state": dialogue_snapshot,
        }

    @app.get("/api/lab-plan")
    async def lab_plan() -> dict[str, object]:
        return {
            **LAB_REAL_PLAN,
            "current": {
                "target_mode": _current_target_mode(),
                "deployment_profile": _current_deployment_profile(),
                "real_motion_enabled": _real_motion_enabled(),
                "gateway_mode": mode_name,
            },
            "action_profiles": LAB_ACTION_PROFILES,
        }

    @app.get("/api/lab-interaction-kit")
    async def lab_interaction_kit() -> dict[str, object]:
        graph = app.state.assistant_graph
        object_classes = graph.get("object_classes", {})
        return {
            "version": "2026.05.lab-interaction-kit-v1",
            "purpose": (
                "Objetos fisicos portables para probar HRI en un laboratorio de "
                "robotica sin asumir equipamiento especial del entorno."
            ),
            "current": {
                "target_mode": _current_target_mode(),
                "deployment_profile": _current_deployment_profile(),
                "real_motion_enabled": _real_motion_enabled(),
                "gateway_mode": mode_name,
            },
            "items": LAB_INTERACTION_KIT,
            "graph_affordances": {
                str(item["hri_class"]): object_classes.get(str(item["hri_class"]), {})
                for item in LAB_INTERACTION_KIT
                if isinstance(object_classes, dict)
            },
            "recommended_first_real_sequence": [
                "robot, estado",
                "robot, saca una foto",
                "robot, inspecciona el marcador 23",
                "robot, inspecciona el cono naranja",
                "robot, busca la pelota naranja",
                "robot para",
            ],
            "do_not_start_with": [
                "bandejas cargadas",
                "objetos de cristal",
                "herramientas cortantes",
                "movimiento autonomo Nav2 sin mapa real",
                "brazo D1 real sin interfaz MoveIt validada",
            ],
        }

    @app.get("/api/lab-session-checklist")
    async def lab_session_checklist() -> dict[str, object]:
        return {
            **LAB_SESSION_CHECKLIST,
            "current": {
                "target_mode": _current_target_mode(),
                "deployment_profile": _current_deployment_profile(),
                "real_motion_enabled": _real_motion_enabled(),
                "gateway_mode": mode_name,
            },
            "linked_endpoints": {
                "lab_plan": "/api/lab-plan",
                "interaction_kit": "/api/lab-interaction-kit",
                "contract_audit": "/api/hri-contract-audit",
                "dialogue": "/api/dialogue-turn",
            },
        }

    @app.get("/api/lab-day-brief")
    async def lab_day_brief() -> dict[str, object]:
        return {
            **LAB_DAY_BRIEF,
            "current": {
                "target_mode": _current_target_mode(),
                "deployment_profile": _current_deployment_profile(),
                "real_motion_enabled": _real_motion_enabled(),
                "gateway_mode": mode_name,
            },
            "linked_endpoints": {
                "checklist": "/api/lab-session-checklist",
                "lab_plan": "/api/lab-plan",
                "interaction_kit": "/api/lab-interaction-kit",
                "contract_audit": "/api/hri-contract-audit",
                "activity": "/api/activity/recent",
            },
        }

    @app.get("/api/lab-voice-cheatsheet")
    async def lab_voice_cheatsheet() -> dict[str, object]:
        return {
            **LAB_VOICE_CHEATSHEET,
            "current": {
                "target_mode": _current_target_mode(),
                "deployment_profile": _current_deployment_profile(),
                "real_motion_enabled": _real_motion_enabled(),
            },
            "linked_endpoints": {
                "action_contract": "/api/action-contract",
                "dialogue": "/api/dialogue-turn",
                "lab_day_brief": "/api/lab-day-brief",
            },
        }

    @app.get("/api/operator-launchers")
    async def operator_launchers() -> dict[str, object]:
        return {
            **_operator_launchers_with_simulation_profile(),
            "current": {
                "target_mode": _current_target_mode(),
                "deployment_profile": _current_deployment_profile(),
                "simulation_robot_profile": _simulation_robot_profile(),
                "simulation_robot_label": _simulation_robot_label(),
                "real_motion_enabled": _real_motion_enabled(),
                "gateway_mode": mode_name,
            },
            "linked_endpoints": {
                "action_contract": "/api/action-contract",
                "runtime_contract": "/api/runtime-contract",
                "lab_day_brief": "/api/lab-day-brief",
                "activity": "/api/activity/recent",
                "hri_contract_audit": "/api/hri-contract-audit",
            },
        }

    @app.get("/api/project-framing")
    async def project_framing() -> dict[str, object]:
        return {
            **PROJECT_FRAMING,
            "current": {
                "target_mode": _current_target_mode(),
                "deployment_profile": _current_deployment_profile(),
                "real_motion_enabled": _real_motion_enabled(),
            },
            "linked_docs": [
                "docs/usuario/25_Reencuadre_formal_TFG_HRI.md",
                "docs/usuario/22_Asistente_proactivo_y_grafo_HRI.md",
                "docs/usuario/23_Roadmap_final_asistente_laboratorio.md",
            ],
            "linked_endpoints": {
                "assistant_graph": "/api/assistant-graph",
                "assistant_capabilities": "/api/assistant-capabilities",
                "action_contract": "/api/action-contract",
                "lab_day_brief": "/api/lab-day-brief",
            },
        }

    @app.get("/api/environment")
    async def environment() -> dict[str, object]:
        perception_snapshot = perception_inventory_store.snapshot()
        zones = _environment_with_perception(environment_state, perception_snapshot)
        return {
            "mode": mode_name,
            "known_zones": zones,
            "validated_count": sum(1 for zone in zones if bool(zone.get("validated"))),
            "perception": {
                "topic": PERCEPTION_INVENTORY_TOPIC,
                "available": bool(perception_snapshot.get("available")),
                "scenario": perception_snapshot.get("scenario"),
                "mode": perception_snapshot.get("mode"),
                "updated_at": perception_snapshot.get("updated_at"),
                "detection_count": perception_snapshot.get("detection_count", 0),
                "summary": perception_snapshot.get("summary", {}),
                "requires_real_perception_replacement": bool(
                    perception_snapshot.get("requires_real_perception_replacement")
                ),
            },
        }

    @app.post("/api/update-environment")
    async def update_environment(update: EnvironmentUpdateRequest) -> dict[str, object]:
        if not update.name.strip():
            raise HTTPException(
                status_code=400, detail="El nombre de zona no puede estar vacio."
            )
        if not 0.0 <= update.confidence <= 1.0:
            raise HTTPException(
                status_code=400, detail="confidence debe estar entre 0 y 1."
            )
        key = update.name.strip().lower().replace(" ", "_")
        record = {
            "name": key,
            "label": update.name.strip(),
            "x_m": round(update.x_m, 3),
            "y_m": round(update.y_m, 3),
            "kind": update.kind,
            "source": update.source,
            "confidence": round(update.confidence, 3),
            "validated": update.validated,
        }
        environment_state[key] = record
        return {"accepted": True, "zone": record, "known_zones": len(environment_state)}

    @app.get("/api/status")
    async def status() -> dict[str, object]:
        if ros_client is not None:
            return {
                "mode": mode_name,
                "run_id": run_id,
                "service_name": resolved_settings.ros_service_name,
                "activity_root": str(resolved_settings.activity_root),
                "command_log_path": str(resolved_settings.command_log_path),
                "diagnostics_root": str(resolved_settings.diagnostics_root),
                "tts": tts_service.status().__dict__,
            }
        snapshot = task_manager.snapshot()
        snapshot["activity_root"] = str(resolved_settings.activity_root)
        snapshot["command_log_path"] = str(resolved_settings.command_log_path)
        snapshot["diagnostics_root"] = str(resolved_settings.diagnostics_root)
        snapshot["run_id"] = run_id
        snapshot["mode"] = mode_name
        snapshot["tts"] = tts_service.status().__dict__
        return snapshot

    @app.get("/api/tts/status")
    async def tts_status() -> dict[str, object]:
        return tts_service.status().__dict__

    @app.post("/api/tts/speak")
    async def tts_speak(
        http_request: Request, request: TextToSpeechRequest
    ) -> dict[str, object]:
        try:
            result = await _run_blocking_voice_work(
                coordinator=voice_work,
                kind="tts",
                request=http_request,
                timeout_seconds=resolved_settings.piper_timeout_seconds,
                work=lambda cancel_event: tts_service.speak(
                    request.text, cancel_event=cancel_event
                ),
            )
        except VoiceChannelBusy as exc:
            raise HTTPException(
                status_code=409,
                detail={"code": "half_duplex_busy", "reason": str(exc)},
            ) from exc
        except (VoiceWorkCancelled, TTSCancelled) as exc:
            raise HTTPException(
                status_code=409,
                detail={"code": "voice_work_cancelled", "reason": str(exc)},
            ) from exc
        except VoiceWorkTimeout as exc:
            raise HTTPException(
                status_code=504,
                detail={"code": "tts_timeout", "reason": str(exc)},
            ) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return result.__dict__

    @app.get("/api/tts/audio/{filename}")
    async def tts_audio(filename: str) -> FileResponse:
        try:
            audio_path = tts_service.resolve_audio_path(filename)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not audio_path.exists():
            raise HTTPException(status_code=404, detail="Audio TTS no encontrado.")
        return FileResponse(audio_path, media_type="audio/wav")

    @app.get("/api/metrics")
    async def metrics() -> dict[str, object]:
        payload = metrics_store.snapshot()
        payload["run_id"] = run_id
        payload["mode"] = mode_name
        return payload

    @app.get("/api/diagnostics/summary")
    async def diagnostics_summary() -> dict[str, object]:
        recent_items = activity_store.recent(5)
        latest_bundle = diagnostics_bundle_path(resolved_settings.diagnostics_root)
        return {
            "status": "ok",
            "run_id": run_id,
            "mode": mode_name,
            "health": {
                "transcriber": resolved_settings.transcriber_backend,
                "language": resolved_settings.language,
                "ros_orchestrator": resolved_settings.use_ros_orchestrator,
            },
            "paths": {
                "activity_root": str(resolved_settings.activity_root),
                "command_log_path": str(resolved_settings.command_log_path),
                "diagnostics_root": str(resolved_settings.diagnostics_root),
                "bundle_latest": str(latest_bundle),
            },
            "artifacts": {
                "bundle_latest_exists": latest_bundle.exists(),
                "recent_activity_count": len(recent_items),
                "latest_event_id": (
                    recent_items[0]["event_id"] if recent_items else None
                ),
                "metrics": metrics_store.snapshot()["totals"],
            },
        }

    @app.get("/api/diagnostics/bundle/latest")
    async def diagnostics_bundle_latest() -> FileResponse:
        latest_bundle = diagnostics_bundle_path(resolved_settings.diagnostics_root)
        if not latest_bundle.exists():
            raise HTTPException(
                status_code=404,
                detail="Todavia no existe un bundle diagnostico generado.",
            )
        return FileResponse(latest_bundle)

    @app.get("/api/activity/recent")
    async def activity_recent(limit: int | None = None) -> dict[str, object]:
        resolved_limit = limit or resolved_settings.activity_recent_limit
        return {
            "items": activity_store.recent(max(1, min(resolved_limit, 50))),
            "root": str(resolved_settings.activity_root),
        }

    @app.get("/api/activity/events/{event_id}")
    async def activity_event(event_id: str) -> dict[str, object]:
        event = activity_store.get_event(event_id)
        if event is None:
            raise HTTPException(status_code=404, detail="No existe ese evento.")
        return event

    @app.get("/api/activity/audio/{event_id}")
    async def activity_audio(event_id: str) -> FileResponse:
        audio_path = activity_store.get_audio_path(event_id)
        if audio_path is None:
            raise HTTPException(
                status_code=404, detail="No existe audio para ese evento."
            )
        return FileResponse(audio_path)

    def _enforce_scan_first_gate(
        *,
        command_id: str,
        text: str,
        command,
        source: str,
    ) -> None:
        """Puerta scan-first compartida por TODAS las entradas (texto, voz, grafo).

        Fuente unica de la politica: tanto /api/text-command como /api/audio-command
        la aplican, de modo que la voz no pueda evitar el barrido 360 (e inventario
        validado en hardware) antes de actuar sobre objetos. Lanza 409
        scan_first_blocked cuando la puerta esta activa y no permite la accion.
        """
        guard_action = str(_label_value(command.action) or "")
        if guard_action == "explore_environment":
            if _current_target_mode().startswith("HARDWARE"):
                scan_review_store.invalidate(
                    "Se ha iniciado un nuevo barrido; requiere revision al terminar."
                )
            else:
                invalidate_simulation_discovery_inventory(
                    "Se ha iniciado un nuevo reconocimiento; el inventario anterior "
                    "deja de ser utilizable hasta completarlo."
                )
        gate = current_scan_gate(guard_action)
        if gate.get("enabled") and not gate.get("allowed"):
            if simulation_scan_gate_is_advisory():
                return
            hri_ledger.record(
                command_id=command_id,
                text=text,
                action=guard_action,
                source=source,
                state="blocked",
                reason=str(gate.get("reason") or ""),
            )
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "scan_first_blocked",
                    "action": guard_action,
                    **gate,
                },
            )

    def _recover_unknown_text(text: str, source: str):
        """Parsea con el parser cerrado y, si NO entiende, intenta recuperar.

        La parte central del TFG es que el robot nos entienda. Si el parser cerrado
        devuelve UNKNOWN, el SemanticInterpreter opcional y la ayuda de voz pueden
        proponer un comando CANONICO. Ese canonico se RE-PARSEA por el MISMO parser
        cerrado: ningun modelo publica ROS ni ejecuta acciones. Solo se recupera
        con confianza suficiente y si el canonico re-parsea a una accion valida.
        Devuelve (texto_efectivo, comando, recuperacion): el texto efectivo es el
        canonico recuperado, para que TODOS los caminos ejecuten lo mismo. El texto
        original se conserva para trazas/transcripcion.
        """
        command = parser.parse(text, source=source)
        if str(_label_value(command.action) or "") != "unknown":
            return text, command, {"applied": False}
        semantic_recovery = _recover_unknown_text_via_semantic_interpreter(text, source)
        if semantic_recovery is not None:
            return (
                str(semantic_recovery["canonical_text"]),
                semantic_recovery["command"],
                semantic_recovery,
            )
        interpretation = _speech_aid_interpret(text, rule_action="unknown")
        if interpretation.decision == "execute" and interpretation.canonical_command:
            recovered = parser.parse(
                interpretation.canonical_command, source=f"{source}+speech_aid"
            )
            if str(_label_value(recovered.action) or "") != "unknown":
                return (
                    interpretation.canonical_command,
                    recovered,
                    {
                        "applied": True,
                        "method": "speech_aid",
                        "canonical_text": interpretation.canonical_command,
                        "reason": "speech_aid_reparsed_by_closed_parser",
                    },
                )
        return text, command, {"applied": False}

    def _closed_runtime_admission(text: str, source: str):
        """Classify runtime priority before optional semantic/cloud recovery."""
        command = parser.parse(text, source=source)
        action = str(_label_value(command.action) or "")
        if action != "unknown":
            return text, command, {"applied": False}

        interpretation = _speech_aid_interpret(text, rule_action="unknown")
        if interpretation.decision != "execute" or not interpretation.canonical_command:
            return text, command, {"applied": False}
        recovered = parser.parse(
            interpretation.canonical_command,
            source=f"{source}+speech_aid_runtime_admission",
        )
        recovered_action = str(_label_value(recovered.action) or "")
        if recovered_action not in PRIORITY_RUNTIME_ACTIONS:
            return text, command, {"applied": False}
        return (
            interpretation.canonical_command,
            recovered,
            {
                "applied": True,
                "method": "speech_aid",
                "canonical_text": interpretation.canonical_command,
                "reason": "priority_command_reparsed_before_runtime_admission",
            },
        )

    def _enforce_runtime_serialization(
        *,
        command_id: str,
        text: str,
        action: str,
        source: str,
        allow_preempt: bool = False,
    ) -> None:
        if allow_preempt:
            return
        busy_rejection = _runtime_busy_rejection(
            runtime_action_store.snapshot(), action
        )
        if busy_rejection is None:
            return
        hri_ledger.record(
            command_id=command_id,
            text=text,
            action=action,
            source=source,
            state="rejected_runtime_busy",
            reason=str(busy_rejection.get("reason") or ""),
        )
        raise HTTPException(status_code=409, detail=busy_rejection)

    def _record_successful_command_in_ledger(
        *,
        command_id: str,
        text: str,
        source: str,
        payload: dict[str, object],
    ) -> None:
        command_data = payload.get("command") or {}
        outcome_data = payload.get("outcome") or {}
        if not bool(outcome_data.get("executed")):
            return
        action_label = str(_label_value(command_data.get("action")) or "")
        ledger_state = (
            "executing" if action_label in LONG_RUNNING_RUNTIME_ACTIONS else "completed"
        )
        hri_ledger.record(
            command_id=command_id,
            text=text,
            action=action_label,
            target=str(_label_value(command_data.get("target")) or ""),
            source=source,
            state=ledger_state,
            reason=str(outcome_data.get("message") or ""),
        )
        if ledger_state == "executing":
            # The hardware service can return only after its terminal state was
            # already observed. Reconcile that exact state after recording so the
            # ledger retains the command_id <-> action_id binding.
            runtime_state = runtime_action_store.snapshot()
            if (
                str(runtime_state.get("command_id") or "") == command_id
                and str(runtime_state.get("action") or "") == action_label
            ):
                hri_ledger.settle_from_runtime(runtime_state)
        bridge_event = go2_bridge_store.command_snapshot(command_id)
        if bridge_event is not None:
            hri_ledger.settle_from_bridge(bridge_event)

    @app.post("/api/text-command")
    async def text_command(
        request: TextCommandRequest,
        http_request: Request,
        response: Response,
    ) -> dict[str, object]:
        command_id = build_command_id()
        total_started_at = perf_counter()
        parsing_started_at = perf_counter()
        admission_text, admission_command, admission_recovery = (
            _closed_runtime_admission(request.text, request.source)
        )
        admission_action = str(_label_value(admission_command.action) or "")
        if admission_action in {"stop", "emergency_abort_to_safe_zone"}:
            voice_work.cancel_active(f"priority_{admission_action}")
        _enforce_runtime_serialization(
            command_id=command_id,
            text=request.text,
            action=admission_action,
            source=request.source,
            allow_preempt=request.allow_preempt,
        )

        if admission_action != "unknown" or admission_recovery.get("applied"):
            effective_text = admission_text
            command = admission_command
            semantic_recovery = admission_recovery
        else:
            effective_text, command, semantic_recovery = await asyncio.to_thread(
                _recover_unknown_text, request.text, request.source
            )
        guard_action = str(_label_value(command.action) or "")
        _enforce_scan_first_gate(
            command_id=command_id,
            text=request.text,
            command=command,
            source=request.source,
        )
        parameter_overrides = _validated_perception_overrides(
            request.parameter_overrides,
            perception_inventory_store.snapshot(),
        )
        if parameter_overrides:
            command.parameters = {
                **command.parameters,
                **parameter_overrides,
            }
        command.command_id = command_id
        parsing_seconds = perf_counter() - parsing_started_at
        decision = safety_supervisor.evaluate(command)
        confirmation_result: HardwareConfirmationResult | None = None
        browser_capability: _HardwareBrowserCapability | None = None
        if decision.allowed:
            try:
                confirmation_result, browser_capability = (
                    _advance_hardware_confirmation(
                        command=command,
                        command_id=command_id,
                        decision=decision,
                        challenge_id=request.hardware_challenge_id,
                        confirm=request.hardware_confirm,
                        http_request=http_request,
                        response=response,
                    )
                )
            except (RuntimeError, ValueError) as exc:
                raise HTTPException(status_code=503, detail=str(exc)) from exc
        dispatch_confirmation_count = _confirmation_count_for_dispatch(
            request.auto_confirm,
            request.confirmation_count,
            confirmation_result,
        )
        dispatch_auto_confirm = (
            False
            if _current_target_mode() == "HARDWARE" or confirmation_result is not None
            else request.auto_confirm
        )
        operator_authorization = (
            confirmation_result.authorization
            if confirmation_result is not None
            else None
        )
        if confirmation_result is not None and not confirmation_result.authorized:
            payload = _hardware_confirmation_pending_payload(
                transcription={
                    "backend": "text",
                    "transcript": request.text,
                    "language": resolved_settings.language,
                },
                command=command,
                decision=decision,
                result=confirmation_result,
                capability=browser_capability,
                semantic_recovery=semantic_recovery,
            )
            durations = _round_durations(
                parsing_seconds=parsing_seconds,
                total_seconds=perf_counter() - total_started_at,
            )
            activity_store.record_event(
                run_id=run_id,
                command_id=command_id,
                mode=mode_name,
                input_type="text",
                source=request.source,
                auto_confirm=False,
                request_size_bytes=len(request.text.encode("utf-8")),
                transcription=payload["transcription"],
                command=payload["command"],
                outcome=payload["outcome"],
                outcome_summary=_outcome_summary(payload["outcome"]),
                durations=durations,
            )
            metrics_store.record_command(
                source=request.source,
                mode=mode_name,
                action=_label_value(command.action),
                requires_confirmation=True,
                error_code=None,
                durations=durations,
            )
            hri_ledger.record(
                command_id=command_id,
                text=request.text,
                action=str(_label_value(command.action) or ""),
                target=str(_label_value(command.target) or ""),
                source=request.source,
                state="awaiting_confirmation",
                reason=str(payload["outcome"]["message"]),
            )
            return payload
        if not decision.allowed:
            confirmations_provided = _request_confirmation_count(
                auto_confirm=request.auto_confirm,
                confirmation_count=request.confirmation_count,
            )
            state_before = getattr(task_manager, "state", "unknown")
            blocked_message = decision.reason or "Orden bloqueada por seguridad."
            if guard_action in ARM_ACTIONS:
                blocked_message = (
                    "D1 es exclusivamente de simulacion; no esta conectado al Go2 real."
                )
            outcome = {
                "accepted": False,
                "executed": False,
                "requires_confirmation": False,
                "required_confirmations": (
                    int(decision.required_confirmations)
                    if decision.requires_confirmation
                    else 0
                ),
                "confirmations_provided": confirmations_provided,
                "state_before": state_before,
                "state_after": state_before,
                "safety": _dump_model(decision),
                "execution": None,
                "message": blocked_message,
            }
            payload = {
                "transcription": {
                    "backend": "text",
                    "transcript": request.text,
                    "language": resolved_settings.language,
                },
                "command": _dump_model(command),
                "outcome": outcome,
                "semantic_recovery": _semantic_recovery_public(semantic_recovery),
            }
            durations = _round_durations(
                parsing_seconds=parsing_seconds,
                execution_seconds=0.0,
                total_seconds=perf_counter() - total_started_at,
            )
            activity_store.record_event(
                run_id=run_id,
                command_id=command_id,
                mode=mode_name,
                input_type="text",
                source=request.source,
                auto_confirm=request.auto_confirm,
                request_size_bytes=len(request.text.encode("utf-8")),
                transcription=payload["transcription"],
                command=payload["command"],
                outcome=payload["outcome"],
                outcome_summary=_outcome_summary(payload["outcome"]),
                durations=durations,
                error_code="safety_blocked",
                error=str(decision.reason or ""),
            )
            metrics_store.record_command(
                source=request.source,
                mode=mode_name,
                action=_label_value(command.action),
                requires_confirmation=False,
                error_code="safety_blocked",
                durations=durations,
            )
            hri_ledger.record(
                command_id=command_id,
                text=request.text,
                action=str(_label_value(command.action) or ""),
                target=str(_label_value(command.target) or ""),
                source=request.source,
                state="blocked",
                reason=str(decision.reason or ""),
            )
            return payload

        _enforce_runtime_serialization(
            command_id=command_id,
            text=request.text,
            action=guard_action,
            source=request.source,
            allow_preempt=request.allow_preempt,
        )

        if ros_client is not None:
            try:
                execution_started_at = perf_counter()
                payload = ros_client.submit_text_command(
                    # texto efectivo: si se recupero un UNKNOWN, el orquestador ROS
                    # reparsea el canonico y ejecuta lo mismo que valido el gateway.
                    text=effective_text,
                    source=request.source,
                    command_id=command_id,
                    auto_confirm=dispatch_auto_confirm,
                    confirmation_count=dispatch_confirmation_count,
                    parameter_overrides=parameter_overrides,
                    operator_authorization=operator_authorization,
                )
                payload["semantic_recovery"] = _semantic_recovery_public(
                    semantic_recovery
                )
                execution_seconds = perf_counter() - execution_started_at
            except RuntimeError as exc:
                durations = _round_durations(
                    execution_seconds=0.0,
                    total_seconds=perf_counter() - total_started_at,
                )
                activity_store.record_event(
                    run_id=run_id,
                    command_id=command_id,
                    mode=mode_name,
                    input_type="text",
                    source=request.source,
                    auto_confirm=request.auto_confirm,
                    request_size_bytes=len(request.text.encode("utf-8")),
                    durations=durations,
                    error_code="ros_service_error",
                    error=str(exc),
                )
                metrics_store.record_command(
                    source=request.source,
                    mode=mode_name,
                    action=None,
                    requires_confirmation=False,
                    error_code="ros_service_error",
                    durations=durations,
                )
                raise HTTPException(status_code=503, detail=str(exc)) from exc

            durations = _round_durations(
                execution_seconds=execution_seconds,
                total_seconds=perf_counter() - total_started_at,
            )
            activity_store.record_event(
                run_id=run_id,
                command_id=command_id,
                mode=mode_name,
                input_type="text",
                source=request.source,
                auto_confirm=request.auto_confirm,
                request_size_bytes=len(request.text.encode("utf-8")),
                transcription=payload.get("transcription"),
                command=payload.get("command"),
                outcome=payload.get("outcome"),
                outcome_summary=_outcome_summary(payload.get("outcome")),
                durations=durations,
            )
            metrics_store.record_command(
                source=request.source,
                mode=mode_name,
                action=_label_value(payload["command"].get("action")),
                requires_confirmation=bool(
                    payload["outcome"].get("requires_confirmation")
                ),
                error_code=None,
                durations=durations,
            )
            _record_successful_command_in_ledger(
                command_id=command_id,
                text=request.text,
                source=request.source,
                payload=payload,
            )
            _attach_hardware_confirmation(
                payload, confirmation_result, browser_capability
            )
            return payload

        execution_started_at = perf_counter()
        command.operator_authorization = operator_authorization
        outcome = task_manager.handle_command(
            command,
            auto_confirm=dispatch_auto_confirm,
            confirmation_count=dispatch_confirmation_count,
        )
        execution_seconds = perf_counter() - execution_started_at
        payload = {
            "transcription": {
                "backend": "text",
                "transcript": request.text,
                "language": resolved_settings.language,
            },
            "command": _dump_model(command),
            "outcome": _dump_model(outcome),
            "semantic_recovery": _semantic_recovery_public(semantic_recovery),
        }
        durations = _round_durations(
            parsing_seconds=parsing_seconds,
            execution_seconds=execution_seconds,
            total_seconds=perf_counter() - total_started_at,
        )
        activity_store.record_event(
            run_id=run_id,
            command_id=command_id,
            mode=mode_name,
            input_type="text",
            source=request.source,
            auto_confirm=request.auto_confirm,
            request_size_bytes=len(request.text.encode("utf-8")),
            transcription=payload["transcription"],
            command=payload["command"],
            outcome=payload["outcome"],
            outcome_summary=_outcome_summary(payload["outcome"]),
            durations=durations,
        )
        metrics_store.record_command(
            source=request.source,
            mode=mode_name,
            action=_label_value(payload["command"].get("action")),
            requires_confirmation=bool(payload["outcome"].get("requires_confirmation")),
            error_code=None,
            durations=durations,
        )
        _record_successful_command_in_ledger(
            command_id=command_id,
            text=request.text,
            source=request.source,
            payload=payload,
        )
        _attach_hardware_confirmation(payload, confirmation_result, browser_capability)
        return payload

    @app.post("/api/emergency-stop")
    async def emergency_stop() -> dict[str, object]:
        """Priority stop path for the demo UI.

        This intentionally uses the plain `stop` action, not the safe-zone abort,
        so it does not start a new navigation after cutting motion.
        """
        voice_work.cancel_active("emergency_stop")
        _reset_hardware_browser_capabilities()
        command_id = build_command_id()
        total_started_at = perf_counter()
        stop_text = "robot para"
        source = "demo_hard_stop"
        if ros_client is not None:
            direct_zero_twist_published = False
            direct_zero_twist_error: str | None = None
            try:
                direct_zero_twist_published = ros_client.publish_zero_twist()
            except RuntimeError as exc:
                direct_zero_twist_error = str(exc)
            try:
                execution_started_at = perf_counter()
                payload = ros_client.submit_text_command(
                    text=stop_text,
                    source=source,
                    command_id=command_id,
                    auto_confirm=True,
                    confirmation_count=1,
                )
                execution_seconds = perf_counter() - execution_started_at
            except RuntimeError as exc:
                durations = _round_durations(
                    total_seconds=perf_counter() - total_started_at,
                )
                activity_store.record_event(
                    run_id=run_id,
                    command_id=command_id,
                    mode=mode_name,
                    input_type="text",
                    source=source,
                    auto_confirm=True,
                    request_size_bytes=len(stop_text.encode("utf-8")),
                    durations=durations,
                    error_code="ros_service_error",
                    error=str(exc),
                )
                metrics_store.record_command(
                    source=source,
                    mode=mode_name,
                    action="stop",
                    requires_confirmation=False,
                    error_code="ros_service_error",
                    durations=durations,
                )
                raise HTTPException(status_code=503, detail=str(exc)) from exc

            durations = _round_durations(
                execution_seconds=execution_seconds,
                total_seconds=perf_counter() - total_started_at,
            )
            activity_store.record_event(
                run_id=run_id,
                command_id=command_id,
                mode=mode_name,
                input_type="text",
                source=source,
                auto_confirm=True,
                request_size_bytes=len(stop_text.encode("utf-8")),
                transcription=payload.get("transcription"),
                command=payload.get("command"),
                outcome=payload.get("outcome"),
                outcome_summary=_outcome_summary(payload.get("outcome")),
                durations=durations,
            )
            metrics_store.record_command(
                source=source,
                mode=mode_name,
                action=_label_value(payload["command"].get("action")),
                requires_confirmation=bool(
                    payload["outcome"].get("requires_confirmation")
                ),
                error_code=None,
                durations=durations,
            )
            bridge_stop_state: dict[str, object] | None = None
            if _current_target_mode() in {
                "HARDWARE_MICRO_LAB",
                "HARDWARE_MAPPED_LAB",
                "HARDWARE_FULL_LAB",
            }:
                deadline = asyncio.get_running_loop().time() + 1.5
                while asyncio.get_running_loop().time() < deadline:
                    bridge_stop_state = go2_bridge_store.command_snapshot(command_id)
                    if bridge_stop_state is not None and str(
                        bridge_stop_state.get("state") or ""
                    ) in {
                        "priority_stop_dispatched",
                        "priority_stop_failed",
                        "rejected",
                        "execution_error",
                    }:
                        break
                    await asyncio.sleep(0.025)
            bridge_state_name = str(
                (bridge_stop_state or {}).get("state") or "not_observed"
            )
            payload["emergency_stop"] = {
                "kind": "hard_stop",
                "safe_zone_navigation_started": False,
                "direct_zero_twist_published": direct_zero_twist_published,
                "direct_zero_twist_error": direct_zero_twist_error,
                "bridge_command_id": command_id,
                "sdk_stop_dispatched": bridge_state_name == "priority_stop_dispatched",
                "sdk_stop_state": bridge_state_name,
                "sdk_stop_error": (bridge_stop_state or {}).get("error"),
            }
            return payload

        parsing_started_at = perf_counter()
        command = parser.parse(stop_text, source=source)
        parsing_seconds = perf_counter() - parsing_started_at
        execution_started_at = perf_counter()
        outcome = task_manager.handle_command(command, auto_confirm=True)
        execution_seconds = perf_counter() - execution_started_at
        payload = {
            "transcription": {
                "backend": "text",
                "transcript": stop_text,
                "language": resolved_settings.language,
            },
            "command": _dump_model(command),
            "outcome": _dump_model(outcome),
            "emergency_stop": {
                "kind": "hard_stop",
                "safe_zone_navigation_started": False,
                "direct_zero_twist_published": False,
                "direct_zero_twist_error": "mock_runtime_without_ros_publisher",
            },
        }
        durations = _round_durations(
            parsing_seconds=parsing_seconds,
            execution_seconds=execution_seconds,
            total_seconds=perf_counter() - total_started_at,
        )
        activity_store.record_event(
            run_id=run_id,
            command_id=command_id,
            mode=mode_name,
            input_type="text",
            source=source,
            auto_confirm=True,
            request_size_bytes=len(stop_text.encode("utf-8")),
            transcription=payload["transcription"],
            command=payload["command"],
            outcome=payload["outcome"],
            outcome_summary=_outcome_summary(payload["outcome"]),
            durations=durations,
        )
        metrics_store.record_command(
            source=source,
            mode=mode_name,
            action=_label_value(payload["command"].get("action")),
            requires_confirmation=bool(payload["outcome"].get("requires_confirmation")),
            error_code=None,
            durations=durations,
        )
        return payload

    @app.post("/api/preview-command")
    async def preview_command(request: PreviewTextRequest) -> dict[str, object]:
        total_started_at = perf_counter()
        parsing_started_at = perf_counter()
        command = parser.parse(request.text, source=request.source)
        parsing_seconds = perf_counter() - parsing_started_at
        safety = safety_supervisor.evaluate(command)
        return {
            "transcription": {
                "backend": "text",
                "transcript": request.text,
                "language": resolved_settings.language,
            },
            "command": _dump_model(command),
            "safety": _dump_model(safety),
            "preview": {
                "would_execute": bool(
                    safety.allowed and not safety.requires_confirmation
                ),
                "requires_confirmation": bool(safety.requires_confirmation),
                "mode": mode_name,
            },
            "durations": _round_durations(
                parsing_seconds=parsing_seconds,
                total_seconds=perf_counter() - total_started_at,
            ),
        }

    @app.post("/api/audio-command")
    async def audio_command(
        http_request: Request,
        response: Response,
        audio: Annotated[UploadFile, File()],
        auto_confirm: Annotated[bool, Form()] = False,
        confirmation_count: Annotated[int | None, Form()] = None,
        hardware_challenge_id: Annotated[str | None, Form()] = None,
        hardware_confirm: Annotated[bool, Form()] = False,
        mock_transcript: Annotated[str | None, Form()] = None,
    ) -> dict[str, object]:
        command_id = build_command_id()
        total_started_at = perf_counter()
        audio_bytes = await audio.read()
        if not audio_bytes:
            raise HTTPException(
                status_code=400, detail="El archivo de audio esta vacio."
            )

        request_filename = audio.filename or "audio.webm"
        request_mime_type = audio.content_type or "application/octet-stream"

        try:
            transcription_started_at = perf_counter()
            transcription = await _run_blocking_voice_work(
                coordinator=voice_work,
                kind="asr",
                request=http_request,
                timeout_seconds=resolved_settings.asr_timeout_seconds,
                work=lambda cancel_event: transcriber.transcribe(
                    audio_bytes,
                    filename=request_filename,
                    mime_type=request_mime_type,
                    mock_transcript=mock_transcript,
                    cancel_event=cancel_event,
                ),
            )
            transcription_seconds = perf_counter() - transcription_started_at
        except (VoiceWorkCancelled, VoiceWorkTimeout, RuntimeError) as exc:
            if isinstance(exc, VoiceWorkTimeout):
                error_code = "transcriber_timeout"
                status_code = 504
            elif isinstance(exc, (VoiceWorkCancelled, TranscriptionCancelled)):
                error_code = "transcriber_cancelled"
                status_code = 409
            else:
                error_code = "transcriber_unavailable"
                status_code = 503
            durations = _round_durations(
                total_seconds=perf_counter() - total_started_at,
            )
            activity_store.record_event(
                run_id=run_id,
                command_id=command_id,
                mode=mode_name,
                input_type="audio",
                source="audio",
                auto_confirm=auto_confirm,
                request_filename=request_filename,
                request_mime_type=request_mime_type,
                request_size_bytes=len(audio_bytes),
                audio_bytes=audio_bytes,
                durations=durations,
                error_code=error_code,
                error=str(exc),
            )
            metrics_store.record_command(
                source="audio",
                mode=mode_name,
                action=None,
                requires_confirmation=False,
                error_code=error_code,
                durations=durations,
            )
            detail: object = str(exc)
            if status_code != 503:
                detail = {"code": error_code, "reason": str(exc)}
            raise HTTPException(status_code=status_code, detail=detail) from exc

        admission_text, admission_command, admission_recovery = (
            _closed_runtime_admission(transcription.transcript, "audio")
        )
        admission_action = str(_label_value(admission_command.action) or "")
        _enforce_runtime_serialization(
            command_id=command_id,
            text=transcription.transcript,
            action=admission_action,
            source="audio",
        )

        if admission_action != "unknown" or admission_recovery.get("applied"):
            effective_transcript = admission_text
            audio_command_intent = admission_command
            semantic_recovery = admission_recovery
        else:
            effective_transcript, audio_command_intent, semantic_recovery = (
                await asyncio.to_thread(
                    _recover_unknown_text, transcription.transcript, "audio"
                )
            )

        # Scan-first tambien por VOZ: la puerta se aplica tras la admision del
        # runtime y antes de cualquier despacho.
        _enforce_scan_first_gate(
            command_id=command_id,
            text=transcription.transcript,
            command=audio_command_intent,
            source="audio",
        )
        _enforce_runtime_serialization(
            command_id=command_id,
            text=transcription.transcript,
            action=str(_label_value(audio_command_intent.action) or ""),
            source="audio",
        )
        audio_command_intent.command_id = command_id
        audio_decision = safety_supervisor.evaluate(audio_command_intent)
        confirmation_result: HardwareConfirmationResult | None = None
        browser_capability: _HardwareBrowserCapability | None = None
        if audio_decision.allowed:
            try:
                confirmation_result, browser_capability = (
                    _advance_hardware_confirmation(
                        command=audio_command_intent,
                        command_id=command_id,
                        decision=audio_decision,
                        challenge_id=hardware_challenge_id,
                        confirm=hardware_confirm,
                        http_request=http_request,
                        response=response,
                    )
                )
            except (RuntimeError, ValueError) as exc:
                raise HTTPException(status_code=503, detail=str(exc)) from exc
        dispatch_confirmation_count = _confirmation_count_for_dispatch(
            auto_confirm,
            confirmation_count,
            confirmation_result,
        )
        dispatch_auto_confirm = (
            False
            if _current_target_mode() == "HARDWARE" or confirmation_result is not None
            else auto_confirm
        )
        operator_authorization = (
            confirmation_result.authorization
            if confirmation_result is not None
            else None
        )
        if not audio_decision.allowed:
            state_before = getattr(task_manager, "state", "unknown")
            payload = {
                "transcription": _dump_model(transcription),
                "command": _dump_model(audio_command_intent),
                "outcome": {
                    "accepted": False,
                    "executed": False,
                    "requires_confirmation": False,
                    "required_confirmations": (
                        int(audio_decision.required_confirmations)
                        if audio_decision.requires_confirmation
                        else 0
                    ),
                    "confirmations_provided": 0,
                    "state_before": state_before,
                    "state_after": state_before,
                    "safety": _dump_model(audio_decision),
                    "execution": None,
                    "message": (
                        audio_decision.reason or "Orden bloqueada por seguridad."
                    ),
                },
                "semantic_recovery": _semantic_recovery_public(semantic_recovery),
            }
            durations = _round_durations(
                transcription_seconds=transcription_seconds,
                total_seconds=perf_counter() - total_started_at,
            )
            activity_store.record_event(
                run_id=run_id,
                command_id=command_id,
                mode=mode_name,
                input_type="audio",
                source="audio",
                auto_confirm=False,
                request_filename=request_filename,
                request_mime_type=request_mime_type,
                request_size_bytes=len(audio_bytes),
                audio_bytes=audio_bytes,
                transcription=payload["transcription"],
                command=payload["command"],
                outcome=payload["outcome"],
                outcome_summary=_outcome_summary(payload["outcome"]),
                durations=durations,
                error_code="safety_blocked",
                error=str(audio_decision.reason or ""),
            )
            metrics_store.record_command(
                source="audio",
                mode=mode_name,
                action=_label_value(audio_command_intent.action),
                requires_confirmation=False,
                error_code="safety_blocked",
                durations=durations,
            )
            hri_ledger.record(
                command_id=command_id,
                text=transcription.transcript,
                action=str(_label_value(audio_command_intent.action) or ""),
                target=str(_label_value(audio_command_intent.target) or ""),
                source="audio",
                state="blocked",
                reason=str(audio_decision.reason or ""),
            )
            return payload
        if confirmation_result is not None and not confirmation_result.authorized:
            payload = _hardware_confirmation_pending_payload(
                transcription=_dump_model(transcription),
                command=audio_command_intent,
                decision=audio_decision,
                result=confirmation_result,
                capability=browser_capability,
                semantic_recovery=semantic_recovery,
            )
            durations = _round_durations(
                transcription_seconds=transcription_seconds,
                total_seconds=perf_counter() - total_started_at,
            )
            activity_store.record_event(
                run_id=run_id,
                command_id=command_id,
                mode=mode_name,
                input_type="audio",
                source="audio",
                auto_confirm=False,
                request_filename=request_filename,
                request_mime_type=request_mime_type,
                request_size_bytes=len(audio_bytes),
                audio_bytes=audio_bytes,
                transcription=payload["transcription"],
                command=payload["command"],
                outcome=payload["outcome"],
                outcome_summary=_outcome_summary(payload["outcome"]),
                durations=durations,
            )
            metrics_store.record_command(
                source="audio",
                mode=mode_name,
                action=_label_value(audio_command_intent.action),
                requires_confirmation=True,
                error_code=None,
                durations=durations,
            )
            return payload

        if ros_client is not None:
            try:
                execution_started_at = perf_counter()
                payload = ros_client.submit_text_command(
                    text=effective_transcript,
                    source="audio",
                    command_id=command_id,
                    auto_confirm=dispatch_auto_confirm,
                    confirmation_count=dispatch_confirmation_count,
                    operator_authorization=operator_authorization,
                )
                execution_seconds = perf_counter() - execution_started_at
            except RuntimeError as exc:
                durations = _round_durations(
                    transcription_seconds=transcription_seconds,
                    total_seconds=perf_counter() - total_started_at,
                )
                activity_store.record_event(
                    run_id=run_id,
                    command_id=command_id,
                    mode=mode_name,
                    input_type="audio",
                    source="audio",
                    auto_confirm=auto_confirm,
                    request_filename=request_filename,
                    request_mime_type=request_mime_type,
                    request_size_bytes=len(audio_bytes),
                    audio_bytes=audio_bytes,
                    transcription=_dump_model(transcription),
                    durations=durations,
                    error_code="ros_service_error",
                    error=str(exc),
                )
                metrics_store.record_command(
                    source="audio",
                    mode=mode_name,
                    action=None,
                    requires_confirmation=False,
                    error_code="ros_service_error",
                    durations=durations,
                )
                raise HTTPException(status_code=503, detail=str(exc)) from exc

            payload["transcription"] = _dump_model(transcription)
            payload["semantic_recovery"] = _semantic_recovery_public(semantic_recovery)
            durations = _round_durations(
                transcription_seconds=transcription_seconds,
                execution_seconds=execution_seconds,
                total_seconds=perf_counter() - total_started_at,
            )
            activity_store.record_event(
                run_id=run_id,
                command_id=command_id,
                mode=mode_name,
                input_type="audio",
                source="audio",
                auto_confirm=auto_confirm,
                request_filename=request_filename,
                request_mime_type=request_mime_type,
                request_size_bytes=len(audio_bytes),
                audio_bytes=audio_bytes,
                transcription=payload.get("transcription"),
                command=payload.get("command"),
                outcome=payload.get("outcome"),
                outcome_summary=_outcome_summary(payload.get("outcome")),
                durations=durations,
            )
            metrics_store.record_command(
                source="audio",
                mode=mode_name,
                action=_label_value(payload["command"].get("action")),
                requires_confirmation=bool(
                    payload["outcome"].get("requires_confirmation")
                ),
                error_code=None,
                durations=durations,
            )
            _record_successful_command_in_ledger(
                command_id=command_id,
                text=transcription.transcript,
                source="audio",
                payload=payload,
            )
            _attach_hardware_confirmation(
                payload, confirmation_result, browser_capability
            )
            return payload

        parsing_started_at = perf_counter()
        # Camino mock: ejecuta el texto efectivo (canonico recuperado si el parser
        # cerrado no entendio el transcript), coherente con la puerta y el camino ROS.
        command = parser.parse(effective_transcript, source="audio")
        command.command_id = command_id
        command.operator_authorization = operator_authorization
        parsing_seconds = perf_counter() - parsing_started_at
        execution_started_at = perf_counter()
        outcome = task_manager.handle_command(
            command,
            auto_confirm=dispatch_auto_confirm,
            confirmation_count=dispatch_confirmation_count,
        )
        execution_seconds = perf_counter() - execution_started_at
        payload = {
            "transcription": _dump_model(transcription),
            "command": _dump_model(command),
            "outcome": _dump_model(outcome),
            "semantic_recovery": _semantic_recovery_public(semantic_recovery),
        }
        durations = _round_durations(
            transcription_seconds=transcription_seconds,
            parsing_seconds=parsing_seconds,
            execution_seconds=execution_seconds,
            total_seconds=perf_counter() - total_started_at,
        )
        activity_store.record_event(
            run_id=run_id,
            command_id=command_id,
            mode=mode_name,
            input_type="audio",
            source="audio",
            auto_confirm=auto_confirm,
            request_filename=request_filename,
            request_mime_type=request_mime_type,
            request_size_bytes=len(audio_bytes),
            audio_bytes=audio_bytes,
            transcription=payload["transcription"],
            command=payload["command"],
            outcome=payload["outcome"],
            outcome_summary=_outcome_summary(payload["outcome"]),
            durations=durations,
        )
        metrics_store.record_command(
            source="audio",
            mode=mode_name,
            action=_label_value(payload["command"].get("action")),
            requires_confirmation=bool(payload["outcome"].get("requires_confirmation")),
            error_code=None,
            durations=durations,
        )
        _record_successful_command_in_ledger(
            command_id=command_id,
            text=transcription.transcript,
            source="audio",
            payload=payload,
        )
        _attach_hardware_confirmation(payload, confirmation_result, browser_capability)
        return payload

    @app.post("/api/audio-preview")
    async def audio_preview(
        http_request: Request,
        audio: Annotated[UploadFile, File()],
        mock_transcript: Annotated[str | None, Form()] = None,
    ) -> dict[str, object]:
        total_started_at = perf_counter()
        audio_bytes = await audio.read()
        if not audio_bytes:
            raise HTTPException(
                status_code=400, detail="El archivo de audio esta vacio."
            )

        request_filename = audio.filename or "audio.webm"
        request_mime_type = audio.content_type or "application/octet-stream"

        try:
            transcription_started_at = perf_counter()
            transcription = await _run_blocking_voice_work(
                coordinator=voice_work,
                kind="asr",
                request=http_request,
                timeout_seconds=resolved_settings.asr_timeout_seconds,
                work=lambda cancel_event: transcriber.transcribe(
                    audio_bytes,
                    filename=request_filename,
                    mime_type=request_mime_type,
                    mock_transcript=mock_transcript,
                    cancel_event=cancel_event,
                ),
            )
            transcription_seconds = perf_counter() - transcription_started_at
        except VoiceWorkTimeout as exc:
            raise HTTPException(
                status_code=504,
                detail={"code": "transcriber_timeout", "reason": str(exc)},
            ) from exc
        except (VoiceWorkCancelled, TranscriptionCancelled) as exc:
            raise HTTPException(
                status_code=409,
                detail={"code": "transcriber_cancelled", "reason": str(exc)},
            ) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

        parsing_started_at = perf_counter()
        command = parser.parse(transcription.transcript, source="audio_preview")
        parsing_seconds = perf_counter() - parsing_started_at
        safety = safety_supervisor.evaluate(command)
        return {
            "transcription": _dump_model(transcription),
            "command": _dump_model(command),
            "safety": _dump_model(safety),
            "preview": {
                "would_execute": bool(
                    safety.allowed and not safety.requires_confirmation
                ),
                "requires_confirmation": bool(safety.requires_confirmation),
                "mode": mode_name,
            },
            "durations": _round_durations(
                transcription_seconds=transcription_seconds,
                parsing_seconds=parsing_seconds,
                total_seconds=perf_counter() - total_started_at,
            ),
        }

    return app


app = create_app()
