from __future__ import annotations

import re
import unicodedata
import uuid
from dataclasses import dataclass, field
from time import monotonic
from typing import Any, Callable

from intent_parser import CommandAction, HighLevelCommand, RuleIntentParser
from safety_supervisor import SafetySupervisor

from .perceived_objects import (
    PerceivedObjectResolution,
    describe_detection,
    motion_block_reason,
    motion_target_ready,
    perception_parameters,
    resolve_perceived_object,
    semantic_object_ready,
)
from .response_planner import DialogueResponsePlanner

GUIDE_OBJECT_LABELS_ES: dict[str, tuple[str, str]] = {
    "backpack": ("la", "mochila"),
    "ball": ("la", "pelota"),
    "bottle": ("la", "botella"),
    "box": ("la", "caja"),
    "button": ("el", "boton"),
    "chair": ("la", "silla"),
    "cone": ("el", "cono"),
    "cup": ("la", "taza"),
    "person": ("la", "persona"),
    "soft_object": ("el", "objeto blando"),
}

GUIDE_COLOR_LABELS_ES_MASC: dict[str, str] = {
    "black": "negro",
    "blue": "azul",
    "brown": "marron",
    "green": "verde",
    "grey": "gris",
    "gray": "gris",
    "orange": "naranja",
    "purple": "morado",
    "red": "rojo",
    "white": "blanco",
    "yellow": "amarillo",
}

GUIDE_COLOR_LABELS_ES_FEM: dict[str, str] = {
    **GUIDE_COLOR_LABELS_ES_MASC,
    "black": "negra",
    "purple": "morada",
    "red": "roja",
    "white": "blanca",
    "yellow": "amarilla",
}

MOTION_REQUIRING_OBJECT_ACTIONS = {
    "approach",
    "find",
    "go",
    "push",
    "kick",
    "hold",
    "press",
}


@dataclass
class DialogueSession:
    session_id: str
    graph_node: str = "idle"
    target_object: str | None = None
    target_object_id: str | None = None
    target_descriptor: str | None = None
    target_perception_confidence: float | None = None
    pending_parameter_overrides: dict[str, Any] = field(default_factory=dict)
    pending_ambiguity_object_ids: list[str] = field(default_factory=list)
    last_candidate_action: str | None = None
    last_candidate_command_text: str | None = None
    safety_lock: str | None = None
    last_outcome: str | None = None
    last_reason: str | None = None
    active_task: dict[str, Any] | None = None
    task_history: list[dict[str, Any]] = field(default_factory=list)
    task_sequence: int = 0
    guided_route_id: str | None = None
    guided_route_index: int = -1
    guided_route_total: int = 0
    turns: int = 0
    last_activity_monotonic: float = 0.0


@dataclass
class DialogueTurn:
    session_id: str
    graph_node: str
    previous_graph_node: str
    spoken_response: str
    candidate_action: str | None = None
    candidate_command_text: str | None = None
    execution_ready: bool = False
    requires_confirmation: bool = False
    blocked: bool = False
    reason: str | None = None
    object_class: str | None = None
    object_id: str | None = None
    object_label: str | None = None
    object_descriptor: str | None = None
    perception_confidence: float | None = None
    perception_source: str | None = None
    ambiguity_candidates: list[dict[str, Any]] = field(default_factory=list)
    object_allowed_actions: list[str] = field(default_factory=list)
    object_blocked_actions: list[str] = field(default_factory=list)
    contingency: str | None = None
    safety_lock: str | None = None
    suggested_replies: list[str] = field(default_factory=list)
    next_step_options: list[dict[str, Any]] = field(default_factory=list)
    semantic_frame: dict[str, Any] = field(default_factory=dict)
    active_task: dict[str, Any] | None = None
    recent_tasks: list[dict[str, Any]] = field(default_factory=list)
    safety: dict[str, Any] | None = None
    command: dict[str, Any] | None = None
    runtime_cancel_requested: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "graph_node": self.graph_node,
            "previous_graph_node": self.previous_graph_node,
            "spoken_response": self.spoken_response,
            "candidate_action": self.candidate_action,
            "candidate_command_text": self.candidate_command_text,
            "execution_ready": self.execution_ready,
            "requires_confirmation": self.requires_confirmation,
            "blocked": self.blocked,
            "reason": self.reason,
            "object_class": self.object_class,
            "object_id": self.object_id,
            "object_label": self.object_label,
            "object_descriptor": self.object_descriptor,
            "perception_confidence": self.perception_confidence,
            "perception_source": self.perception_source,
            "ambiguity_candidates": self.ambiguity_candidates,
            "object_allowed_actions": self.object_allowed_actions,
            "object_blocked_actions": self.object_blocked_actions,
            "contingency": self.contingency,
            "safety_lock": self.safety_lock,
            "suggested_replies": self.suggested_replies,
            "next_step_options": self.next_step_options,
            "semantic_frame": self.semantic_frame,
            "active_task": self.active_task,
            "recent_tasks": self.recent_tasks,
            "safety": self.safety,
            "command": self.command,
            "runtime_cancel_requested": self.runtime_cancel_requested,
        }


class DialogueManager:
    """Closed-world dialogue layer over the existing parser and safety policy.

    The manager gives the robot proactive responses and object-aware options,
    but it never executes ROS directly. It only proposes a candidate command
    that still has to pass SafetySupervisor and TaskManager.
    """

    _OBJECT_ALIASES: dict[str, tuple[str, ...]] = {
        "bottle": ("botella", "botellin", "bote", "frasco", "bottle"),
        "cup": ("vaso", "taza", "copa", "recipiente", "cup", "mug"),
        "ball": ("pelota", "bola", "balon", "ball"),
        "soft_object": (
            "peluche",
            "cubo blando",
            "bloque blando",
            "espuma",
            "objeto blando",
            "soft object",
            "foam block",
        ),
        "marker": ("marcador", "aruco", "etiqueta", "tag", "marker"),
        "button": ("boton", "pulsador", "interruptor", "button"),
        "box": ("caja", "paquete", "contenedor", "box"),
        "cone": ("cono", "baliza", "pilon", "cono naranja", "cone", "beacon"),
        "backpack": ("mochila", "macuto", "backpack"),
        "chair": ("silla", "asiento", "chair"),
        "tray": ("bandeja", "charola", "tray"),
        "tool": (
            "herramienta",
            "destornillador",
            "alicate",
            "llave inglesa",
            "llave",
            "tool",
        ),
        "person": ("persona", "usuario", "humano", "visitante", "operador", "person"),
        "obstacle": (
            "obstaculo",
            "obstaculos",
            "barrera",
            "columna",
            "pared",
            "obstacle",
        ),
        "charging_station": (
            "estacion de carga",
            "zona de carga",
            "cargador",
            "charging station",
        ),
        "safe_zone": (
            "zona segura",
            "punto seguro",
            "zona de inicio",
            "inicio",
            "safe zone",
        ),
        "inspection_zone": (
            "zona de inspeccion",
            "estacion de inspeccion",
            "area de inspeccion",
            "inspection zone",
        ),
    }

    _COLOR_WORDS = (
        "verde",
        "naranja",
        "amarillo",
        "amarilla",
        "rojo",
        "roja",
        "azul",
        "negro",
        "negra",
        "blanco",
        "blanca",
        "gris",
    )
    _LONG_RUNNING_ACTIONS = {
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

    def __init__(
        self,
        graph: dict[str, Any],
        *,
        parser: RuleIntentParser | None = None,
        safety_supervisor: SafetySupervisor | None = None,
        session_idle_timeout_s: float = 900.0,
        max_sessions: int = 64,
        clock: Callable[[], float] | None = None,
        perception_inventory_provider: Callable[[], dict[str, Any]] | None = None,
        runtime_state_provider: Callable[[], dict[str, Any]] | None = None,
        response_planner: DialogueResponsePlanner | None = None,
    ) -> None:
        if session_idle_timeout_s <= 0:
            raise ValueError("session_idle_timeout_s must be positive.")
        if max_sessions <= 0:
            raise ValueError("max_sessions must be positive.")
        self.graph = graph
        self.parser = parser or RuleIntentParser()
        self.safety_supervisor = safety_supervisor or SafetySupervisor()
        self.session_idle_timeout_s = float(session_idle_timeout_s)
        self.max_sessions = int(max_sessions)
        self._clock = clock or monotonic
        self._perception_inventory_provider = perception_inventory_provider
        self._runtime_state_provider = runtime_state_provider
        self.response_planner = response_planner or DialogueResponsePlanner()
        self.sessions: dict[str, DialogueSession] = {}
        self.expired_sessions_total = 0
        self.evicted_sessions_total = 0

    def process_turn(
        self,
        text: str,
        *,
        session_id: str | None = None,
        runtime_action_active: bool = False,
    ) -> DialogueTurn:
        clean_text = text.strip()
        if not clean_text:
            raise ValueError("Dialogue input cannot be empty.")

        resolved_session_id = session_id or "default"
        session = self._get_or_create_session(resolved_session_id)
        previous_graph_node = session.graph_node
        normalized = self._normalize(clean_text)
        object_class = self._detect_object_class(normalized)
        action_intent = self._detect_action_intent(normalized)

        def finish(turn: DialogueTurn) -> DialogueTurn:
            if not str(turn.spoken_response or "").strip():
                turn.spoken_response = (
                    self.response_planner.for_blocked_reason(turn.reason)
                    if turn.blocked
                    else self.response_planner.for_unknown_intent()
                )
            turn.semantic_frame = self._semantic_frame_for_turn(
                session=session,
                turn=turn,
                normalized=normalized,
                detected_object_class=object_class,
                detected_action_intent=action_intent,
            )
            result = self._attach_task_memory(session, turn)
            self._touch_session(session)
            return result

        if self._is_new_session_request(normalized):
            session = self._new_session(resolved_session_id)
            self.sessions[resolved_session_id] = session
            return finish(self._build_idle_turn(session, previous_graph_node))

        if self._is_abort_to_safe_zone_request(normalized):
            return finish(
                self._build_existing_command_turn(
                    session,
                    previous_graph_node,
                    "robot, parada segura",
                    spoken_response=(
                        "Detengo la tarea y comienzo el regreso a la zona segura. "
                        "Te avisare cuando llegue."
                    ),
                    graph_node="navigation_confirm",
                )
            )

        if self._is_cancel_request(normalized):
            if runtime_action_active:
                return finish(
                    self._build_runtime_cancel_turn(session, previous_graph_node)
                )
            return finish(self._build_cancel_turn(session, previous_graph_node))

        if session.safety_lock:
            if self._is_status_request(normalized):
                return finish(
                    self._build_existing_command_turn(
                        session,
                        previous_graph_node,
                        "robot, estado",
                        spoken_response=(
                            "La parada de seguridad sigue activa. El robot no reanudara "
                            "ninguna accion fisica hasta que reinicies la tarea."
                        ),
                        graph_node="emergency_stopped",
                    )
                )
            if self._is_stop_request(normalized):
                return finish(
                    self._build_existing_command_turn(
                        session,
                        previous_graph_node,
                        "robot para",
                        spoken_response=(
                            "La parada sigue activa. No reanudo la tarea; puedes "
                            "comprobar el entorno o empezar de nuevo cuando quieras."
                        ),
                        graph_node="emergency_stopped",
                    )
                )
            if self._is_safe_alternative_request(normalized):
                return finish(
                    self._build_safe_alternatives_turn(
                        session,
                        previous_graph_node,
                    )
                )
            return finish(
                self._build_safety_lock_turn(
                    session,
                    previous_graph_node,
                    requested_text=clean_text,
                )
            )

        if self._is_contextual_affordance_request(normalized, session):
            return finish(
                self._build_safe_alternatives_turn(session, previous_graph_node)
            )

        if object_class and self._is_explicit_object_affordance_request(normalized):
            perception_resolution = self._resolve_perceived_object(
                clean_text,
                object_class,
            )
            if perception_resolution.status == "ambiguous":
                return finish(
                    self._build_perception_clarification_turn(
                        session,
                        previous_graph_node,
                        object_class,
                        perception_resolution,
                        action_intent="object_affordance_menu",
                    )
                )
            if perception_resolution.status == "not_found":
                return finish(
                    self._build_object_absent_turn(
                        session,
                        previous_graph_node,
                        object_class,
                        perception_resolution.status,
                        action_intent="object_affordance_menu",
                        normalized=normalized,
                    )
                )
            return finish(
                self._build_object_turn(
                    session,
                    previous_graph_node,
                    clean_text,
                    normalized,
                    object_class,
                    None,
                    perceived_object=perception_resolution.selected,
                )
            )

        if self._is_explicit_scan_request(normalized):
            return finish(
                self._build_existing_command_turn(
                    session,
                    previous_graph_node,
                    "robot, explora el laboratorio",
                    spoken_response=(
                        "Voy a revisar la sala para localizar lo que hay alrededor. "
                        "La parada sigue disponible en todo momento."
                    ),
                    graph_node="navigation_confirm",
                )
            )

        if self._is_inventory_request(normalized):
            return finish(
                self._build_inventory_summary_turn(session, previous_graph_node)
            )

        if self._is_status_request(normalized):
            return finish(self._build_status_summary_turn(session, previous_graph_node))

        if self._is_directionless_turn_request(normalized):
            return finish(
                self._build_direction_clarification_turn(
                    session,
                    previous_graph_node,
                )
            )

        if object_class in {
            "safe_zone",
            "charging_station",
            "inspection_zone",
        } and action_intent in {"approach", "find", "go"}:
            return finish(
                self._build_known_destination_turn(
                    session,
                    previous_graph_node,
                    object_class,
                )
            )

        preparsed = self.parser.parse(clean_text, source="dialogue_route_precheck")
        if preparsed.action == CommandAction.GUIDED_DEMO_ROUTE:
            return finish(
                self._build_general_turn(session, previous_graph_node, clean_text)
            )
        if preparsed.action == CommandAction.CONTINUE_GUIDED_ROUTE:
            if (
                session.guided_route_id
                and session.graph_node == "object_affordance_menu"
            ):
                return finish(
                    self._build_general_turn(
                        session,
                        previous_graph_node,
                        "siguiente objetivo",
                    )
                )
            return finish(
                self._build_contextless_continue_turn(session, previous_graph_node)
            )

        if self._is_demo_start_request(normalized):
            return finish(self._build_demo_start_turn(session, previous_graph_node))

        if self._is_capability_request(normalized):
            return finish(self._build_capability_turn(session, previous_graph_node))

        if self._is_safe_alternative_request(normalized):
            return finish(
                self._build_safe_alternatives_turn(session, previous_graph_node)
            )

        contingency = self._detect_contingency(normalized)
        if contingency == "emergency_or_user_discomfort":
            return finish(
                self._build_contingency_turn(
                    session,
                    previous_graph_node,
                    contingency,
                )
            )

        if self._is_stop_request(normalized):
            return finish(
                self._build_existing_command_turn(
                    session,
                    previous_graph_node,
                    clean_text,
                    spoken_response=(
                        "He pedido la parada. Te confirmare cuando el robot quede detenido."
                    ),
                    graph_node="navigating",
                )
            )

        if self._is_repeat_request(normalized):
            return finish(self._build_repeat_turn(session, previous_graph_node))

        if self._is_confirmation_request(normalized):
            return finish(self._build_confirmation_turn(session, previous_graph_node))

        if self._is_guided_continue_short_request(normalized, session):
            return finish(
                self._build_general_turn(
                    session,
                    previous_graph_node,
                    "siguiente objetivo",
                )
            )

        # A bare continuation is only meaningful inside an active guided route.
        # Do not let the generic action detector turn "sigue" into a follow
        # command without a person/object target or route context.
        if self._is_contextless_continue_request(normalized, session):
            action_intent = None
            return finish(
                self._build_contextless_continue_turn(session, previous_graph_node)
            )

        if self._is_greeting_request(normalized):
            return finish(
                self._build_conversation_turn(
                    session,
                    previous_graph_node,
                    graph_node="free_conversation",
                    spoken_response=(
                        "Hola, soy tu asistente de laboratorio. Puedo mirar y "
                        "describir objetos, acercarme y hacer fotos. En la simulacion "
                        "tambien puedo empujar pelotas, coger botellas y pulsar "
                        "botones. Di 'para' cuando quieras."
                    ),
                    suggestions=[
                        "que puedes hacer",
                        "recomiendame una tarea",
                        "robot para",
                    ],
                )
            )

        if contingency:
            return finish(
                self._build_contingency_turn(
                    session,
                    previous_graph_node,
                    contingency,
                )
            )

        if self._is_permission_grant(normalized) and session.target_object == "person":
            return finish(
                self._build_person_permission_turn(session, previous_graph_node)
            )

        if (
            session.graph_node == "clarifying_object"
            and session.target_object
            and not object_class
        ):
            perception_resolution = self._resolve_perceived_object(
                clean_text,
                session.target_object,
                allowed_object_ids=set(session.pending_ambiguity_object_ids),
            )
            if perception_resolution.status == "ambiguous":
                return finish(
                    self._build_perception_clarification_turn(
                        session,
                        previous_graph_node,
                        session.target_object,
                        perception_resolution,
                        action_intent=action_intent or session.last_candidate_action,
                    )
                )
            if perception_resolution.resolved:
                return finish(
                    self._build_object_turn(
                        session,
                        previous_graph_node,
                        clean_text,
                        normalized,
                        session.target_object,
                        action_intent or session.last_candidate_action,
                        perceived_object=perception_resolution.selected,
                    )
                )

        if self._is_other_reference_request(normalized) and session.target_object:
            return finish(
                self._build_other_reference_turn(
                    session,
                    previous_graph_node,
                    normalized,
                )
            )

        if object_class:
            perception_resolution = self._resolve_perceived_object(
                clean_text,
                object_class,
            )
            if perception_resolution.status == "ambiguous":
                return finish(
                    self._build_perception_clarification_turn(
                        session,
                        previous_graph_node,
                        object_class,
                        perception_resolution,
                        action_intent=action_intent,
                    )
                )
            if perception_resolution.status == "not_found":
                return finish(
                    self._build_object_absent_turn(
                        session,
                        previous_graph_node,
                        object_class,
                        perception_resolution.status,
                        action_intent=action_intent,
                        normalized=normalized,
                    )
                )
            return finish(
                self._build_object_turn(
                    session,
                    previous_graph_node,
                    clean_text,
                    normalized,
                    object_class,
                    action_intent,
                    perceived_object=perception_resolution.selected,
                )
            )

        if self._can_apply_previous_object_context(session, action_intent):
            return finish(
                self._build_object_turn(
                    session,
                    previous_graph_node,
                    clean_text,
                    normalized,
                    str(session.target_object),
                    action_intent,
                    object_descriptor_override=session.target_descriptor,
                    perceived_object=self._session_perceived_object(session),
                )
            )

        if self._is_ambiguous_reference_request(normalized, action_intent):
            return finish(
                self._build_ambiguous_reference_turn(
                    session,
                    previous_graph_node,
                    action_intent,
                    clean_text,
                )
            )

        if self._is_demo_start_request(normalized):
            return finish(self._build_demo_start_turn(session, previous_graph_node))

        if self._is_recommendation_request(normalized):
            return finish(self._build_recommendation_turn(session, previous_graph_node))

        return finish(
            self._build_general_turn(session, previous_graph_node, clean_text)
        )

    def snapshot(self, session_id: str = "default") -> dict[str, Any]:
        self._purge_expired_sessions()
        session = self.sessions.get(session_id)
        if session is None:
            return {
                "session_id": session_id,
                "graph_node": "idle",
                "formal_state": self.formal_state_for("idle"),
                "target_object": None,
                "target_object_id": None,
                "target_descriptor": None,
                "target_perception_confidence": None,
                "pending_parameter_overrides": {},
                "pending_ambiguity_object_ids": [],
                "safety_lock": None,
                "last_outcome": None,
                "last_reason": None,
                "active_task": None,
                "guided_route": None,
                "recent_tasks": [],
                "next_step_options": self._next_step_options(
                    DialogueSession(session_id=session_id), "idle"
                ),
                "turns": 0,
                "lifecycle": self._session_lifecycle_for(None),
            }
        return {
            "session_id": session.session_id,
            "graph_node": session.graph_node,
            "formal_state": self.formal_state_for(session.graph_node),
            "target_object": session.target_object,
            "target_object_id": session.target_object_id,
            "target_descriptor": session.target_descriptor,
            "target_perception_confidence": session.target_perception_confidence,
            "pending_parameter_overrides": dict(session.pending_parameter_overrides),
            "pending_ambiguity_object_ids": list(session.pending_ambiguity_object_ids),
            "last_candidate_action": session.last_candidate_action,
            "last_candidate_command_text": session.last_candidate_command_text,
            "safety_lock": session.safety_lock,
            "last_outcome": session.last_outcome,
            "last_reason": session.last_reason,
            "active_task": session.active_task,
            "guided_route": (
                {
                    "id": session.guided_route_id,
                    "index": session.guided_route_index,
                    "total": session.guided_route_total,
                }
                if session.guided_route_id
                else None
            ),
            "recent_tasks": list(session.task_history[-6:]),
            "next_step_options": self._next_step_options(session, session.graph_node),
            "turns": session.turns,
            "lifecycle": self._session_lifecycle_for(session),
        }

    def reset(self, session_id: str = "default") -> dict[str, Any]:
        self._purge_expired_sessions()
        self._make_room_for_session(session_id)
        session = self._new_session(session_id)
        self.sessions[session_id] = session
        return self.snapshot(session_id)

    def lifecycle_snapshot(self) -> dict[str, Any]:
        self._purge_expired_sessions()
        return {
            "version": "2026.05.dialogue-session-lifecycle-v1",
            "active_sessions": len(self.sessions),
            "locked_sessions": sum(
                1 for session in self.sessions.values() if session.safety_lock
            ),
            "max_sessions": self.max_sessions,
            "idle_timeout_s": self.session_idle_timeout_s,
            "expired_sessions_total": self.expired_sessions_total,
            "evicted_sessions_total": self.evicted_sessions_total,
            "policy": {
                "idle_sessions": "expire_after_timeout",
                "pending_candidates": "expire_with_idle_session",
                "safety_locked_sessions": "never_expire_automatically",
                "capacity": "evict_least_recently_used_unlocked_session_only",
            },
        }

    def preserve_pending_candidate(
        self,
        *,
        session_id: str,
        expected_command_text: str,
    ) -> dict[str, Any]:
        """Keep a candidate available while hardware approval is still pending."""

        self._purge_expired_sessions()
        session = self.sessions.get(session_id)
        if session is None:
            raise ValueError("No existe esa sesion de dialogo.")
        candidate = session.last_candidate_command_text
        if not candidate:
            raise ValueError("No hay una accion candidata pendiente.")
        if candidate.strip() != expected_command_text.strip():
            raise ValueError("La accion candidata ha cambiado; vuelve a previsualizar.")
        if session.safety_lock:
            raise ValueError("La sesion mantiene un bloqueo de seguridad activo.")

        self._touch_session(session)
        return self.snapshot(session_id)

    def record_execution(
        self,
        *,
        session_id: str,
        expected_command_text: str,
        outcome: dict[str, Any],
        command_action: str | None = None,
    ) -> dict[str, Any]:
        """Consume a candidate after authorized dispatch or terminal rejection.

        DialogueManager never publishes ROS. The gateway owns execution and
        calls this method only after the normal parser/safety/runtime path.
        Consuming the candidate prevents accidental replay from the UI.
        """

        self._purge_expired_sessions()
        session = self.sessions.get(session_id)
        if session is None:
            raise ValueError("No existe esa sesion de dialogo.")

        candidate = session.last_candidate_command_text
        if not candidate:
            raise ValueError("No hay una accion candidata pendiente.")
        if candidate.strip() != expected_command_text.strip():
            raise ValueError("La accion candidata ha cambiado; vuelve a previsualizar.")
        if session.safety_lock:
            raise ValueError("La sesion mantiene un bloqueo de seguridad activo.")

        executed = bool(outcome.get("executed"))
        accepted = bool(outcome.get("accepted"))
        safety = outcome.get("safety")
        safety_reason = safety.get("reason") if isinstance(safety, dict) else None
        execution = outcome.get("execution")
        execution_error = (
            execution.get("error") if isinstance(execution, dict) else None
        )
        reason = str(safety_reason or execution_error or "") or None
        session.graph_node = "navigating" if executed else "blocked_or_unknown"
        session.last_outcome = "executing" if executed else "blocked"
        session.last_reason = reason
        session.last_candidate_action = None
        session.last_candidate_command_text = None
        session.pending_parameter_overrides = {}
        session.pending_ambiguity_object_ids = []
        session.turns += 1

        if session.active_task:
            closed_task = dict(session.active_task)
            closed_task.update(
                {
                    "status": "executing" if executed else "blocked",
                    "graph_node": session.graph_node,
                    "formal_state": self.formal_state_for(session.graph_node),
                    "reason": reason,
                    "turn": session.turns,
                    "runtime_accepted": accepted,
                    "runtime_executed": executed,
                }
            )
            session.task_history.append(closed_task)
            session.task_history = session.task_history[-10:]
            session.active_task = closed_task if executed else None

        self._touch_session(session)
        return self.snapshot(session_id)

    def record_runtime_cancel_dispatch(
        self,
        *,
        session_id: str,
        outcome: dict[str, Any],
    ) -> dict[str, Any]:
        """Record a closed-path stop request without claiming runtime completion."""
        session = self.sessions.get(session_id)
        if session is None:
            raise ValueError("No existe esa sesion de dialogo.")
        if session.last_candidate_command_text != "robot para":
            raise ValueError("La solicitud de cancelacion del runtime ha cambiado.")

        dispatched = bool(outcome.get("accepted") and outcome.get("executed"))
        execution = outcome.get("execution")
        failure_reason = execution.get("error") if isinstance(execution, dict) else None
        reason = (
            None
            if dispatched
            else str(
                failure_reason
                or outcome.get("message")
                or "No se pudo solicitar la parada."
            )
        )
        session.last_candidate_action = None
        session.last_candidate_command_text = None
        session.pending_parameter_overrides = {}
        session.pending_ambiguity_object_ids = []
        session.last_outcome = "preempting" if dispatched else "cancel_failed"
        session.last_reason = reason
        if dispatched:
            # The stop command itself is complete. The interrupted task remains
            # marked as preempting until action_state confirms its terminal phase.
            session.graph_node = "task_complete"

        if session.active_task:
            active_task = dict(session.active_task)
            active_task.update(
                {
                    "status": "preempting" if dispatched else "executing",
                    "runtime_cancel_attempted": True,
                    "runtime_cancel_requested": dispatched,
                    "runtime_cancel_dispatched": dispatched,
                    "reason": reason,
                }
            )
            session.active_task = active_task
            session.task_history.append(dict(active_task))
            session.task_history = session.task_history[-10:]

        self._touch_session(session)
        return self.snapshot(session_id)

    def sync_runtime_state(
        self, session_id: str, runtime_state: dict[str, Any] | None
    ) -> dict[str, Any]:
        """Synchronize dialogue context with the authoritative ROS action state."""
        if not runtime_state or not runtime_state.get("available"):
            return self.snapshot(session_id)
        session = self._get_or_create_session(session_id)
        phase = str(runtime_state.get("phase") or "idle")
        action = str(runtime_state.get("action") or "")
        extra = runtime_state.get("extra")
        extra_data = extra if isinstance(extra, dict) else {}

        if phase == "emergency_stopped":
            reason = str(
                runtime_state.get("message") or "Runtime en parada de emergencia."
            )
            if session.active_task:
                closed_task = dict(session.active_task)
                closed_task.update(
                    {
                        "runtime_phase": phase,
                        "runtime_action": action,
                        "runtime_action_id": runtime_state.get("action_id"),
                        "runtime_command_id": runtime_state.get("command_id"),
                        "runtime_message": reason,
                        "status": "emergency_stopped",
                        "graph_node": "emergency_stopped",
                        "formal_state": self.formal_state_for("emergency_stopped"),
                        "reason": reason,
                    }
                )
                session.task_history.append(closed_task)
                session.task_history = session.task_history[-10:]
                session.active_task = None
            session.guided_route_id = None
            session.guided_route_index = -1
            session.guided_route_total = 0
            session.last_candidate_action = None
            session.last_candidate_command_text = None
            session.pending_parameter_overrides = {}
            session.pending_ambiguity_object_ids = []
            session.graph_node = "emergency_stopped"
            session.safety_lock = "runtime_emergency_stopped"
            session.last_outcome = "emergency_stopped"
            session.last_reason = reason
            self._touch_session(session)
            return self.snapshot(session_id)

        if (
            action == "explore_environment"
            and phase in {"completed", "failed", "blocked", "canceled"}
            and session.graph_node == "clarifying_object"
        ):
            # El escaneo 360 puede terminar y sincronizarse mientras el usuario ya
            # esta resolviendo una ambiguedad ("la segunda"). No debe pisar el
            # candidato ni la lista de object_id pendientes.
            self._touch_session(session)
            return self.snapshot(session_id)

        if extra_data.get("guided_route_active"):
            session.guided_route_id = str(extra_data.get("guided_route_id") or "guided")
            session.guided_route_index = int(extra_data.get("guided_route_index", -1))
            session.guided_route_total = int(extra_data.get("guided_route_total", 0))
            object_class = extra_data.get("guided_object_class")
            target_name = extra_data.get("guided_target_label") or extra_data.get(
                "guided_target_name"
            )
            if object_class:
                session.target_object = str(object_class)
            if target_name:
                session.target_descriptor = str(target_name).replace("_", " ")
        elif phase in {"completed", "failed", "blocked", "canceled"}:
            session.guided_route_id = None
            session.guided_route_index = -1
            session.guided_route_total = 0

        if session.active_task and action:
            updated_task = dict(session.active_task)
            cancel_pending = bool(updated_task.get("runtime_cancel_requested"))
            updated_task.update(
                {
                    "runtime_phase": phase,
                    "runtime_action": action,
                    "runtime_action_id": runtime_state.get("action_id"),
                    "runtime_command_id": runtime_state.get("command_id"),
                    "runtime_message": runtime_state.get("message"),
                    "status": (
                        "completed"
                        if phase == "completed"
                        else (
                            "blocked"
                            if phase in {"failed", "blocked", "canceled"}
                            else ("preempting" if cancel_pending else "executing")
                        )
                    ),
                }
            )
            session.active_task = updated_task
            if phase in {"completed", "failed", "blocked", "canceled"}:
                session.task_history.append(dict(updated_task))
                session.task_history = session.task_history[-10:]
                session.active_task = None
                session.last_outcome = phase
                # No pisar una aclaracion de objeto activa: si el usuario esta
                # eligiendo ("la segunda"), la finalizacion tardia de CUALQUIER
                # accion no debe cambiar el nodo y perder la desambiguacion. Antes
                # solo se cubria explore_environment (guard de arriba); aqui se
                # generaliza al resto de acciones para cerrar la carrera del todo.
                if session.graph_node != "clarifying_object":
                    session.graph_node = (
                        "task_complete"
                        if phase == "completed"
                        else "blocked_or_unknown"
                    )
        if phase == "awaiting_choice":
            session.graph_node = "object_affordance_menu"
            session.last_outcome = "awaiting_choice"
        self._touch_session(session)
        return self.snapshot(session_id)

    def _new_session(self, session_id: str) -> DialogueSession:
        return DialogueSession(
            session_id=session_id,
            last_activity_monotonic=float(self._clock()),
        )

    def _touch_session(self, session: DialogueSession) -> None:
        session.last_activity_monotonic = float(self._clock())

    def _get_or_create_session(self, session_id: str) -> DialogueSession:
        self._purge_expired_sessions()
        session = self.sessions.get(session_id)
        if session is not None:
            return session
        self._make_room_for_session(session_id)
        session = self._new_session(session_id)
        self.sessions[session_id] = session
        return session

    def _make_room_for_session(self, session_id: str) -> None:
        if session_id in self.sessions or len(self.sessions) < self.max_sessions:
            return
        candidates = [
            session for session in self.sessions.values() if not session.safety_lock
        ]
        if not candidates:
            raise RuntimeError(
                "No hay capacidad para otra sesion: todas conservan un lock de seguridad."
            )
        oldest = min(candidates, key=lambda session: session.last_activity_monotonic)
        del self.sessions[oldest.session_id]
        self.evicted_sessions_total += 1

    def _purge_expired_sessions(self) -> None:
        now = float(self._clock())
        expired = [
            session_id
            for session_id, session in self.sessions.items()
            if not session.safety_lock
            and now - session.last_activity_monotonic >= self.session_idle_timeout_s
        ]
        for session_id in expired:
            del self.sessions[session_id]
        self.expired_sessions_total += len(expired)

    def _session_lifecycle_for(self, session: DialogueSession | None) -> dict[str, Any]:
        return {
            "active_sessions": len(self.sessions),
            "max_sessions": self.max_sessions,
            "idle_timeout_s": self.session_idle_timeout_s,
            "last_activity_age_s": (
                None
                if session is None
                else max(
                    0.0,
                    round(float(self._clock()) - session.last_activity_monotonic, 3),
                )
            ),
            "safety_lock_prevents_expiry": bool(session and session.safety_lock),
        }

    def formal_state_for(self, graph_node: str) -> str:
        model = self.graph.get("formal_state_model")
        formal_states = (
            set(model.get("states", [])) if isinstance(model, dict) else set()
        )
        if graph_node in formal_states:
            return graph_node

        aliases = self.graph.get("state_aliases")
        if isinstance(aliases, dict):
            for formal_state, alias_value in aliases.items():
                if graph_node in str(alias_value).split("|"):
                    return str(formal_state)

        fallback = {
            "free_conversation": "asking_goal",
            "object_not_found": "clarifying_object",
            "manipulating": "manipulating_mock",
        }
        return fallback.get(graph_node, graph_node)

    def _attach_task_memory(
        self, session: DialogueSession, turn: DialogueTurn
    ) -> DialogueTurn:
        self._remember_task_from_turn(session, turn)
        turn.active_task = session.active_task
        turn.recent_tasks = list(session.task_history[-6:])
        return turn

    def _remember_task_from_turn(
        self, session: DialogueSession, turn: DialogueTurn
    ) -> None:
        status = self._task_status_for_turn(turn)
        if status is None:
            return

        object_class = turn.object_class or session.target_object
        object_descriptor = turn.object_descriptor or session.target_descriptor
        same_context = bool(
            session.active_task
            and object_class
            and session.active_task.get("object_class") == object_class
        )
        reusable_status = status in {
            "context",
            "candidate",
            "awaiting_confirmation",
            "ready",
            "blocked",
            "confirmed",
            "emergency_locked",
            "emergency_review",
        }
        if session.active_task and (same_context or reusable_status):
            task_id = str(session.active_task["id"])
            created_turn = int(session.active_task.get("created_turn", session.turns))
        else:
            session.task_sequence += 1
            task_id = f"{session.session_id}-task-{session.task_sequence}"
            created_turn = session.turns

        record = {
            "id": task_id,
            "status": status,
            "graph_node": turn.graph_node,
            "formal_state": self.formal_state_for(turn.graph_node),
            "object_class": object_class,
            "object_descriptor": object_descriptor,
            "candidate_action": turn.candidate_action or session.last_candidate_action,
            "command_text": (
                turn.candidate_command_text or session.last_candidate_command_text
            ),
            "reason": turn.reason or session.last_reason,
            "safety_lock": turn.safety_lock or session.safety_lock,
            "turn": session.turns,
            "created_turn": created_turn,
            "next_step_ids": [
                str(item.get("id"))
                for item in turn.next_step_options
                if item.get("id") is not None
            ],
        }
        session.active_task = record
        session.task_history.append(dict(record))
        session.task_history = session.task_history[-10:]

    def _task_status_for_turn(self, turn: DialogueTurn) -> str | None:
        if turn.runtime_cancel_requested:
            return None
        if turn.safety_lock and turn.blocked:
            return "emergency_locked"
        if turn.safety_lock:
            return "emergency_review"
        if turn.contingency:
            return "blocked"
        if turn.blocked:
            return "blocked"
        if turn.graph_node == "unknown_intent":
            return "unknown_intent"
        if turn.requires_confirmation and turn.execution_ready:
            return "awaiting_confirmation"
        if turn.execution_ready:
            return "ready"
        if turn.candidate_action:
            return "candidate"
        if turn.object_class:
            return "context"
        if turn.graph_node == "task_complete":
            return "completed"
        return None

    def _semantic_frame_for_turn(
        self,
        *,
        session: DialogueSession,
        turn: DialogueTurn,
        normalized: str,
        detected_object_class: str | None,
        detected_action_intent: str | None,
    ) -> dict[str, Any]:
        command = turn.command or {}
        command_action = self._value(command.get("action"))
        command_target = self._value(command.get("target"))
        inherit_session_object = bool(
            session.target_object
            and not turn.object_class
            and not detected_object_class
            and (turn.candidate_action or detected_action_intent or command_action)
            and turn.graph_node
            not in {"free_conversation", "goal_selection", "blocked_or_unknown"}
        )
        object_class = (
            turn.object_class
            or detected_object_class
            or (session.target_object if inherit_session_object else None)
        )
        object_profile = self._object_profile(object_class) if object_class else {}
        requested_action = (
            turn.candidate_action or detected_action_intent or command_action
        )
        color = self._extract_color(normalized)
        marker_id = self._extract_marker_id(normalized)
        target_kind = self._target_kind(object_class, command_target)
        contact_required = self._action_requires_contact(
            requested_action, command_target
        )
        motion_required = self._action_requires_motion(
            requested_action, command_action, command_target
        )
        perception_required = self._action_uses_perception(
            requested_action, command_action, object_class, command_target
        )

        return {
            "version": "2026.05.semantic-frame-v1",
            "router": "closed_graph_orchestrator",
            "external_model": "disabled",
            "intent_type": self._semantic_intent_type(
                turn, command_action, command_target, object_class
            ),
            "target_kind": target_kind,
            "object_class": object_class,
            "object_id": (
                (turn.object_id or session.target_object_id) if object_class else None
            ),
            "object_label": (
                (turn.object_label or object_profile.get("label"))
                if object_class
                else None
            ),
            "object_descriptor": (
                (turn.object_descriptor or session.target_descriptor)
                if object_class
                else None
            ),
            "object_color": color,
            "perception_confidence": (
                (turn.perception_confidence or session.target_perception_confidence)
                if object_class
                else None
            ),
            "perception_source": turn.perception_source,
            "perception_validated": bool(
                (turn.command or {})
                .get("parameters", {})
                .get("perception_validated", False)
                if isinstance((turn.command or {}).get("parameters"), dict)
                else False
            ),
            "marker_id": marker_id,
            "requested_action": requested_action,
            "command_action": command_action,
            "command_target": command_target,
            "matched_rule": command.get("matched_rule"),
            "confidence": self._semantic_confidence(turn, command, object_class),
            "contact_required": contact_required,
            "motion_required": motion_required,
            "perception_required": perception_required,
            "risk": object_profile.get("risk"),
            "execution_contract": self._semantic_execution_contract(
                turn,
                motion_required=motion_required,
                contact_required=contact_required,
            ),
            "safety_reason": turn.reason,
            "profile": self._deployment_profile(),
            "graph_node": turn.graph_node,
            "formal_state": self.formal_state_for(turn.graph_node),
        }

    def _semantic_intent_type(
        self,
        turn: DialogueTurn,
        command_action: str | None,
        command_target: str | None,
        object_class: str | None,
    ) -> str:
        if turn.contingency:
            return "contingency"
        if turn.safety_lock:
            return "safety_lock"
        if turn.graph_node == "unknown_intent":
            return "unknown_intent"
        if turn.candidate_action == "perception_inventory_report":
            return "vision_read_only"
        if object_class:
            return "object_interaction"
        if command_target == "base":
            return "base_motion"
        if command_target == "vision":
            return "vision_read_only"
        if command_target == "arm":
            return "arm_or_manipulation"
        if command_target == "system":
            return "system_control"
        if command_action:
            return "closed_action"
        if turn.graph_node in {"idle", "free_conversation", "goal_selection"}:
            return "conversation"
        if turn.blocked:
            return "blocked_unknown"
        return "dialogue"

    def _target_kind(self, object_class: str | None, command_target: str | None) -> str:
        if object_class in {"charging_station", "safe_zone", "inspection_zone"}:
            return "semantic_zone"
        if object_class == "marker":
            return "marker"
        if object_class == "person":
            return "person"
        if object_class:
            return "object"
        if command_target in {"base", "task"}:
            return "map_or_task"
        if command_target == "vision":
            return "camera"
        if command_target == "system":
            return "system"
        return "none"

    def _action_requires_contact(
        self, requested_action: str | None, command_target: str | None
    ) -> bool:
        if command_target == "arm":
            return True
        contact_actions = {
            "push",
            "kick",
            "hold",
            "carry",
            "press",
            "grasp",
            "pick_marker_object",
            "gripper_open",
            "gripper_close",
            "arm_ready",
        }
        return bool(requested_action in contact_actions)

    def _action_requires_motion(
        self,
        requested_action: str | None,
        command_action: str | None,
        command_target: str | None,
    ) -> bool:
        if command_target == "base":
            return True
        motion_actions = {
            "move_forward",
            "move_backward",
            "turn_left",
            "turn_right",
            "go_to_pose",
            "return_home",
            "patrol_route",
            "approach_marker",
            "find",
            "go",
            "approach",
            "push",
            "kick",
        }
        return bool(
            requested_action in motion_actions or command_action in motion_actions
        )

    def _action_uses_perception(
        self,
        requested_action: str | None,
        command_action: str | None,
        object_class: str | None,
        command_target: str | None,
    ) -> bool:
        if command_target == "vision" or object_class in {"marker", "unknown"}:
            return True
        perception_actions = {
            "take_snapshot",
            "photo",
            "inspect",
            "inspect_object",
            "inspect_marker",
            "find_visual_target",
            "find",
            "approach_marker",
            "ask_for_marker",
            "perception_inventory_report",
        }
        return bool(
            requested_action in perception_actions
            or command_action in perception_actions
        )

    def _semantic_confidence(
        self,
        turn: DialogueTurn,
        command: dict[str, Any],
        object_class: str | None,
    ) -> float:
        raw_confidence = command.get("confidence")
        if isinstance(raw_confidence, (float, int)):
            return round(float(raw_confidence), 3)
        if turn.contingency:
            return 0.93
        if object_class and turn.candidate_action:
            return 0.86
        if object_class:
            return 0.78
        if turn.graph_node == "unknown_intent":
            return 0.0
        if turn.graph_node in {"free_conversation", "idle", "goal_selection"}:
            return 0.72
        return 0.0 if turn.blocked else 0.5

    def _semantic_execution_contract(
        self,
        turn: DialogueTurn,
        *,
        motion_required: bool,
        contact_required: bool,
    ) -> str:
        if turn.safety_lock and turn.blocked:
            return "blocked_by_session_safety_lock"
        if turn.safety_lock:
            return "safety_lock_review_only"
        if turn.blocked:
            return "blocked_by_graph_or_safety"
        if turn.execution_ready and (
            turn.requires_confirmation or motion_required or contact_required
        ):
            return "confirmation_required_before_execution"
        if turn.execution_ready:
            return "ready_for_execute_button"
        if turn.candidate_action:
            return "dialogue_candidate_without_runtime_command"
        return "dialogue_only"

    def _build_idle_turn(
        self, session: DialogueSession, previous_graph_node: str
    ) -> DialogueTurn:
        context = self._context("idle")
        session.graph_node = "idle"
        session.target_object = None
        session.target_object_id = None
        session.target_descriptor = None
        session.target_perception_confidence = None
        session.pending_parameter_overrides = {}
        session.pending_ambiguity_object_ids = []
        session.last_candidate_action = None
        session.last_candidate_command_text = None
        session.safety_lock = None
        session.last_outcome = "idle"
        session.last_reason = None
        session.turns += 1
        suggestions = list(context.get("suggestions", []))
        return DialogueTurn(
            session_id=session.session_id,
            graph_node="idle",
            previous_graph_node=previous_graph_node,
            spoken_response=str(context.get("prompt", "")),
            suggested_replies=suggestions,
            next_step_options=self._next_step_options(
                session, "idle", suggested_replies=suggestions
            ),
        )

    def _build_object_turn(
        self,
        session: DialogueSession,
        previous_graph_node: str,
        raw_text: str,
        normalized: str,
        object_class: str,
        action_intent: str | None,
        *,
        object_descriptor_override: str | None = None,
        perceived_object: dict[str, Any] | None = None,
    ) -> DialogueTurn:
        object_profile = self._object_profile(object_class)
        allowed_actions = list(object_profile.get("allowed_actions", []))
        blocked_actions = list(object_profile.get("blocked_actions", []))
        object_label = str(object_profile.get("label", object_class))
        object_descriptor = (
            describe_detection(perceived_object)
            if perceived_object
            else (
                object_descriptor_override
                or self._describe_object(object_label, normalized)
            )
        )
        object_article = GUIDE_OBJECT_LABELS_ES.get(object_class, ("el", "objeto"))[0]
        object_reference = (
            object_descriptor
            if re.match(r"^(?:el|la|los|las|un|una)\b", object_descriptor)
            else f"{object_article} {object_descriptor}"
        )
        parameter_overrides = (
            perception_parameters(perceived_object) if perceived_object else {}
        )
        session.target_object = object_class
        session.target_descriptor = object_descriptor
        session.target_object_id = (
            str(perceived_object.get("object_id")) if perceived_object else None
        )
        session.target_perception_confidence = (
            float(perceived_object.get("confidence", 0.0)) if perceived_object else None
        )
        session.pending_parameter_overrides = dict(parameter_overrides)
        session.pending_ambiguity_object_ids = []

        if action_intent and self._is_action_blocked_for_object(
            object_class, action_intent, allowed_actions, blocked_actions
        ):
            session.graph_node = "blocked_or_unknown"
            session.last_candidate_action = action_intent
            session.last_candidate_command_text = None
            session.pending_parameter_overrides = {}
            session.pending_ambiguity_object_ids = []
            session.last_outcome = "blocked"
            session.last_reason = str(
                object_profile.get("reason", "accion bloqueada por affordance")
            )
            session.turns += 1
            suggestions = self._safe_object_suggestions(object_class)
            return DialogueTurn(
                session_id=session.session_id,
                graph_node=session.graph_node,
                previous_graph_node=previous_graph_node,
                spoken_response=(
                    f"No puedo hacer eso con {object_reference} ahora. "
                    "Podemos sacar una foto, mirarlo sin tocarlo o elegir otra opcion."
                ),
                candidate_action=action_intent,
                blocked=True,
                reason=session.last_reason,
                object_class=object_class,
                object_id=session.target_object_id,
                object_label=object_label,
                object_descriptor=object_descriptor,
                perception_confidence=session.target_perception_confidence,
                perception_source=(
                    str(perceived_object.get("source")) if perceived_object else None
                ),
                object_allowed_actions=allowed_actions,
                object_blocked_actions=blocked_actions,
                suggested_replies=suggestions,
                next_step_options=self._next_step_options(
                    session, session.graph_node, suggested_replies=suggestions
                ),
            )

        if (
            perceived_object
            and action_intent in MOTION_REQUIRING_OBJECT_ACTIONS
            and not motion_target_ready(perceived_object)
        ):
            session.graph_node = "blocked_or_unknown"
            session.last_candidate_action = action_intent
            session.last_candidate_command_text = None
            session.last_outcome = "blocked"
            session.last_reason = motion_block_reason(perceived_object)
            session.turns += 1
            suggestions = [
                "take_snapshot",
                "inspect",
                "explore_environment",
                "report_status",
            ]
            return DialogueTurn(
                session_id=session.session_id,
                graph_node=session.graph_node,
                previous_graph_node=previous_graph_node,
                spoken_response=(
                    f"Veo {object_reference}, pero aun no puedo acercarme con seguridad. "
                    "Podemos sacar una foto, mirarlo sin tocarlo o revisar la sala de nuevo."
                ),
                candidate_action=action_intent,
                blocked=True,
                reason=session.last_reason,
                object_class=object_class,
                object_id=session.target_object_id,
                object_label=object_label,
                object_descriptor=object_descriptor,
                perception_confidence=session.target_perception_confidence,
                perception_source=str(perceived_object.get("source") or ""),
                object_allowed_actions=allowed_actions,
                object_blocked_actions=blocked_actions,
                suggested_replies=suggestions,
                next_step_options=[
                    self._next_step_option(session, action) for action in suggestions
                ],
            )

        candidate_command_text = self._candidate_command_for_object(
            object_class,
            action_intent,
            normalized,
            perceived_object=perceived_object,
        )
        candidate_action = action_intent or "object_affordance_menu"
        graph_node = "object_affordance_menu"
        spoken_response = str(
            object_profile.get("default_question", "Que quieres que haga?")
        )

        if action_intent in {"photo", "inspect"}:
            graph_node = "manipulation_confirm"
            spoken_response = (
                (
                    f"Me acercare a {object_reference}, orientare la camara "
                    "y guardare la foto cuando quede bien encuadrado."
                )
                if action_intent == "photo"
                else (
                    f"Me acercare a {object_reference}, lo observare de frente "
                    "y te contare lo que encuentre."
                )
            )
        elif action_intent in {"find", "approach", "go"}:
            graph_node = "object_detected"
            spoken_response = f"Puedo acercarme a {object_reference}."
        elif action_intent in {"push", "kick"} and object_class in {
            "ball",
            "soft_object",
        }:
            graph_node = "manipulation_confirm"
            spoken_response = f"Puedo empujar suavemente {object_reference}."
        elif action_intent == "hold" and object_class in {"bottle", "soft_object"}:
            graph_node = "manipulation_confirm"
            spoken_response = (
                f"Puedo simular un agarre de {object_reference}."
                if self._deployment_profile() == "SIMULATION"
                else f"Puedo preparar el agarre de {object_reference}."
            )
        elif action_intent == "press" and object_class == "button":
            graph_node = "manipulation_confirm"
            spoken_response = f"Puedo pulsar {object_reference} una vez."

        command_payload, safety_payload, execution_ready, requires_confirmation = (
            self._evaluate_candidate_command(
                candidate_command_text,
                parameter_overrides=parameter_overrides,
            )
        )

        session.graph_node = graph_node
        session.last_candidate_action = candidate_action
        session.last_candidate_command_text = candidate_command_text
        session.last_outcome = (
            "candidate_ready" if candidate_command_text else "informative"
        )
        session.last_reason = None
        session.turns += 1
        suggestions = self._safe_object_suggestions(object_class)
        return DialogueTurn(
            session_id=session.session_id,
            graph_node=graph_node,
            previous_graph_node=previous_graph_node,
            spoken_response=spoken_response,
            candidate_action=candidate_action,
            candidate_command_text=candidate_command_text,
            execution_ready=execution_ready,
            requires_confirmation=requires_confirmation,
            blocked=False,
            reason=(
                None
                if execution_ready or not candidate_command_text
                else "No hay primitiva ejecutable validada para esta opcion."
            ),
            object_class=object_class,
            object_id=session.target_object_id,
            object_label=object_label,
            object_descriptor=object_descriptor,
            perception_confidence=session.target_perception_confidence,
            perception_source=(
                str(perceived_object.get("source")) if perceived_object else None
            ),
            object_allowed_actions=allowed_actions,
            object_blocked_actions=blocked_actions,
            suggested_replies=suggestions,
            next_step_options=self._next_step_options(
                session, graph_node, suggested_replies=suggestions
            ),
            safety=safety_payload,
            command=command_payload,
        )

    def _build_object_absent_turn(
        self,
        session: DialogueSession,
        previous_graph_node: str,
        object_class: str,
        resolution_status: str,
        *,
        action_intent: str | None,
        normalized: str,
    ) -> DialogueTurn:
        object_profile = self._object_profile(object_class)
        object_label = str(object_profile.get("label", object_class))
        article = GUIDE_OBJECT_LABELS_ES.get(object_class, ("el", "objeto"))[0]
        object_name = self._describe_object(object_label, normalized)
        public_name = f"{article} {object_name}"
        session.graph_node = "object_not_found"
        session.target_object = object_class
        session.target_object_id = None
        session.target_descriptor = public_name
        session.target_perception_confidence = None
        session.pending_parameter_overrides = {}
        session.pending_ambiguity_object_ids = []
        session.last_candidate_action = action_intent
        session.last_candidate_command_text = None
        session.last_outcome = "needs_clarification"
        session.last_reason = resolution_status
        session.turns += 1
        suggestions = ["mira alrededor", "robot, saca una foto"]
        opening = (
            f"Ahora no puedo ver {public_name} con claridad."
            if resolution_status == "unavailable"
            else f"Ahora no veo {public_name}."
        )
        return DialogueTurn(
            session_id=session.session_id,
            graph_node=session.graph_node,
            previous_graph_node=previous_graph_node,
            spoken_response=f"{opening} Podemos mirar alrededor o hacer una foto.",
            candidate_action=action_intent,
            blocked=True,
            reason=session.last_reason,
            object_class=object_class,
            object_label=object_label,
            object_descriptor=public_name,
            suggested_replies=suggestions,
            next_step_options=self._next_step_options(
                session, session.graph_node, suggested_replies=suggestions
            ),
        )

    def _build_perception_clarification_turn(
        self,
        session: DialogueSession,
        previous_graph_node: str,
        object_class: str,
        resolution: PerceivedObjectResolution,
        *,
        action_intent: str | None = None,
    ) -> DialogueTurn:
        candidates = [
            {
                "object_id": str(item.get("object_id") or ""),
                "label": str(item.get("label") or item.get("object_id") or "objeto"),
                "description": describe_detection(item),
                "color": item.get("color"),
                "distance_m": item.get("distance_m"),
                "bearing_deg": item.get("bearing_deg"),
            }
            for item in resolution.candidates
        ]
        descriptions = "; ".join(
            f"{index + 1}: {item['description']}"
            for index, item in enumerate(candidates[:4])
        )
        ordinal_replies = ("la primera", "la segunda", "la tercera")
        suggestions = list(ordinal_replies[: len(candidates[:3])])
        session.graph_node = "clarifying_object"
        session.target_object = object_class
        session.target_object_id = None
        session.target_descriptor = None
        session.target_perception_confidence = None
        session.pending_parameter_overrides = {}
        session.pending_ambiguity_object_ids = [
            str(item.get("object_id") or "")
            for item in resolution.candidates
            if str(item.get("object_id") or "")
        ]
        session.last_candidate_action = action_intent
        session.last_candidate_command_text = None
        session.last_outcome = "needs_clarification"
        session.last_reason = resolution.reason
        session.turns += 1
        return DialogueTurn(
            session_id=session.session_id,
            graph_node=session.graph_node,
            previous_graph_node=previous_graph_node,
            spoken_response=(
                f"Veo varias opciones: {descriptions}. "
                "Dime el color, el lado o el numero."
            ),
            blocked=False,
            reason=resolution.reason,
            object_class=object_class,
            ambiguity_candidates=candidates,
            suggested_replies=suggestions,
            next_step_options=[],
        )

    def _build_cancel_turn(
        self, session: DialogueSession, previous_graph_node: str
    ) -> DialogueTurn:
        if session.active_task:
            closed_task = dict(session.active_task)
            closed_task.update(
                {
                    "status": "cancelled",
                    "graph_node": "idle",
                    "formal_state": self.formal_state_for("idle"),
                    "reason": "cancelled_by_user",
                    "turn": session.turns + 1,
                }
            )
            session.task_history.append(closed_task)
            session.task_history = session.task_history[-10:]
            session.active_task = None
        session.graph_node = "idle"
        session.target_object = None
        session.target_descriptor = None
        session.last_candidate_action = None
        session.last_candidate_command_text = None
        session.safety_lock = None
        session.last_outcome = "cancelled"
        session.last_reason = None
        session.turns += 1
        context = self._context("idle")
        suggestions = list(context.get("suggestions", []))
        return DialogueTurn(
            session_id=session.session_id,
            graph_node=session.graph_node,
            previous_graph_node=previous_graph_node,
            spoken_response="Cancelo la tarea candidata. Vuelvo al modo seguro de espera.",
            suggested_replies=suggestions,
            next_step_options=self._next_step_options(
                session, session.graph_node, suggested_replies=suggestions
            ),
        )

    def _build_runtime_cancel_turn(
        self, session: DialogueSession, previous_graph_node: str
    ) -> DialogueTurn:
        turn = self._build_existing_command_turn(
            session,
            previous_graph_node,
            "robot para",
            spoken_response=(
                "He pedido detener la tarea actual. Te avisare cuando haya terminado de parar."
            ),
            graph_node="navigating",
        )
        turn.runtime_cancel_requested = True
        session.last_outcome = "cancel_requested"
        return turn

    def _build_conversation_turn(
        self,
        session: DialogueSession,
        previous_graph_node: str,
        *,
        graph_node: str,
        spoken_response: str,
        suggestions: list[str],
    ) -> DialogueTurn:
        session.graph_node = graph_node
        session.last_candidate_action = None
        session.last_candidate_command_text = None
        session.pending_parameter_overrides = {}
        session.pending_ambiguity_object_ids = []
        session.last_outcome = "informative"
        session.last_reason = None
        session.turns += 1
        return DialogueTurn(
            session_id=session.session_id,
            graph_node=graph_node,
            previous_graph_node=previous_graph_node,
            spoken_response=spoken_response,
            execution_ready=False,
            requires_confirmation=False,
            blocked=False,
            suggested_replies=suggestions,
            next_step_options=self._next_step_options(
                session, graph_node, suggested_replies=suggestions
            ),
        )

    def _build_contextless_continue_turn(
        self, session: DialogueSession, previous_graph_node: str
    ) -> DialogueTurn:
        session.graph_node = "unknown_intent"
        session.last_candidate_action = None
        session.last_candidate_command_text = None
        session.pending_parameter_overrides = {}
        session.pending_ambiguity_object_ids = []
        session.last_outcome = "unknown_intent"
        session.last_reason = "no_guided_route_to_continue"
        session.turns += 1
        suggestions = ["mira que hay", "que puedes hacer", "acercate a la pelota"]
        return DialogueTurn(
            session_id=session.session_id,
            graph_node=session.graph_node,
            previous_graph_node=previous_graph_node,
            spoken_response=(
                "No hay una tarea en pausa para continuar. "
                "Dime que quieres hacer y te acompano."
            ),
            reason=session.last_reason,
            blocked=False,
            suggested_replies=suggestions,
            next_step_options=self._next_step_options(
                session, session.graph_node, suggested_replies=suggestions
            ),
        )

    def _build_direction_clarification_turn(
        self, session: DialogueSession, previous_graph_node: str
    ) -> DialogueTurn:
        session.graph_node = "clarifying_task"
        session.last_candidate_action = None
        session.last_candidate_command_text = None
        session.pending_parameter_overrides = {}
        session.pending_ambiguity_object_ids = []
        session.last_outcome = "needs_clarification"
        session.last_reason = "missing_turn_direction"
        session.turns += 1
        suggestions = [
            "gira 90 grados a la izquierda",
            "gira 90 grados a la derecha",
        ]
        return DialogueTurn(
            session_id=session.session_id,
            graph_node=session.graph_node,
            previous_graph_node=previous_graph_node,
            spoken_response=(
                "Necesito saber hacia que lado quieres que gire. "
                "Dime izquierda o derecha."
            ),
            reason=session.last_reason,
            blocked=False,
            suggested_replies=suggestions,
            next_step_options=self._next_step_options(
                session, session.graph_node, suggested_replies=suggestions
            ),
        )

    def _build_known_destination_turn(
        self,
        session: DialogueSession,
        previous_graph_node: str,
        object_class: str,
    ) -> DialogueTurn:
        profile = self._object_profile(object_class)
        object_label = str(profile.get("label") or object_class).replace("_", " ")
        command_text, spoken_response = {
            "safe_zone": (
                "robot, ve a la zona segura",
                "Voy hacia la zona segura. Te avisare cuando llegue.",
            ),
            "charging_station": (
                "robot, ve a la estacion de carga",
                "Voy hacia la estacion de carga. Te avisare cuando llegue.",
            ),
            "inspection_zone": (
                "robot, ve a la zona de inspeccion",
                "Voy hacia la zona de inspeccion. Te avisare cuando llegue.",
            ),
        }[object_class]
        session.target_object = object_class
        session.target_object_id = None
        session.target_descriptor = object_label
        session.target_perception_confidence = None
        turn = self._build_existing_command_turn(
            session,
            previous_graph_node,
            command_text,
            spoken_response=spoken_response,
            graph_node="navigation_confirm",
        )
        session.last_candidate_action = "go"
        turn.candidate_action = "go"
        turn.object_class = object_class
        turn.object_label = object_label
        turn.object_descriptor = object_label
        turn.object_allowed_actions = list(profile.get("allowed_actions") or [])
        turn.object_blocked_actions = list(profile.get("blocked_actions") or [])
        return turn

    def _build_capability_turn(
        self, session: DialogueSession, previous_graph_node: str
    ) -> DialogueTurn:
        profile = self._deployment_profile()
        if profile == "SIMULATION":
            inventory_response, inventory_suggestions = (
                self._contextual_inventory_help()
            )
            response = (
                "Puedo mirar y describir objetos, acercarme y hacer fotos. "
                "Tambien puedo empujar una pelota, coger una botella y pulsar un "
                "boton en la simulacion. Di 'para' cuando quieras."
            )
            if inventory_response:
                response = f"{response} {inventory_response}"
                suggestions = (
                    inventory_suggestions
                    + [
                        "robot, explora el laboratorio",
                        "inicia la ruta guiada de objetos",
                    ]
                )[:3]
            else:
                suggestions = [
                    "mira alrededor",
                    "robot, explora el laboratorio",
                    "inicia la ruta guiada de objetos",
                ]
        else:
            real_motion_enabled = self.safety_supervisor.real_motion_enabled
            inventory_response, inventory_suggestions = (
                self._contextual_inventory_help()
            )
            response = (
                "Puedo decirte si hay una tarea en marcha, hacer una foto o revisar la zona. "
                "El movimiento solo se ofrece cuando las condiciones son adecuadas; "
                "puedes decir 'para' en cualquier momento."
            )
            if inventory_response:
                response = f"{response} {inventory_response}"
                suggestions = inventory_suggestions + [
                    "robot, estado",
                    "robot para",
                    "recomiendame una tarea",
                ]
            else:
                suggestions = [
                    "robot, estado",
                    "mira alrededor",
                    "robot, captura camara externa",
                    "robot para",
                    "recomiendame una tarea",
                ]
            if real_motion_enabled:
                suggestions.insert(3, "robot, avanza 20 centimetros")
        return self._build_conversation_turn(
            session,
            previous_graph_node,
            graph_node="free_conversation",
            spoken_response=response,
            suggestions=suggestions,
        )

    def _build_recommendation_turn(
        self, session: DialogueSession, previous_graph_node: str
    ) -> DialogueTurn:
        profile = self._deployment_profile()
        if profile == "SIMULATION":
            return self._build_conversation_turn(
                session,
                previous_graph_node,
                graph_node="goal_selection",
                spoken_response=(
                    "Podemos empezar de tres formas: sacar una foto, mirar un objeto "
                    "o recorrer la sala. La parada sigue disponible en todo momento."
                ),
                suggestions=[
                    "robot, estado",
                    "robot, saca una foto",
                    "robot, inspecciona el cono naranja",
                    "robot, busca el cubo blando",
                    "robot, empuja la pelota naranja",
                    "robot, ve a la zona de inspeccion",
                    "inicia la ruta guiada de objetos",
                    "haz la demo guiada de capacidades",
                ],
            )

        return self._build_conversation_turn(
            session,
            previous_graph_node,
            graph_node="goal_selection",
            spoken_response=(
                "En el laboratorio real seguro, podemos empezar consultando el estado, "
                "haciendo una foto o mirando un objeto. "
                "Para moverme, primero necesito que el entorno este preparado. "
                "La parada sigue disponible en todo momento."
            ),
            suggestions=[
                "robot, estado",
                "robot, saca una foto",
                "robot, captura camara externa",
                "robot, inspecciona el cono naranja",
                "robot, inspecciona el marcador 23",
                "robot para",
            ],
        )

    def _build_demo_start_turn(
        self, session: DialogueSession, previous_graph_node: str
    ) -> DialogueTurn:
        profile = self._deployment_profile()
        if profile == "SIMULATION":
            return self._build_conversation_turn(
                session,
                previous_graph_node,
                graph_node="goal_selection",
                spoken_response=(
                    "Para probar la demo podemos mirar los objetos, acercarnos a "
                    "uno, hacer una foto o ver una interaccion como empujar una "
                    "pelota. La parada sigue disponible."
                ),
                suggestions=[
                    "mira alrededor",
                    "robot, explora el laboratorio",
                    "inicia la ruta guiada de objetos",
                    "haz la demo guiada de capacidades",
                    "robot, estado",
                    "robot para",
                ],
            )

        return self._build_conversation_turn(
            session,
            previous_graph_node,
            graph_node="goal_selection",
            spoken_response=(
                "Podemos empezar consultando el estado, haciendo una foto o mirando alrededor. "
                "El movimiento se ofrecera solo cuando sea adecuado. La parada sigue disponible."
            ),
            suggestions=[
                "robot, estado",
                "robot, saca una foto",
                "robot, captura camara externa",
                "robot, inspecciona el cono naranja",
                "robot para",
            ],
        )

    def _build_confirmation_turn(
        self, session: DialogueSession, previous_graph_node: str
    ) -> DialogueTurn:
        if not session.last_candidate_command_text:
            session.graph_node = "goal_selection"
            session.last_outcome = "needs_task"
            session.last_reason = "no pending candidate"
            session.turns += 1
            context = self._context("goal_selection")
            suggestions = list(context.get("suggestions", []))
            return DialogueTurn(
                session_id=session.session_id,
                graph_node=session.graph_node,
                previous_graph_node=previous_graph_node,
                spoken_response=(
                    "No tengo una accion pendiente que confirmar. "
                    "Dime primero que tarea quieres realizar."
                ),
                suggested_replies=suggestions,
                next_step_options=self._next_step_options(
                    session, session.graph_node, suggested_replies=suggestions
                ),
            )

        command_payload, safety_payload, execution_ready, requires_confirmation = (
            self._evaluate_candidate_command(
                session.last_candidate_command_text,
                parameter_overrides=session.pending_parameter_overrides,
            )
        )
        blocked = bool(safety_payload and safety_payload.get("allowed") is False)
        session.graph_node = (
            "blocked_or_unknown"
            if blocked
            else self._graph_node_for_command_payload(command_payload)
        )
        session.last_outcome = "blocked" if blocked else "candidate_confirmed"
        session.last_reason = (
            str(safety_payload.get("reason"))
            if safety_payload and safety_payload.get("reason")
            else None
        )
        session.turns += 1
        suggestions = list(self._context(session.graph_node).get("suggestions", []))
        return DialogueTurn(
            session_id=session.session_id,
            graph_node=session.graph_node,
            previous_graph_node=previous_graph_node,
            spoken_response=(
                self._confirmation_response(
                    session.last_candidate_action,
                    session.target_descriptor,
                )
                if not blocked
                else self._blocked_response(safety_payload)
            ),
            candidate_action=session.last_candidate_action,
            candidate_command_text=session.last_candidate_command_text,
            execution_ready=execution_ready,
            requires_confirmation=requires_confirmation,
            blocked=blocked,
            reason=session.last_reason,
            object_class=session.target_object,
            object_id=session.target_object_id,
            object_descriptor=session.target_descriptor,
            perception_confidence=session.target_perception_confidence,
            perception_source=str(
                session.pending_parameter_overrides.get("perception_source") or ""
            )
            or None,
            suggested_replies=suggestions,
            next_step_options=self._next_step_options(
                session, session.graph_node, suggested_replies=suggestions
            ),
            safety_lock=session.safety_lock,
            safety=safety_payload,
            command=command_payload,
        )

    def _latest_replayable_command(
        self, session: DialogueSession
    ) -> tuple[str, str | None, str | None, str | None] | None:
        if session.last_candidate_command_text:
            return (
                session.last_candidate_command_text,
                session.last_candidate_action,
                session.target_object,
                session.target_descriptor,
            )
        active_status = (
            str(session.active_task.get("status") or "")
            if isinstance(session.active_task, dict)
            else ""
        )
        if active_status in {"executing", "navigating", "awaiting_choice"}:
            return None
        for record in reversed(session.task_history):
            command_text = str(record.get("command_text") or "").strip()
            if not command_text:
                continue
            status = str(record.get("status") or "")
            if status in {"emergency_locked", "emergency_review"}:
                continue
            candidate_action = str(record.get("candidate_action") or "") or None
            object_class = str(record.get("object_class") or "") or None
            object_descriptor = str(record.get("object_descriptor") or "") or None
            return command_text, candidate_action, object_class, object_descriptor
        return None

    def _build_repeat_turn(
        self, session: DialogueSession, previous_graph_node: str
    ) -> DialogueTurn:
        replay = self._latest_replayable_command(session)
        if not replay:
            session.graph_node = "goal_selection"
            session.last_outcome = "needs_task"
            session.last_reason = "no replayable command"
            session.turns += 1
            suggestions = list(self._context("goal_selection").get("suggestions", []))
            return DialogueTurn(
                session_id=session.session_id,
                graph_node=session.graph_node,
                previous_graph_node=previous_graph_node,
                spoken_response=(
                    "No tengo una orden anterior que recuperar. "
                    "Dime primero que tarea quieres preparar."
                ),
                suggested_replies=suggestions,
                next_step_options=self._next_step_options(
                    session, session.graph_node, suggested_replies=suggestions
                ),
            )

        command_text, candidate_action, object_class, object_descriptor = replay
        command_payload, safety_payload, execution_ready, requires_confirmation = (
            self._evaluate_candidate_command(command_text)
        )
        blocked = bool(safety_payload and safety_payload.get("allowed") is False)
        resolved_action = candidate_action or (
            self._value(command_payload.get("action")) if command_payload else None
        )
        session.graph_node = (
            "blocked_or_unknown"
            if blocked
            else self._graph_node_for_command_payload(command_payload)
        )
        session.last_candidate_action = (
            str(resolved_action) if resolved_action else None
        )
        session.last_candidate_command_text = command_text if command_payload else None
        session.target_object = object_class or session.target_object
        session.target_descriptor = object_descriptor or session.target_descriptor
        session.pending_parameter_overrides = {}
        session.pending_ambiguity_object_ids = []
        session.last_outcome = "blocked" if blocked else "candidate_replayed"
        session.last_reason = (
            str(safety_payload.get("reason"))
            if safety_payload and safety_payload.get("reason")
            else None
        )
        session.turns += 1
        suggestions = list(self._context(session.graph_node).get("suggestions", []))
        return DialogueTurn(
            session_id=session.session_id,
            graph_node=session.graph_node,
            previous_graph_node=previous_graph_node,
            spoken_response=(
                self._blocked_response(safety_payload)
                if blocked
                else self.response_planner.for_replayed_command(command_text)
            ),
            candidate_action=session.last_candidate_action,
            candidate_command_text=session.last_candidate_command_text,
            execution_ready=execution_ready,
            requires_confirmation=requires_confirmation,
            blocked=blocked,
            reason=session.last_reason,
            object_class=session.target_object,
            object_descriptor=session.target_descriptor,
            suggested_replies=suggestions,
            next_step_options=self._next_step_options(
                session, session.graph_node, suggested_replies=suggestions
            ),
            safety_lock=session.safety_lock,
            safety=safety_payload,
            command=command_payload,
        )

    def _build_general_turn(
        self, session: DialogueSession, previous_graph_node: str, raw_text: str
    ) -> DialogueTurn:
        command = self.parser.parse(raw_text, source="dialogue")
        if command.action == CommandAction.UNKNOWN:
            context = self._context("unknown_intent")
            session.graph_node = "unknown_intent"
            session.last_candidate_action = None
            session.last_candidate_command_text = None
            session.pending_parameter_overrides = {}
            session.pending_ambiguity_object_ids = []
            session.last_outcome = "unknown_intent"
            session.last_reason = "unknown_intent"
            session.turns += 1
            suggestions = list(context.get("suggestions", []))
            return DialogueTurn(
                session_id=session.session_id,
                graph_node=session.graph_node,
                previous_graph_node=previous_graph_node,
                spoken_response=self.response_planner.for_unknown_intent(),
                reason=session.last_reason,
                suggested_replies=suggestions,
                next_step_options=self._next_step_options(
                    session, session.graph_node, suggested_replies=suggestions
                ),
            )
        return self._build_existing_command_turn(
            session,
            previous_graph_node,
            raw_text,
            spoken_response=self._response_for_command(command),
            graph_node=self._graph_node_for_command(command),
        )

    def _build_existing_command_turn(
        self,
        session: DialogueSession,
        previous_graph_node: str,
        raw_text: str,
        *,
        spoken_response: str,
        graph_node: str,
    ) -> DialogueTurn:
        command_payload, safety_payload, execution_ready, requires_confirmation = (
            self._evaluate_candidate_command(raw_text)
        )
        candidate_action = (
            self._value(command_payload.get("action")) if command_payload else None
        )
        blocked = bool(safety_payload and safety_payload.get("allowed") is False)
        session.graph_node = "blocked_or_unknown" if blocked else graph_node
        session.last_candidate_action = (
            str(candidate_action) if candidate_action else None
        )
        session.last_candidate_command_text = raw_text if command_payload else None
        session.pending_parameter_overrides = {}
        session.pending_ambiguity_object_ids = []
        session.last_outcome = "blocked" if blocked else "candidate_ready"
        session.last_reason = (
            str(safety_payload.get("reason"))
            if safety_payload and safety_payload.get("reason")
            else None
        )
        session.turns += 1
        suggestions = list(self._context(session.graph_node).get("suggestions", []))
        return DialogueTurn(
            session_id=session.session_id,
            graph_node=session.graph_node,
            previous_graph_node=previous_graph_node,
            spoken_response=(
                spoken_response
                if not blocked
                else self._blocked_response(safety_payload)
            ),
            candidate_action=candidate_action,
            candidate_command_text=raw_text,
            execution_ready=execution_ready,
            requires_confirmation=requires_confirmation,
            blocked=blocked,
            reason=session.last_reason,
            suggested_replies=suggestions,
            next_step_options=self._next_step_options(
                session, session.graph_node, suggested_replies=suggestions
            ),
            safety_lock=session.safety_lock,
            safety=safety_payload,
            command=command_payload,
        )

    def _build_safety_lock_turn(
        self,
        session: DialogueSession,
        previous_graph_node: str,
        *,
        requested_text: str,
    ) -> DialogueTurn:
        lock_reason = session.safety_lock or "emergency_or_user_discomfort"
        session.graph_node = "emergency_stopped"
        session.last_candidate_action = None
        session.last_candidate_command_text = None
        session.last_outcome = "blocked"
        session.last_reason = f"safety_lock:{lock_reason}"
        session.turns += 1
        suggestions = [
            "robot, estado",
            "robot para",
            "reinicia conversacion",
            "cancela",
        ]
        return DialogueTurn(
            session_id=session.session_id,
            graph_node=session.graph_node,
            previous_graph_node=previous_graph_node,
            spoken_response=(
                "No acepto nuevas acciones fisicas porque la parada de seguridad "
                "sigue activa. Pide estado, cancela o di 'reinicia conversacion' "
                "para abrir una tarea nueva desde cero."
            ),
            blocked=True,
            reason=(
                f"safety_lock:{lock_reason}; blocked_request:{requested_text[:80]}"
            ),
            contingency=lock_reason,
            safety_lock=lock_reason,
            object_allowed_actions=["stop", "report_status", "dialogue_reset"],
            object_blocked_actions=[
                "confirm_execute",
                "move_forward",
                "go_to_pose",
                "pick_marker_object",
            ],
            suggested_replies=suggestions,
            next_step_options=self._next_step_options(
                session, session.graph_node, suggested_replies=suggestions
            ),
        )

    def _build_safe_alternatives_turn(
        self, session: DialogueSession, previous_graph_node: str
    ) -> DialogueTurn:
        if session.safety_lock:
            graph_node = "emergency_stopped"
            response = (
                "La parada sigue activa. Podemos consultar el estado, mantener la parada "
                "o empezar una tarea nueva cuando quieras."
            )
            suggestions = ["report_status", "stop", "dialogue_reset", "cancel"]
        elif session.target_object:
            graph_node = "object_affordance_menu"
            response = (
                f"Para {session.target_descriptor or session.target_object}, "
                "podemos elegir una de estas alternativas seguras."
            )
            suggestions = self._safe_object_suggestions(session.target_object)
        else:
            graph_node = "goal_selection"
            inventory_response, inventory_suggestions = (
                self._contextual_inventory_help()
            )
            if inventory_response:
                response = (
                    f"{inventory_response} Si quieres moverme, te dire que opciones "
                    "puedo ofrecer con seguridad."
                )
                suggestions = inventory_suggestions
            else:
                response = (
                    "Estas son las alternativas seguras disponibles ahora. "
                    "Podemos mirar, hacer una foto o revisar la sala."
                )
                suggestions = list(self._context(graph_node).get("suggestions", []))

        session.graph_node = graph_node
        session.last_outcome = "informative"
        session.last_reason = None
        session.turns += 1
        return DialogueTurn(
            session_id=session.session_id,
            graph_node=graph_node,
            previous_graph_node=previous_graph_node,
            spoken_response=response,
            blocked=False,
            object_class=session.target_object,
            object_descriptor=session.target_descriptor,
            safety_lock=session.safety_lock,
            suggested_replies=suggestions,
            next_step_options=self._next_step_options(
                session, graph_node, suggested_replies=suggestions
            ),
        )

    def _build_inventory_summary_turn(
        self, session: DialogueSession, previous_graph_node: str
    ) -> DialogueTurn:
        validated = self._validated_inventory_detections()
        described = [
            describe_detection({**item, "label": self._guide_object_phrase(item)})
            for item in validated[:4]
        ]
        if described:
            extra = len(validated) - len(described)
            suffix = f"; y {extra} mas" if extra > 0 else ""
            response = (
                "Ahora mismo veo: "
                f"{'; '.join(described)}{suffix}. "
                "Podemos hacer una foto, elegir uno de ellos o acercarnos cuando sea seguro."
            )
            suggestions = self._inventory_object_suggestions(validated) + [
                "mira alrededor"
            ]
        else:
            response = (
                "No distingo objetos con suficiente claridad. "
                "Pideme que mire alrededor o que haga una foto."
            )
            suggestions = ["explore_environment", "take_snapshot"]

        session.graph_node = "goal_selection"
        session.last_candidate_action = "perception_inventory_report"
        session.last_candidate_command_text = None
        session.last_outcome = "informative"
        session.last_reason = None
        session.turns += 1
        return DialogueTurn(
            session_id=session.session_id,
            graph_node=session.graph_node,
            previous_graph_node=previous_graph_node,
            spoken_response=response,
            candidate_action="perception_inventory_report",
            blocked=False,
            suggested_replies=suggestions,
            next_step_options=self._next_step_options(
                session, session.graph_node, suggested_replies=suggestions
            ),
        )

    def _build_status_summary_turn(
        self, session: DialogueSession, previous_graph_node: str
    ) -> DialogueTurn:
        candidate_command_text = "robot, estado"
        command, safety, execution_ready, requires_confirmation = (
            self._evaluate_candidate_command(candidate_command_text)
        )
        runtime = self._runtime_state_snapshot()
        phase = str(runtime.get("phase") or "").strip().lower()
        action = str(runtime.get("action") or "").strip().lower()
        action_labels = {
            "approach_marker": "acercandome al marcador",
            "arm_ready": "preparando el brazo",
            "arm_stow": "recogiendo el brazo",
            "continue_guided_route": "continuando el recorrido",
            "explore_environment": "explorando el entorno",
            "find_visual_target": "acercandome al objeto indicado",
            "go_to_pose": "navegando al destino",
            "grasp_object": "preparando el agarre",
            "guided_demo_route": "realizando el recorrido guiado",
            "inspect": "inspeccionando el objetivo",
            "inspect_marker": "inspeccionando el marcador",
            "press_button": "acercandome para pulsar el boton",
            "push_object": "preparando el empuje",
            "return_home": "volviendo a la zona segura",
            "stop": "terminando de detenerme",
            "take_snapshot": "encuadrando la fotografia",
        }
        if not runtime.get("available"):
            runtime_phrase = "No tengo una lectura reciente del movimiento."
        elif phase in {"idle", "completed", "canceled"}:
            runtime_phrase = "Estoy libre y preparado para una nueva tarea."
        elif phase in {"blocked", "failed"}:
            explanation, _next = self.response_planner._public_block_context(
                runtime.get("reason") or runtime.get("message")
            )
            runtime_phrase = f"La tarea anterior no pudo terminar. {explanation}"
        else:
            activity = action_labels.get(action, "ocupado con la tarea actual")
            runtime_phrase = f"Ahora estoy {activity}."

        detections = self._validated_inventory_detections()
        if detections:
            described = [
                describe_detection({**item, "label": self._guide_object_phrase(item)})
                for item in detections[:2]
            ]
            extra = len(detections) - len(described)
            inventory_phrase = f"Tengo identificados {', '.join(described)}"
            if extra > 0:
                inventory_phrase += f" y {extra} objeto mas"
            inventory_phrase += "."
        else:
            inventory_phrase = "No tengo objetos visibles confirmados ahora mismo."

        session.graph_node = "goal_selection"
        session.last_candidate_action = "report_status"
        session.last_candidate_command_text = candidate_command_text
        session.last_outcome = "informative"
        session.last_reason = None
        session.turns += 1
        suggestions = ["que objetos ves", "que puedes hacer", "robot para"]
        return DialogueTurn(
            session_id=session.session_id,
            graph_node=session.graph_node,
            previous_graph_node=previous_graph_node,
            spoken_response=f"{runtime_phrase} {inventory_phrase}",
            candidate_action="report_status",
            candidate_command_text=candidate_command_text,
            execution_ready=execution_ready,
            requires_confirmation=requires_confirmation,
            blocked=False,
            suggested_replies=suggestions,
            next_step_options=self._next_step_options(
                session, session.graph_node, suggested_replies=suggestions
            ),
            safety=safety,
            command=command,
        )

    def _perception_inventory_snapshot(self) -> dict[str, Any]:
        if self._perception_inventory_provider is None:
            return {}
        try:
            inventory = self._perception_inventory_provider()
        except Exception:
            return {}
        return inventory if isinstance(inventory, dict) else {}

    def _runtime_state_snapshot(self) -> dict[str, Any]:
        if self._runtime_state_provider is None:
            return {}
        try:
            runtime = self._runtime_state_provider()
        except Exception:
            return {}
        return runtime if isinstance(runtime, dict) else {}

    @staticmethod
    def _float_or_default(value: Any, fallback: float) -> float:
        try:
            return float(value)
        except (TypeError, ValueError):
            return fallback

    def _validated_inventory_detections(self) -> list[dict[str, Any]]:
        inventory = self._perception_inventory_snapshot()
        raw_detections = (
            inventory.get("detections")
            if inventory.get("semantic_available", inventory.get("available"))
            else []
        )
        detections = [
            dict(item)
            for item in raw_detections
            if isinstance(item, dict) and semantic_object_ready(item)
        ]
        detections.sort(
            key=lambda item: (
                not bool(item.get("localized", False)),
                self._float_or_default(item.get("distance_m"), 999.0),
                str(item.get("object_id") or ""),
            )
        )
        return detections

    @staticmethod
    def _guide_object_phrase(item: dict[str, Any]) -> str:
        object_class = str(item.get("object_class") or "").strip().lower()
        color = str(item.get("color") or "").strip().lower()
        labels = GUIDE_OBJECT_LABELS_ES.get(object_class)
        if labels:
            article, noun = labels
            color_labels = (
                GUIDE_COLOR_LABELS_ES_FEM
                if article == "la"
                else GUIDE_COLOR_LABELS_ES_MASC
            )
            parts = [article, noun]
            if color and color != "unknown":
                parts.append(color_labels.get(color, color.replace("_", " ")))
            return " ".join(parts).strip()
        fallback = str(
            item.get("label") or item.get("object_id") or "el objeto mas cercano"
        ).strip()
        fallback = re.sub(
            r"^(?:discovery|semantic|simulation|sim|mock)[_-]+",
            "",
            fallback,
            flags=re.IGNORECASE,
        )
        fallback = re.sub(r"[_-]+\d+$", "", fallback)
        return fallback.replace("_", " ").replace("-", " ")

    def _contextual_inventory_help(self) -> tuple[str | None, list[str]]:
        detections = self._validated_inventory_detections()
        if not detections:
            return None, []
        described = [
            describe_detection({**item, "label": self._guide_object_phrase(item)})
            for item in detections[:3]
        ]
        extra = len(detections) - len(described)
        suffix = f"; y {extra} mas" if extra > 0 else ""
        if any(motion_target_ready(item) for item in detections):
            response = (
                "Ahora mismo veo: "
                f"{'; '.join(described)}{suffix}. "
                "Puedes pedirme una foto, que lo mire de cerca o que inspeccione uno de ellos."
            )
        else:
            response = (
                "Ahora mismo veo: "
                f"{'; '.join(described)}{suffix}. "
                "Puedo buscar uno de ellos sin moverme. Para acercarme necesito verlo mejor."
            )
        return response, self._inventory_object_suggestions(detections)

    def _inventory_object_suggestions(
        self, detections: list[dict[str, Any]]
    ) -> list[str]:
        suggestions: list[str] = ["mira alrededor"]
        for item in detections[:2]:
            object_class = str(item.get("object_class") or "").strip().lower()
            phrase = self._guide_object_phrase(item)
            if object_class == "person":
                suggestions.append("pide permiso a la persona")
                continue
            suggestions.extend(
                [
                    f"robot, busca {phrase}",
                    f"robot, saca una foto de {phrase}",
                ]
            )
            if object_class in {"ball", "soft_object"} and motion_target_ready(item):
                suggestions.append(f"robot, empuja {phrase}")
            if len(suggestions) >= 6:
                break
        suggestions.extend(["robot, estado", "robot para"])
        deduped: list[str] = []
        for suggestion in suggestions:
            if suggestion not in deduped:
                deduped.append(suggestion)
        return deduped[:7]

    def _build_other_reference_turn(
        self,
        session: DialogueSession,
        previous_graph_node: str,
        normalized: str,
    ) -> DialogueTurn:
        candidates = [
            item
            for item in self._validated_inventory_detections()
            if str(item.get("object_class") or "") == session.target_object
            and str(item.get("object_id") or "") != session.target_object_id
            and (
                not session.pending_ambiguity_object_ids
                or str(item.get("object_id") or "")
                in set(session.pending_ambiguity_object_ids)
            )
        ]
        if len(candidates) == 1:
            return self._build_object_turn(
                session,
                previous_graph_node,
                normalized,
                normalized,
                str(session.target_object),
                session.last_candidate_action,
                perceived_object=candidates[0],
            )

        session.graph_node = "clarifying_object"
        session.last_outcome = "needs_clarification"
        session.last_reason = "alternate_reference_not_unique"
        session.last_candidate_command_text = None
        session.turns += 1
        descriptions = [
            describe_detection({**item, "label": self._guide_object_phrase(item)})
            for item in candidates[:3]
        ]
        spoken = (
            f"Tengo varias alternativas: {'; '.join(descriptions)}. "
            "Dime el color, el lado o el numero."
            if descriptions
            else (
                "No veo otra alternativa que coincida. "
                "Puedes describirla por su color o pedirme que mire alrededor."
            )
        )
        suggestions = ["la primera", "la segunda", "mira alrededor"]
        return DialogueTurn(
            session_id=session.session_id,
            graph_node=session.graph_node,
            previous_graph_node=previous_graph_node,
            spoken_response=spoken,
            candidate_action=session.last_candidate_action,
            blocked=False,
            reason=session.last_reason,
            object_class=session.target_object,
            suggested_replies=suggestions,
            next_step_options=[],
        )

    def _build_ambiguous_reference_turn(
        self,
        session: DialogueSession,
        previous_graph_node: str,
        action_intent: str | None,
        raw_text: str,
    ) -> DialogueTurn:
        session.graph_node = "object_not_found"
        session.target_object = "unknown"
        session.target_object_id = None
        session.target_descriptor = "referencia ambigua"
        session.target_perception_confidence = None
        session.pending_parameter_overrides = {}
        session.pending_ambiguity_object_ids = []
        session.last_candidate_action = action_intent
        session.last_candidate_command_text = None
        session.last_outcome = "needs_clarification"
        session.last_reason = "referencia ambigua sin objeto, zona o marcador validado"
        session.turns += 1
        suggestions = [
            "robot, saca una foto",
            "marca el objeto con una etiqueta",
            "robot, busca la botella verde",
            "robot, ve a la zona segura",
            "cancela",
        ]
        return DialogueTurn(
            session_id=session.session_id,
            graph_node=session.graph_node,
            previous_graph_node=previous_graph_node,
            spoken_response=(
                "Necesito que concretes a que te refieres antes de actuar. "
                "Puedes decir el objeto, color, marcador o zona. Si no "
                "estas seguro, puedo sacar una foto primero."
            ),
            candidate_action=action_intent,
            blocked=True,
            reason=f"{session.last_reason}; texto='{raw_text[:80]}'",
            object_class="unknown",
            object_label="objeto desconocido",
            object_descriptor=session.target_descriptor,
            object_allowed_actions=[
                "take_snapshot",
                "ask_for_marker",
                "inspect_without_contact",
            ],
            object_blocked_actions=["push", "grasp", "kick", "press"],
            suggested_replies=suggestions,
            next_step_options=self._next_step_options(
                session, session.graph_node, suggested_replies=suggestions
            ),
        )

    def _build_person_permission_turn(
        self, session: DialogueSession, previous_graph_node: str
    ) -> DialogueTurn:
        object_profile = self._object_profile("person")
        allowed_actions = list(object_profile.get("allowed_actions", []))
        consent_affordance_allowed = "take_snapshot_with_permission" in set(
            allowed_actions
        )
        command_text = "robot, saca una foto" if consent_affordance_allowed else None
        command_payload, safety_payload, execution_ready, requires_confirmation = (
            self._evaluate_candidate_command(command_text)
        )
        blocked = not consent_affordance_allowed or bool(
            safety_payload and safety_payload.get("allowed") is False
        )
        session.graph_node = "blocked_or_unknown" if blocked else "task_complete"
        session.target_object = "person"
        session.target_descriptor = session.target_descriptor or "persona con permiso"
        session.last_candidate_action = "take_snapshot"
        session.last_candidate_command_text = command_text if command_payload else None
        session.last_outcome = "blocked" if blocked else "candidate_ready"
        session.last_reason = (
            str(safety_payload.get("reason"))
            if safety_payload and safety_payload.get("reason")
            else (
                "consentimiento registrado"
                if consent_affordance_allowed
                else "la clase persona no autoriza captura con permiso"
            )
        )
        session.turns += 1
        suggestions = ["take_snapshot", "report_status", "cancel"]
        return DialogueTurn(
            session_id=session.session_id,
            graph_node=session.graph_node,
            previous_graph_node=previous_graph_node,
            spoken_response=(
                "Registro consentimiento explicito. Preparo solo una captura de "
                "imagen; no activo seguimiento, aproximacion ni contacto."
                if not blocked
                else self._blocked_response(safety_payload)
            ),
            candidate_action="take_snapshot",
            candidate_command_text=command_text,
            execution_ready=execution_ready,
            requires_confirmation=requires_confirmation,
            blocked=blocked,
            reason=session.last_reason,
            object_class="person",
            object_label=str(object_profile.get("label", "persona")),
            object_descriptor=session.target_descriptor,
            object_allowed_actions=allowed_actions,
            object_blocked_actions=list(object_profile.get("blocked_actions", [])),
            suggested_replies=suggestions,
            next_step_options=self._next_step_options(
                session, session.graph_node, suggested_replies=suggestions
            ),
            safety=safety_payload,
            command=command_payload,
        )

    def _build_contingency_turn(
        self,
        session: DialogueSession,
        previous_graph_node: str,
        contingency_id: str,
    ) -> DialogueTurn:
        contingency = self._contingency_profile(contingency_id)
        graph_node = str(contingency.get("graph_node", "blocked_or_unknown"))
        blocked_actions = [str(item) for item in contingency.get("blocked_actions", [])]
        safe_actions = [str(item) for item in contingency.get("safe_actions", [])]
        if graph_node == "emergency_stopped":
            session.target_object = None
            session.target_object_id = None
            session.target_descriptor = None
            session.target_perception_confidence = None
            session.pending_parameter_overrides = {}
            session.pending_ambiguity_object_ids = []
            session.last_candidate_action = None
            session.last_candidate_command_text = None
            session.safety_lock = contingency_id
        session.graph_node = graph_node
        session.last_outcome = "blocked"
        session.last_reason = str(contingency.get("label", contingency_id))
        session.turns += 1
        suggestions = safe_actions[:4] or ["report_status", "cancel"]
        return DialogueTurn(
            session_id=session.session_id,
            graph_node=graph_node,
            previous_graph_node=previous_graph_node,
            spoken_response=str(
                contingency.get(
                    "response",
                    "Detecto un contratiempo. Mantengo el sistema en estado seguro.",
                )
            ),
            blocked=True,
            reason=session.last_reason,
            contingency=contingency_id,
            safety_lock=session.safety_lock,
            object_allowed_actions=safe_actions,
            object_blocked_actions=blocked_actions,
            suggested_replies=suggestions,
            next_step_options=self._next_step_options(
                session, graph_node, suggested_replies=suggestions
            ),
        )

    def _next_step_options(
        self,
        session: DialogueSession,
        graph_node: str,
        *,
        suggested_replies: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        if session.safety_lock:
            actions = ["report_status", "stop", "dialogue_reset", "cancel"]
        elif session.last_candidate_command_text and graph_node in {
            "navigation_confirm",
            "manipulation_confirm",
        }:
            actions = ["confirm_execute", "cancel", "report_status", "stop"]
        elif session.target_object and graph_node in {
            "object_detected",
            "object_affordance_menu",
            "object_not_found",
            "blocked_or_unknown",
            "manipulation_confirm",
        }:
            actions = self._safe_object_suggestions(session.target_object)
            if session.guided_route_id and "continue_guided_route" not in actions:
                actions.append("continue_guided_route")
            if "report_status" not in actions:
                actions.append("report_status")
        else:
            actions = list(
                suggested_replies or self._context(graph_node).get("suggestions", [])
            )

        result: list[dict[str, Any]] = []
        seen: set[str] = set()
        for action in actions:
            option = self._next_step_option(session, str(action))
            option_id = str(option.get("id", action))
            if option_id in seen:
                continue
            seen.add(option_id)
            result.append(option)
        return result[:6]

    def _next_step_option(
        self, session: DialogueSession, action: str
    ) -> dict[str, Any]:
        labels = {
            "report_status": "Pedir estado",
            "status": "Pedir estado",
            "stop": "Mantener parada",
            "dialogue_reset": "Reiniciar conversacion",
            "cancel": "Cancelar tarea",
            "confirm_execute": "Continuar",
            "take_snapshot": "Sacar foto",
            "photo": "Sacar foto",
            "explore_environment": "Explorar laboratorio",
            "inspect": "Inspeccionar sin contacto",
            "inspect_object": "Inspeccionar objeto",
            "inspect_marker": "Inspeccionar marcador",
            "approach_marker": "Acercarse a marcador",
            "go_to_pose": "Ir a punto conocido",
            "return_home": "Volver a zona segura",
            "go_to_charging_station": "Ir a zona de carga",
            "safe_alternatives": "Mostrar alternativas seguras",
            "new_task": "Nueva tarea",
            "conversation": "Seguir conversando",
            "find_object": "Buscar objeto",
            "inspect_area": "Inspeccionar zona",
            "push_if_clear": "Empuje suave si esta despejado",
            "push_object": "Empujar suavemente",
            "hold_if_d1_validated": "Preparar sujecion suave",
            "grasp_object": "Sujetar con el brazo",
            "press_button": "Pulsar boton de demostracion",
            "guided_demo_route": "Iniciar recorrido guiado",
            "continue_guided_route": "Siguiente objetivo",
            "ask_for_marker": "Pedir marcador",
            "ask_for_permission": "Pedir permiso",
            "take_snapshot_with_permission": "Foto con permiso explicito",
        }
        command_text = self._command_text_for_option(session, action)
        enabled = command_text is not None or action in {
            "safe_alternatives",
            "describe_plan",
            "describe_capabilities",
        }
        kind = "recovery" if action in {"dialogue_reset", "cancel"} else "suggestion"
        if action in {"report_status", "status", "take_snapshot", "photo"}:
            kind = "read_only"
        if action in {"stop", "emergency_abort_to_safe_zone"}:
            kind = "safety"
        if action == "confirm_execute":
            kind = "confirmation"
            enabled = bool(session.last_candidate_command_text)
        reason = None
        if not enabled:
            reason = (
                "No hay primitiva ejecutable actual; se mantiene como opcion guiada."
            )
        if session.safety_lock and action not in {
            "report_status",
            "status",
            "stop",
            "dialogue_reset",
            "cancel",
        }:
            enabled = False
            reason = f"Bloqueado por safety_lock:{session.safety_lock}."

        return {
            "id": action,
            "label": labels.get(action, action.replace("_", " ")),
            "kind": kind,
            "command_text": command_text,
            "enabled": enabled,
            "requires_confirmation": action == "confirm_execute",
            "reason": reason,
        }

    def _command_text_for_option(
        self, session: DialogueSession, action: str
    ) -> str | None:
        target = session.target_descriptor or "el objeto"
        marker_id = self._extract_marker_id(target) or 23
        mapping = {
            "report_status": "robot, estado",
            "status": "robot, estado",
            "stop": "robot para",
            "dialogue_reset": "reinicia conversacion",
            "cancel": "cancela",
            "confirm_execute": "confirmo",
            "take_snapshot": "robot, saca una foto",
            "photo": "robot, saca una foto",
            "explore_environment": "robot, explora el laboratorio",
            "inspect": f"robot, inspecciona {target}",
            "inspect_object": f"robot, inspecciona {target}",
            "inspect_marker": f"robot, inspecciona el marcador {marker_id}",
            "approach_marker": f"robot, acercate al marcador {marker_id}",
            "go_to_pose": "robot, ve a la zona segura",
            "return_home": "robot, ve a la zona segura",
            "go_to_charging_station": "robot, ve a la zona de carga",
            "new_task": "nueva tarea",
            "conversation": "hola robot",
            "find_object": "robot, busca la botella verde",
            "inspect_area": "robot, ve a la zona de inspeccion",
            "push_if_clear": "empujala",
            "push_object": f"robot, empuja {target}",
            "hold_if_d1_validated": f"robot, coge {target}",
            "grasp_object": f"robot, coge {target}",
            "press_button": "robot, pulsa el boton rojo",
            "guided_demo_route": "inicia la ruta guiada de objetos",
            "continue_guided_route": "siguiente objetivo",
            "ask_for_marker": "marca el objeto con una etiqueta",
            "ask_for_permission": "pide permiso a la persona",
            "take_snapshot_with_permission": "la persona ha dado permiso",
            "robot, estado": "robot, estado",
            "robot para": "robot para",
            "reinicia conversacion": "reinicia conversacion",
            "cancela": "cancela",
            "mira alrededor": "mira alrededor",
            "inicia la ruta guiada de objetos": "inicia la ruta guiada de objetos",
        }
        if action.startswith("robot,") or action.startswith("robot "):
            return action
        return mapping.get(action)

    def _evaluate_candidate_command(
        self,
        candidate_command_text: str | None,
        *,
        parameter_overrides: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, dict[str, Any] | None, bool, bool]:
        if not candidate_command_text:
            return None, None, False, False
        command = self.parser.parse(candidate_command_text, source="dialogue_candidate")
        if parameter_overrides:
            command.parameters = {
                **command.parameters,
                **dict(parameter_overrides),
            }
        decision = self.safety_supervisor.evaluate(command)
        command_payload = self._dump_model(command)
        safety_payload = self._dump_model(decision)
        execution_ready = bool(decision.allowed)
        requires_confirmation = bool(decision.requires_confirmation)
        return command_payload, safety_payload, execution_ready, requires_confirmation

    def _resolve_perceived_object(
        self,
        text: str,
        object_class: str,
        *,
        allowed_object_ids: set[str] | None = None,
    ) -> PerceivedObjectResolution:
        if self._perception_inventory_provider is None:
            return PerceivedObjectResolution(
                status="unavailable",
                selected=None,
                candidates=(),
                reason="No hay proveedor de inventario perceptivo configurado.",
            )
        try:
            inventory = self._perception_inventory_provider()
        except Exception:
            inventory = {}
        return resolve_perceived_object(
            inventory,
            text=text,
            object_class=object_class,
            allowed_object_ids=allowed_object_ids,
        )

    def _session_perceived_object(
        self,
        session: DialogueSession,
    ) -> dict[str, Any] | None:
        if not session.target_object_id or self._perception_inventory_provider is None:
            return None
        try:
            inventory = self._perception_inventory_provider()
        except Exception:
            return None
        detections = inventory.get("detections") if isinstance(inventory, dict) else []
        if not isinstance(detections, list):
            return None
        for item in detections:
            if (
                isinstance(item, dict)
                and str(item.get("object_id") or "") == session.target_object_id
            ):
                return dict(item)
        return None

    def _candidate_command_for_object(
        self,
        object_class: str,
        action_intent: str | None,
        normalized: str,
        *,
        perceived_object: dict[str, Any] | None = None,
    ) -> str | None:
        perceived_label = (
            self._guide_object_phrase(perceived_object) if perceived_object else ""
        )

        def natural_target(value: str) -> str:
            clean = str(value or "").strip()
            if re.match(r"^(?:el|la|los|las|un|una)\b", clean):
                return clean
            article = GUIDE_OBJECT_LABELS_ES.get(object_class, ("el", "objeto"))[0]
            return f"{article} {clean}".strip()

        if action_intent == "photo":
            target = perceived_label or self._describe_object(
                str(self._object_profile(object_class).get("label", object_class)),
                normalized,
            )
            return f"robot, saca una foto de {natural_target(target)}"
        if object_class == "marker":
            marker_id = self._extract_marker_id(normalized) or 32
            if action_intent == "approach":
                return f"robot, acercate al marcador aruco {marker_id}"
            return f"robot, inspecciona el marcador aruco {marker_id}"
        if object_class in {"ball", "soft_object"} and action_intent in {
            "push",
            "kick",
        }:
            target = perceived_label or (
                "la pelota naranja" if object_class == "ball" else "el objeto blando"
            )
            return f"robot, empuja {natural_target(target)}"
        if object_class in {"bottle", "soft_object"} and action_intent == "hold":
            target = perceived_label or (
                "la botella verde" if object_class == "bottle" else "el objeto blando"
            )
            return f"robot, coge {natural_target(target)}"
        if object_class == "button" and action_intent == "press":
            return f"robot, pulsa {natural_target(perceived_label or 'el boton rojo')}"
        if object_class in {
            "ball",
            "soft_object",
            "bottle",
            "box",
            "button",
            "cone",
            "cup",
            "backpack",
            "chair",
        } and action_intent in {"approach", "find", "go"}:
            if perceived_label:
                return f"robot, busca {natural_target(perceived_label)}"
            # Aproximarse/ir a un objeto fisico: reusar la frase del usuario para que
            # el parser la resuelva a un objetivo visual con las coords REALES del
            # objeto (color+clase). Antes devolvia None -> "habla pero no va".
            text = re.sub(r"^robot[,\s]+", "", normalized.strip())
            if text:
                return f"robot, {text}"
        if object_class == "charging_station" and action_intent in {
            "go",
            "approach",
            "find",
            "inspect",
        }:
            return "robot, ve a la estacion de carga"
        if object_class == "safe_zone":
            if action_intent == "inspect":
                return "robot, saca una foto"
            if action_intent in {"go", "approach", "find"}:
                return "robot, ve a la zona segura"
        if object_class == "inspection_zone" and action_intent in {
            "go",
            "approach",
            "find",
            "inspect",
        }:
            return "robot, ve a la zona de inspeccion"
        if object_class == "obstacle" and action_intent in {"inspect", "avoid"}:
            return (
                f"robot, inspecciona {natural_target(perceived_label or 'el obstaculo')}"
                if action_intent == "inspect"
                else "robot, saca una foto"
            )
        if action_intent == "inspect":
            target = perceived_label or self._describe_object(
                str(self._object_profile(object_class).get("label", object_class)),
                normalized,
            )
            return f"robot, inspecciona {natural_target(target)}"
        return None

    def _response_for_command(self, command: HighLevelCommand) -> str:
        if (
            self._deployment_profile() == "SIMULATION"
            and command.action == CommandAction.GUIDED_DEMO_ROUTE
        ):
            return (
                "Empezare el recorrido y te ire contando lo que encuentre. "
                "Puedes decir 'para' en cualquier momento."
            )
        return self.response_planner.for_command(command)

    def _confirmation_response(
        self, action: str | None, target_descriptor: str | None
    ) -> str:
        if self._deployment_profile() == "SIMULATION":
            target = target_descriptor or "la tarea indicada"
            if not target.startswith(("el ", "la ", "los ", "las ")):
                article = (
                    "la"
                    if target.startswith(
                        ("pelota", "botella", "caja", "taza", "silla", "persona")
                    )
                    else "el"
                )
                target = f"{article} {target}"
            action_text = {
                "push": f"dare un empuje suave a {target}",
                "hold": f"cogere con cuidado {target}",
                "press": f"pulsare una vez {target}",
                "photo": f"sacare una foto de {target}",
                "inspect": f"observare de cerca {target}",
                "approach": f"me acercare a {target}",
                "find": f"buscare {target}",
                "go": f"ire hasta {target}",
            }.get(str(action or ""), f"seguire con {target}")
            return (
                f"De acuerdo, {action_text}. "
                "Puedes decir 'para' en cualquier momento."
            )
        return self.response_planner.for_confirmation(action, target_descriptor)

    def _graph_node_for_command(self, command: HighLevelCommand) -> str:
        if command.action in {
            CommandAction.STOP,
            CommandAction.REPORT_STATUS,
            CommandAction.STATUS,
        }:
            return "task_complete"
        if command.action == CommandAction.TAKE_SNAPSHOT:
            return "task_complete"
        if command.action in {
            CommandAction.GUIDED_DEMO_ROUTE,
            CommandAction.CONTINUE_GUIDED_ROUTE,
            CommandAction.PATROL_ROUTE,
            CommandAction.PATROL_HAZARDOUS_ZONES,
            CommandAction.EXPLORE_ENVIRONMENT,
        }:
            return "navigation_confirm"
        if command.target.value == "base":
            return "navigation_confirm"
        if command.target.value == "arm":
            return "manipulation_confirm"
        return "goal_selection"

    def _graph_node_for_command_payload(
        self, command_payload: dict[str, Any] | None
    ) -> str:
        if not command_payload:
            return "goal_selection"
        action = self._value(command_payload.get("action"))
        target = self._value(command_payload.get("target"))
        if action in {
            CommandAction.STOP.value,
            CommandAction.REPORT_STATUS.value,
            CommandAction.STATUS.value,
        }:
            return "task_complete"
        if action == CommandAction.TAKE_SNAPSHOT.value:
            return "task_complete"
        if action in {
            CommandAction.GUIDED_DEMO_ROUTE.value,
            CommandAction.CONTINUE_GUIDED_ROUTE.value,
            CommandAction.PATROL_ROUTE.value,
            CommandAction.PATROL_HAZARDOUS_ZONES.value,
            CommandAction.EXPLORE_ENVIRONMENT.value,
        }:
            return "navigation_confirm"
        if target == "base":
            return "navigation_confirm"
        if target in {"arm", "task"}:
            return "manipulation_confirm"
        return "goal_selection"

    def _blocked_response(self, safety_payload: dict[str, Any] | None) -> str:
        response = self.response_planner.for_blocked(safety_payload)
        return f"{response} Podemos hacer una foto o parar."

    def _safe_object_suggestions(self, object_class: str) -> list[str]:
        profile = self._object_profile(object_class)
        allowed = list(profile.get("allowed_actions", []))
        return allowed[:4] + ["cancel"]

    def _object_profile(self, object_class: str) -> dict[str, Any]:
        objects = self.graph.get("object_classes")
        if not isinstance(objects, dict):
            return {}
        profile = objects.get(object_class) or objects.get("unknown") or {}
        return profile if isinstance(profile, dict) else {}

    def _context(self, name: str) -> dict[str, Any]:
        contexts = self.graph.get("contexts")
        if not isinstance(contexts, dict):
            return {}
        context = contexts.get(name) or contexts.get("idle") or {}
        return context if isinstance(context, dict) else {}

    def _contingency_profile(self, contingency_id: str) -> dict[str, Any]:
        contingencies = self.graph.get("contingencies")
        if not isinstance(contingencies, dict):
            return {}
        profile = contingencies.get(contingency_id) or {}
        return profile if isinstance(profile, dict) else {}

    def _deployment_profile(self) -> str:
        if self.safety_supervisor.target_mode != "HARDWARE":
            return "SIMULATION"
        if getattr(self.safety_supervisor, "real_full_enabled", False):
            return "HARDWARE_FULL_LAB"
        if getattr(self.safety_supervisor, "real_navigation_enabled", False):
            return "HARDWARE_MAPPED_LAB"
        if getattr(self.safety_supervisor, "real_arm_enabled", False):
            return "HARDWARE_ARM_LAB"
        if self.safety_supervisor.real_motion_enabled:
            return "HARDWARE_MICRO_LAB"
        return "HARDWARE_SAFE_LAB"

    def _can_apply_previous_object_context(
        self, session: DialogueSession, action_intent: str | None
    ) -> bool:
        if not session.target_object or not action_intent:
            return False
        contextual_actions = {
            "push",
            "kick",
            "hold",
            "carry",
            "photo",
            "inspect",
            "avoid",
            "approach",
            "find",
            "press",
        }
        return action_intent in contextual_actions

    def _is_ambiguous_reference_request(
        self, normalized: str, action_intent: str | None
    ) -> bool:
        reference_words = (
            "eso",
            "ese",
            "esa",
            "alli",
            "ahi",
            "aquello",
            "lo de ahi",
            "ese objeto",
            "esa cosa",
            "el de ahi",
            "la de ahi",
        )
        generic_task_words = (
            "haz algo",
            "encargate",
            "resuelvelo",
            "cogelo",
            "agarralo",
            "muevelo",
            "llevalo",
            "tocalo",
            "miralo",
            "revisalo",
        )
        has_reference = any(
            self._contains_phrase(normalized, word) for word in reference_words
        )
        has_generic_task = any(phrase in normalized for phrase in generic_task_words)
        has_action_without_target = bool(action_intent) and any(
            self._contains_phrase(normalized, word)
            for word in ("lo", "la", "eso", "ahi", "alli")
        )
        target_required_actions = {
            "approach",
            "find",
            "go",
            "inspect",
            "push",
            "hold",
            "carry",
            "press",
            "avoid",
            "follow",
        }
        missing_required_target = action_intent in target_required_actions
        return (
            has_reference
            or has_generic_task
            or has_action_without_target
            or missing_required_target
        )

    def _is_other_reference_request(self, normalized: str) -> bool:
        compact = re.sub(r"[^\w\s]", " ", normalized)
        compact = re.sub(r"\s+", " ", compact).strip()
        return compact in {
            "otra",
            "la otra",
            "el otro",
            "no la otra",
            "no el otro",
            "no esa la otra",
            "no ese el otro",
        }

    def _detect_object_class(self, normalized: str) -> str | None:
        for object_class, aliases in self._OBJECT_ALIASES.items():
            if any(
                re.search(rf"\b{re.escape(alias)}s?\b", normalized) for alias in aliases
            ):
                return object_class
        if any(word in normalized for word in ("objeto", "cosa", "elemento")):
            return "unknown"
        return None

    def _detect_contingency(self, normalized: str) -> str | None:
        contingencies = self.graph.get("contingencies")
        if not isinstance(contingencies, dict):
            return None
        for contingency_id, profile in contingencies.items():
            if not isinstance(profile, dict):
                continue
            triggers = profile.get("trigger_examples", [])
            if not isinstance(triggers, list):
                continue
            for trigger in triggers:
                if self._contains_phrase(normalized, self._normalize(str(trigger))):
                    return str(contingency_id)
        return None

    def _detect_action_intent(self, normalized: str) -> str | None:
        if any(word in normalized for word in ("empuja", "empujar", "desplaza")):
            return "push"
        if any(word in normalized for word in ("patea", "patear", "chuta", "golpea")):
            return "kick"
        if any(
            word in normalized
            for word in ("sujeta", "sujetar", "agarra", "coge", "recoge")
        ):
            return "hold"
        if any(word in normalized for word in ("trae", "traer", "lleva", "llevar")):
            return "carry"
        if any(
            word in normalized for word in ("foto", "fotografia", "captura", "imagen")
        ):
            return "photo"
        if any(
            word in normalized
            for word in (
                "ensename",
                "ensena",
                "muestrame",
                "muestra",
                "visualiza",
                "ensenamelo",
                "muestramelo",
            )
        ):
            return "photo"
        if any(
            word in normalized
            for word in ("inspecciona", "inspeccionar", "mira", "revisa", "examina")
        ):
            return "inspect"
        if any(
            word in normalized
            for word in ("evita", "evitar", "rodea", "rodear", "esquiva")
        ):
            return "avoid"
        if any(
            word in normalized for word in ("sigue", "seguir", "acompaname", "acompaña")
        ):
            return "follow"
        if any(
            word in normalized for word in ("saluda", "saludar", "habla", "conversa")
        ):
            return "converse"
        if any(
            word in normalized
            for word in (
                "acercate",
                "aproximate",
                "aproxima",
                "cerca de",
                "junto a",
                "al lado de",
                "ponte cerca",
                "ponte junto",
                "ve junto",
            )
        ):
            return "approach"
        if any(word in normalized for word in ("busca", "encuentra", "localiza")):
            return "find"
        if any(
            self._contains_phrase(normalized, word)
            for word in ("ve a", "vete a", "ir a", "navega")
        ):
            return "go"
        if any(word in normalized for word in ("pulsa", "pulsar", "toca", "presiona")):
            return "press"
        return None

    @staticmethod
    def _canonical_affordance_for_object(
        object_class: str, action_intent: str
    ) -> str | None:
        if action_intent in {"approach", "find", "go"}:
            destination_affordances = {
                "charging_station": "go_to_charging_station",
                "inspection_zone": "go_to_pose",
                "marker": "approach_marker",
                "safe_zone": "return_home",
            }
            return destination_affordances.get(object_class, "approach_object")
        if action_intent == "inspect":
            inspection_affordances = {
                "charging_station": "inspect_zone",
                "inspection_zone": "inspect_zone",
                "marker": "inspect_marker",
                "safe_zone": "take_snapshot",
                "unknown": "inspect_without_contact",
            }
            return inspection_affordances.get(object_class, "inspect_object")
        return {
            "avoid": "avoid_if_nav2_validated",
            "converse": "conversation",
            "hold": "grasp_object",
            "kick": "push_object",
            "photo": "take_snapshot",
            "press": "press_button",
            "push": "push_object",
        }.get(action_intent)

    def _is_action_blocked_for_object(
        self,
        object_class: str,
        action_intent: str,
        allowed_actions: list[str],
        blocked_actions: list[str],
    ) -> bool:
        canonical_affordance = self._canonical_affordance_for_object(
            object_class, action_intent
        )
        if canonical_affordance is None or canonical_affordance not in set(
            allowed_actions
        ):
            return True
        return action_intent in set(blocked_actions)

    def _is_confirmation_request(self, normalized: str) -> bool:
        return any(
            self._contains_phrase(normalized, phrase)
            for phrase in (
                "confirmo",
                "si",
                "si confirma",
                "vale",
                "dale",
                "ok",
                "okay",
                "de acuerdo",
                "adelante",
                "ejecuta",
                "puedes hacerlo",
                "hazlo",
            )
        )

    def _is_cancel_request(self, normalized: str) -> bool:
        if self._is_stop_request(normalized):
            return False
        if normalized in {"no", "mejor no", "no gracias"}:
            return True
        return any(
            self._contains_phrase(normalized, phrase)
            for phrase in (
                "cancela",
                "cancelar",
                "cancelalo",
                "cancelala",
                "olvida",
                "dejalo",
                "dejalo estar",
                "no hagas nada",
                "descarta",
                "descartalo",
                "descartala",
            )
        )

    def _is_repeat_request(self, normalized: str) -> bool:
        return normalized in {
            "repite",
            "repetir",
            "otra vez",
            "ultima orden",
            "la ultima orden",
            "repite la ultima orden",
            "recupera la ultima orden",
        }

    def _is_guided_continue_short_request(
        self, normalized: str, session: DialogueSession
    ) -> bool:
        if not session.guided_route_id:
            return False
        if session.graph_node != "object_affordance_menu":
            return False
        return normalized in {
            "continua",
            "continuar",
            "sigue",
            "siguiente",
            "vamos",
            "vamos al siguiente",
        }

    def _is_contextless_continue_request(
        self, normalized: str, session: DialogueSession
    ) -> bool:
        if session.guided_route_id and session.graph_node == "object_affordance_menu":
            return False
        return normalized in {
            "continua",
            "continuar",
            "sigue",
            "siguiente",
            "vamos",
            "vamos al siguiente",
        }

    def _is_directionless_turn_request(self, normalized: str) -> bool:
        requests_turn = bool(
            re.search(r"\b(?:gira|girar|giro|rota|rotar)\b", normalized)
        )
        has_direction = any(
            self._contains_phrase(normalized, direction)
            for direction in ("izquierda", "derecha")
        )
        return requests_turn and not has_direction

    def _is_stop_request(self, normalized: str) -> bool:
        return any(
            self._contains_phrase(normalized, phrase)
            for phrase in (
                "stop",
                "para",
                "parar",
                "detente",
                "quieto",
                "aborta",
                "interrumpe",
                "no te muevas",
                "no sigas",
                "para ahora",
                "para ya",
                "detente ahora",
                "interrumpe la orden",
                "interrumpe la tarea",
                "aborta la orden",
                "aborta la tarea",
            )
        )

    def _is_abort_to_safe_zone_request(self, normalized: str) -> bool:
        return bool(
            re.search(
                r"\b(?:aborta|cancela|deten|para|interrumpe)\w*\b"
                r".{0,48}\b(?:vuelve|regresa|retirate|zona segura)\b",
                normalized,
            )
            and self._contains_phrase(normalized, "zona segura")
        )

    def _is_greeting_request(self, normalized: str) -> bool:
        return any(
            self._contains_phrase(normalized, phrase)
            for phrase in (
                "hola",
                "buenas",
                "buenos dias",
                "buenas tardes",
                "quien eres",
                "presentate",
            )
        )

    def _is_recommendation_request(self, normalized: str) -> bool:
        return any(
            self._contains_phrase(normalized, phrase)
            for phrase in (
                "recomiendame",
                "recomienda",
                "que hago",
                "que tarea hago",
                "dame una tarea",
                "sugiere una tarea",
                "que me recomiendas",
                "sugiereme",
                "dame ideas",
                "guiame",
                "por donde empiezo",
                "por donde empezar",
                "ayudame a empezar",
                "no se que pedir",
                "no se que hacer",
                "que puedo pedirte",
            )
        )

    def _is_demo_start_request(self, normalized: str) -> bool:
        return any(
            self._contains_phrase(normalized, phrase)
            for phrase in (
                "quiero probar la demo",
                "quiero hacer una demo",
                "quiero ver una demo",
                "probar la demo",
                "hacer una demo",
                "hazme una demo",
                "ensename una demo",
                "guiame por la demo",
                "guia la demo",
                "modo demo",
                "arranca la demo",
                "arrancar la demo",
                "empezamos",
                "vamos a empezar",
                "primer paso",
                "que hago primero",
                "por donde empiezo la simulacion",
                "por donde empezamos",
            )
        )

    def _is_safe_alternative_request(self, normalized: str) -> bool:
        return any(
            self._contains_phrase(normalized, phrase)
            for phrase in (
                "alternativas seguras",
                "opciones seguras",
                "que alternativas",
                "que puedo hacer ahora",
                "que opciones tengo",
                "dame alternativas",
                "safe alternatives",
            )
        )

    def _is_contextual_affordance_request(
        self, normalized: str, session: DialogueSession
    ) -> bool:
        if not session.target_object:
            return False
        return any(
            self._contains_phrase(normalized, phrase)
            for phrase in (
                "que puedes hacer con eso",
                "que puedes hacer con este",
                "que puedes hacer con esta",
                "que se puede hacer con eso",
                "que hago con eso",
                "que hago ahora con eso",
                "opciones con eso",
                "alternativas con eso",
            )
        )

    def _is_explicit_object_affordance_request(self, normalized: str) -> bool:
        return any(
            self._contains_phrase(normalized, phrase)
            for phrase in (
                "que puedes hacer con",
                "que puedo hacer con",
                "que se puede hacer con",
                "que hago con",
                "que opciones hay para",
                "opciones para",
                "opciones con",
                "alternativas para",
                "alternativas con",
                "acciones permitidas para",
                "acciones permitidas con",
                "capacidades para",
                "ayuda con",
                "ayudame con",
            )
        )

    def _is_permission_grant(self, normalized: str) -> bool:
        return any(
            phrase in normalized
            for phrase in (
                "tiene permiso",
                "con permiso",
                "da permiso",
                "ha dado permiso",
                "persona acepta",
                "persona ha aceptado",
                "puedes sacar foto",
                "puedes hacer la foto",
                "autoriza la foto",
            )
        )

    def _is_capability_request(self, normalized: str) -> bool:
        return any(
            self._contains_phrase(normalized, phrase)
            for phrase in (
                "ayuda",
                "ayudame",
                "que puedes hacer",
                "que tareas",
                "capacidades",
                "tus capacidades",
                "opciones tienes",
                "dime tus opciones",
                "tus opciones",
                "opciones",
                "acciones permitidas",
                "catalogo",
                "que sabes hacer",
                "que puedo decir",
                "que puedo decirte",
                "que te puedo pedir",
                "que puedo pedirte",
                "que hago ahora",
                "que puedo hacer ahora",
                "que opciones tengo",
                "no se que hacer",
                "no se por donde empezar",
                "por donde empiezo",
                "como te uso",
                "como funciona esto",
            )
        )

    def _is_status_request(self, normalized: str) -> bool:
        return any(
            self._contains_phrase(normalized, phrase)
            for phrase in (
                "estado",
                "status",
                "diagnostico",
                "que esta pasando",
                "que estas haciendo",
                "que haces ahora",
                "como estas",
                "informe",
            )
        )

    def _is_inventory_request(self, normalized: str) -> bool:
        return any(
            self._contains_phrase(normalized, phrase)
            for phrase in (
                "que ves",
                "que objetos ves",
                "que hay delante",
                "que hay enfrente",
                "que hay ahi",
                "mira que hay",
                "que has encontrado",
                "que has detectado",
                "dime que ves",
                "dime que objetos hay",
                "que objetos tienes localizados",
                "dime el inventario",
                "mira alrededor",
                "echa un vistazo",
                "echa 1 vistazo",
                "mira por la sala",
                "lista objetos",
                "inventario",
            )
        )

    def _is_explicit_scan_request(self, normalized: str) -> bool:
        return any(
            self._contains_phrase(normalized, phrase)
            for phrase in (
                "haz un escaneo",
                "inicia el escaneo",
                "haz un barrido",
                "barrido 360",
                "mira toda la sala",
                "mira toda la habitacion",
                "revisa que hay en la sala",
                "escanea la habitacion",
                "escanea el laboratorio",
            )
        )

    def _is_new_session_request(self, normalized: str) -> bool:
        return any(
            phrase in normalized
            for phrase in (
                "nueva tarea",
                "empezar de nuevo",
                "reinicia conversacion",
            )
        )

    def _extract_marker_id(self, normalized: str) -> int | None:
        match = re.search(r"(?:aruco|marcador|etiqueta)\s*(?:id)?\s*(\d+)", normalized)
        return int(match.group(1)) if match else None

    def _describe_object(self, object_label: str, normalized: str) -> str:
        color = self._extract_color(normalized)
        return f"{object_label} {color}" if color else object_label

    def _extract_color(self, normalized: str) -> str | None:
        for color in self._COLOR_WORDS:
            if self._contains_phrase(normalized, color):
                return color
        return None

    def _contains_phrase(self, normalized: str, phrase: str) -> bool:
        return bool(re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", normalized))

    def _normalize(self, text: str) -> str:
        lowered = text.strip().lower()
        without_accents = "".join(
            char
            for char in unicodedata.normalize("NFD", lowered)
            if unicodedata.category(char) != "Mn"
        )
        return re.sub(r"\s+", " ", without_accents)

    def _dump_model(self, model: Any) -> dict[str, Any]:
        if hasattr(model, "model_dump"):
            return model.model_dump()
        if hasattr(model, "dict"):
            return model.dict()
        return dict(model)

    def _value(self, value: Any) -> str | None:
        if value is None:
            return None
        if hasattr(value, "value"):
            return str(value.value)
        return str(value)


def new_session_id() -> str:
    return f"dlg-{uuid.uuid4().hex[:12]}"
