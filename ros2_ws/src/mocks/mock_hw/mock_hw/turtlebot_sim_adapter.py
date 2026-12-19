from __future__ import annotations

import json
import math
import os
import re
import time
from collections.abc import Mapping
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

try:
    import rclpy
    from geometry_msgs.msg import Point, PoseStamped, Twist
    from gazebo_msgs.srv import GetEntityState, SetEntityState
    from go2_d1_interfaces.msg import (
        ExecutionResult,
        HighLevelCommand as HighLevelCommandMsg,
    )
    from nav2_msgs.action import NavigateToPose
    from nav_msgs.msg import Odometry, Path as NavPath
    from rclpy.action import ActionClient
    from rclpy.node import Node
    from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
    from sensor_msgs.msg import Image, JointState
    from std_msgs.msg import String
    from visualization_msgs.msg import Marker, MarkerArray
except ImportError as exc:  # pragma: no cover - ROS integration only
    rclpy = None
    Node = object  # type: ignore[assignment]
    NavigateToPose = object  # type: ignore[assignment,misc]

    class _FallbackVector3:
        def __init__(self) -> None:
            self.x = 0.0
            self.y = 0.0
            self.z = 0.0

    class _FallbackTwist:
        def __init__(self) -> None:
            self.linear = _FallbackVector3()
            self.angular = _FallbackVector3()

    class _FallbackString:
        def __init__(self, *, data: str = "") -> None:
            self.data = data

    # Pure runtime tests instantiate the adapter without sourcing ROS.  Keep
    # the two message types used by lifecycle cleanup available in that mode.
    Twist = _FallbackTwist  # type: ignore[assignment,misc]
    String = _FallbackString  # type: ignore[assignment,misc]
    _ROS_IMPORT_ERROR = exc
else:
    _ROS_IMPORT_ERROR = None

from .sim_catalog import (
    GEOFENCE_BOUNDS,
    GEOFENCE_POLYGON,
    INTERACTABLE_OBJECTS,
    MARKER_GOALS,
    ROUTES,
    SAFE_ZONE_FALLBACKS,
    SCENARIOS,
    SEMANTIC_OBSTACLES,
    STATIONS,
    next_recovery_goal,
    point_inside_geofence,
    scenario_visual_catalog,
)
from .action_state import (
    ACTION_STATE_TOPIC,
    BUSY_PHASES,
    action_state_payload,
    normalize_action_phase,
    phase_releases_runtime,
    utc_now_iso,
)
from .environment_discovery import (
    catalog_allows_interaction,
    discovery_inventory_for_scenario,
    invalidated_discovery_inventory_for_scenario,
)
from .simulation_interaction import (
    INTERACTION_REACH_TOLERANCE_M,
    OBJECT_NAV_STAND_OFF_M,
    interaction_duration_s,
    interaction_navigation_stand_off_m,
    interaction_reach_m,
    object_approach_candidates,
    simulation_contact_approach,
    simulation_interaction_frame,
    translation_path_has_clearance,
)


ORBITAL_IMAGE_HEALTH_TTL_S = 2.5
SIM_PERCEPTION_HEARTBEAT_PERIOD_S = 1.0
D1_GAZEBO_MODEL_NAME = (
    os.environ.get("TFG_SIM_GAZEBO_MODEL_NAME", "tfg_go2_d1_visual").strip()
    or "tfg_go2_d1_visual"
)
D1_GAZEBO_COMMAND_TOPIC = "/tfg/sim_demo/d1_mock/joint_states"
D1_MOCK_JOINT_NAMES = (
    "d1_mock_shoulder_pan",
    "d1_mock_shoulder_lift",
    "d1_mock_elbow",
    "d1_mock_wrist",
    "d1_mock_gripper_left",
    "d1_mock_gripper_right",
)
GAZEBO_EFFECT_MIN_M = {
    "push_object": 0.08,
    "press_button": 0.02,
    "grasp_object": 0.08,
    "release_object": 0.08,
}
GAZEBO_EFFECT_STABLE_CONFIRMATIONS = 2
GAZEBO_EFFECT_CONFIRMATION_TIMEOUT_S = 2.0
GAZEBO_READBACK_POSE_TOLERANCE_M = 0.035
FORCED_HOME_RECOVERY_TIMEOUT_S = 60.0
# The final approach validates the strict reach before an interaction starts.
# Keep a separate hold hysteresis so residual odometry drift after braking does
# not invalidate that already-proven contact; a real withdrawal still fails.
INTERACTION_CONTACT_HOLD_HYSTERESIS_M = 0.06


def resolve_sim_snapshot_root(
    environ: Mapping[str, str] | None = None,
    *,
    home: Path | None = None,
) -> Path:
    """Resolve a writable host path without assuming the Docker /workspace mount."""

    values = os.environ if environ is None else environ
    configured = str(values.get("TFG_SIM_SNAPSHOT_DIR") or "").strip()
    if configured:
        return Path(configured).expanduser().resolve()
    repo_root = str(values.get("TFG_REPO_ROOT") or "").strip()
    if repo_root:
        return (Path(repo_root).expanduser() / "var" / "sim_snapshots").resolve()
    return (
        (home or Path.home()) / ".local" / "state" / "tfg" / "sim_snapshots"
    ).resolve()


def simulation_perception_health_payload(
    *,
    updated_at: str,
    scenario: str,
    orbital_image_age_s: float | None,
    detection_count: int,
) -> dict[str, object]:
    """Build honest simulation health from the external orbital camera."""

    camera_fresh = (
        orbital_image_age_s is not None
        and math.isfinite(orbital_image_age_s)
        and 0.0 <= orbital_image_age_s <= ORBITAL_IMAGE_HEALTH_TTL_S
    )
    reasons = (
        [] if camera_fresh else ["La camara orbital no entrega un frame reciente."]
    )
    return {
        "schema": "tfg.perception.health.v1",
        "updated_at": updated_at,
        "profile": "SIMULATION",
        "state": "ready" if camera_fresh else "unavailable",
        "motion_target_ready": camera_fresh,
        "perception_not_ready": not camera_fresh,
        "reasons": reasons,
        "source": "simulated_orbital_camera_ground_truth",
        "scenario": scenario,
        "detection_count": max(0, int(detection_count)),
        "camera": {
            "primary": "external_orbital",
            "robot_camera_role": "auxiliary",
            "base_rotation_required": False,
            "frame_age_seconds": (
                round(float(orbital_image_age_s), 3)
                if orbital_image_age_s is not None
                and math.isfinite(orbital_image_age_s)
                else None
            ),
            "fresh": camera_fresh,
        },
    }


def _safe_loads(payload: str) -> dict[str, object]:
    if not payload:
        return {}
    try:
        value = json.loads(payload)
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}


def command_payload_from_execution_result(payload: str) -> dict[str, object]:
    execution = _safe_loads(payload)
    action = str(execution.get("action") or "").strip()
    target = str(execution.get("target") or "").strip()
    parameters = execution.get("parameters")
    if not action or not target:
        return {}
    if not isinstance(parameters, dict):
        parameters = {}
    return {
        "source": "execution_result_fallback",
        "raw_text": action,
        "normalized_text": action,
        "action": action,
        "target": target,
        "parameters_json": json.dumps(parameters, ensure_ascii=False, sort_keys=True),
        "confidence": 1.0,
        "requires_confirmation": False,
    }


def _yaw_to_quaternion(yaw_deg: float) -> tuple[float, float, float, float]:
    yaw_rad = math.radians(yaw_deg)
    return (0.0, 0.0, math.sin(yaw_rad / 2.0), math.cos(yaw_rad / 2.0))


def _quaternion_to_yaw(x: float, y: float, z: float, w: float) -> float:
    return math.atan2(2.0 * (w * z + x * y), 1.0 - 2.0 * (y * y + z * z))


RVIZ_LABEL_STYLES: dict[str, dict[str, object]] = {
    "station": {
        "z": 1.22,
        "scale": 0.115,
        "max_chars": 7,
        "color": (0.96, 0.98, 1.0),
    },
    "object": {
        "z": 0.78,
        "scale": 0.095,
        "max_chars": 6,
        "color": (1.0, 0.98, 0.9),
    },
    "obstacle": {
        "z": 0.52,
        "scale": 0.07,
        "max_chars": 8,
        "color": (0.88, 0.9, 0.88),
    },
}


def _compact_label(value: object, *, max_lines: int = 2, max_chars: int = 8) -> str:
    lines = [line.strip() for line in str(value).replace("|", "\n").splitlines()]
    compact: list[str] = []
    for line in lines:
        if not line:
            continue
        compact.append(line[:max_chars])
        if len(compact) == max_lines:
            break
    return "\n".join(compact) or "?"


# Mensajes de finalizacion ricos por accion (sustituyen las frases sosas y repetidas):
# cada uno informa de lo hecho y sugiere que mas se puede hacer. La voz de finalizacion
# (control.js) y el timeline de la UI los muestran. Test antidrift en
# tests/test_dialogue_completion_messages.py exige linea para cada accion ejecutable.
ACTION_COMPLETION: dict[str, tuple[str, list[str]]] = {
    "move_forward": (
        "He terminado de avanzar y estoy detenido. Puedo seguir, girar o volver "
        "a la zona segura.",
        ["report_status", "ask_goal"],
    ),
    "move_backward": (
        "He terminado de retroceder y estoy detenido. Puedo seguir, girar o "
        "esperar otra indicacion.",
        ["report_status", "ask_goal"],
    ),
    "turn_left": (
        "He terminado el giro a la izquierda. Ya estoy orientado para "
        "la siguiente tarea.",
        ["report_status", "ask_goal"],
    ),
    "turn_right": (
        "He terminado el giro a la derecha. Ya estoy orientado para "
        "la siguiente tarea.",
        ["report_status", "ask_goal"],
    ),
    "go_to_pose": (
        "He llegado al destino solicitado. Puedo hacer una foto, "
        "mirar que hay cerca o ir a otro punto.",
        ["take_snapshot", "report_status", "return_home"],
    ),
    "return_home": (
        "He regresado a la zona segura y estoy detenido. Puedo contarte que veo "
        "o esperar una nueva tarea.",
        ["report_status", "ask_goal"],
    ),
    "go_to_charging_station": (
        "He llegado a la estacion de carga. Puedo hacer una foto, mirar a mi "
        "alrededor o volver a la zona segura.",
        ["take_snapshot", "report_status", "return_home"],
    ),
    "approach_marker": (
        "He alcanzado la distancia de observacion del marcador. Puedo leerlo, "
        "fotografiarlo o continuar hacia otro objetivo.",
        ["take_snapshot", "report_status", "return_home"],
    ),
    "find_visual_target": (
        "He alcanzado un buen punto para observar el objeto. Puedo "
        "registrar una imagen o continuar.",
        ["take_snapshot", "report_status", "return_home"],
    ),
    "patrol_route": (
        "Patrulla completada y robot detenido. Puedo generar un resumen, volver "
        "a zona segura o iniciar otra tarea.",
        ["report_status", "return_home", "ask_goal"],
    ),
    "patrol_hazardous_zones": (
        "He terminado la ronda de zonas de riesgo y estoy detenido. Puedo "
        "contarte que puntos he visitado o volver a la zona segura.",
        ["report_status", "return_home", "ask_goal"],
    ),
    "explore_environment": (
        "He terminado de explorar y ya conozco los objetos del entorno. Puedo "
        "contarte que he visto, hacer una foto o volver a la zona segura.",
        ["report_status", "take_snapshot", "return_home", "ask_goal"],
    ),
    "take_snapshot": (
        "Foto tomada y guardada. Si quieres, inspecciono la zona, "
        "me acerco a un objeto o sigo con otra tarea.",
        ["report_status", "ask_goal"],
    ),
    "inspect_marker": (
        "He inspeccionado el marcador y guardado el resultado. Puedo hacer otra "
        "foto, continuar el recorrido o volver a la zona segura.",
        ["take_snapshot", "report_status", "continue_guided_route"],
    ),
    "arm_ready": (
        "Brazo desplegado y listo para manipular. Puedo coger la botella, pulsar "
        "el boton o, al terminar, replegarlo.",
        ["report_status", "ask_goal"],
    ),
    "arm_stow": (
        "Brazo replegado y asegurado. Listo para navegar o empezar otra tarea.",
        ["report_status", "ask_goal"],
    ),
    "gripper_open": (
        "Pinza abierta. Puedo acercarme a un objeto y cogerlo, o cerrarla cuando "
        "quieras.",
        ["report_status"],
    ),
    "release_object": (
        "He dejado el objeto con cuidado en esta posicion y la pinza queda abierta.",
        ["report_status", "ask_goal"],
    ),
    "drop_object": (
        "He bajado y soltado el objeto en esta posicion. Ya puedo continuar.",
        ["report_status", "ask_goal"],
    ),
    "leave_object": (
        "He dejado el objeto aqui y conservo su nueva posicion para la siguiente tarea.",
        ["report_status", "ask_goal"],
    ),
    "gripper_close": (
        "Pinza cerrada con firmeza suave. Si sujetaba algo lo mantengo; abro la "
        "pinza para soltarlo.",
        ["report_status"],
    ),
    "push_object": (
        "He dado un empuje suave al objeto y he quedado detenido. Puedo hacer "
        "una foto, acercarme a otro objeto o seguir con una tarea distinta.",
        ["report_status", "ask_goal"],
    ),
    "grasp_object": (
        "He cogido el objeto con cuidado y lo mantengo sujeto. Puedo abrir la "
        "pinza para soltarlo, inspeccionarlo o continuar.",
        ["report_status", "ask_goal"],
    ),
    "press_button": (
        "He pulsado una vez el boton indicado. Puedo comprobar el entorno, "
        "repetir la accion o continuar con otra tarea.",
        ["report_status", "ask_goal"],
    ),
}


GUIDED_ROUTE_PUBLIC: dict[str, dict[str, str]] = {
    "guided_objects": {
        "label": "recorrido guiado de objetos",
        "start": (
            "Inicio el recorrido guiado de objetos con cuatro paradas. "
            "En cada una me detendre y te preguntare que quieres hacer."
        ),
        "completion": (
            "Recorrido guiado de objetos completado. Hemos probado navegacion, "
            "recogida, empuje suave, fotografia y pulsado. Estoy detenido; "
            "puedo contarte lo que hemos encontrado o empezar otra tarea."
        ),
    },
    "guided_capabilities": {
        "label": "recorrido guiado de capacidades",
        "start": (
            "Inicio el recorrido guiado de capacidades. Visitare la estacion 23, "
            "el objetivo visual, la zona de carga y terminare en zona segura."
        ),
        "completion": (
            "Recorrido guiado de capacidades completado en zona segura. Hemos "
            "probado navegacion, observacion, fotografia y regreso controlado. "
            "Estoy listo para otra orden."
        ),
    },
}


def _public_token(value: object, fallback: str) -> str:
    raw = str(value or "").strip().lower()
    if not raw:
        return fallback
    raw = re.sub(r"^discovery_", "", raw)
    raw = re.sub(r"_\d+$", "", raw)
    fixed = {
        "safe_zone": "la zona segura",
        "inspection_zone": "la zona de inspeccion",
        "inspection_station": "la zona de inspeccion",
        "pickup_station": "el punto de recogida",
        "charging_station": "la estacion de carga",
        "hazard_dump": "la zona de vertido",
        "obstacle_labyrinth": "el laberinto",
        "checkpoint_32": "el punto 32",
        "yellow_target": "el objetivo amarillo",
        "exploration": "la exploracion",
        "orbital_refresh": "la revision del entorno",
        "hazardous": "la ronda de zonas de riesgo",
        "inspection": "la ruta de inspeccion",
        "pickup": "el punto de recogida",
        "charging": "la estacion de carga",
        "safe": "la zona segura",
        "hazard": "la zona de vertido",
        "obstacle_course": "el laberinto",
        "known_checkpoint": "el punto 32",
        "visual_target": "el objetivo amarillo",
    }
    if raw in fixed:
        return fixed[raw]
    tokens = raw.split("_")
    object_names = {
        "ball": ("la pelota", "f"),
        "bottle": ("la botella", "f"),
        "box": ("la caja", "f"),
        "button": ("el boton", "m"),
        "cup": ("la taza", "f"),
        "chair": ("la silla", "f"),
        "person": ("la persona", "f"),
        "cone": ("el cono", "m"),
        "backpack": ("la mochila", "f"),
    }
    colors = {
        "orange": ("naranja", "naranja"),
        "blue": ("azul", "azul"),
        "green": ("verde", "verde"),
        "red": ("rojo", "roja"),
        "gray": ("gris", "gris"),
    }
    for token, (object_name, gender) in object_names.items():
        if token not in tokens:
            continue
        color = next((colors[item] for item in tokens if item in colors), None)
        if color is None:
            return object_name
        return f"{object_name} {color[1] if gender == 'f' else color[0]}"
    return raw.replace("_", " ")


def _visual_target_completion_message(value: object) -> str:
    raw = str(value or "").strip().lower()
    target = _public_token(value, "el objetivo")
    if "ball" in raw or "pelota" in raw or "balon" in raw:
        options = "Puedo hacerle una foto, inspeccionarla o darle un empuje suave."
    elif "bottle" in raw or "botella" in raw:
        options = "Puedo hacerle una foto, inspeccionarla o cogerla."
    elif "button" in raw or "boton" in raw:
        options = "Puedo hacerle una foto, inspeccionarlo o pulsarlo."
    elif "box" in raw or "caja" in raw:
        options = "Puedo hacerle una foto o inspeccionarla."
    else:
        options = "Puedo hacerle una foto, revisarlo o buscar otro objetivo."
    return f"He encontrado {target} y estoy cerca. {options}"


def _snapshot_requests_object(parameters: Mapping[str, object]) -> bool:
    if any(
        str(parameters.get(key) or "").strip()
        for key in ("object_id", "object_class", "color")
    ):
        return True
    target = str(parameters.get("target_name") or "").strip().lower()
    if not target:
        return False
    camera_only_tokens = {
        "camara",
        "camera",
        "externa",
        "external",
        "orbital",
        "realsense",
        "frontal",
        "front",
        "delantera",
        "imagen",
        "foto",
        "fotografia",
        "con",
    }
    return not set(target.split()) <= camera_only_tokens


def _acceptance_float(value: object, fallback: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return fallback


def action_acceptance_message(action: str, parameters: dict[str, object]) -> str:
    """Return a deterministic, user-facing acknowledgement for action_state."""

    target = _public_token(
        parameters.get("location_name")
        or parameters.get("target_name")
        or parameters.get("marker_id"),
        "el objetivo indicado",
    )
    route_name = str(parameters.get("route_name") or "guided_objects")
    route = GUIDED_ROUTE_PUBLIC.get(route_name, {})
    distance = abs(_acceptance_float(parameters.get("distance_m"), 0.5))
    degrees = abs(_acceptance_float(parameters.get("degrees"), 90.0))
    messages = {
        "move_forward": (
            f"Entendido. Avanzo {distance:.2f} metros y te aviso cuando termine."
        ),
        "move_backward": (
            f"Entendido. Retrocedo {distance:.2f} metros y te aviso cuando termine."
        ),
        "turn_left": f"Giro {degrees:.0f} grados a la izquierda y te aviso al terminar.",
        "turn_right": f"Giro {degrees:.0f} grados a la derecha y te aviso al terminar.",
        "go_to_pose": f"Voy hacia {target} y te aviso cuando llegue.",
        "return_home": "Regreso a la zona segura y te aviso cuando llegue.",
        "go_to_charging_station": (
            "Voy a la estacion de carga y te aviso cuando llegue."
        ),
        "approach_marker": (
            f"Me acerco al marcador {target} y mantendre distancia de observacion."
        ),
        "inspect_marker": (
            f"Inspecciono el marcador {target}; registrare el resultado antes de continuar."
        ),
        "find_visual_target": f"Busco {target} y me acerco para observarlo bien.",
        "patrol_route": (
            f"Inicio la patrulla {target}; recorrere sus puntos en orden y quedare detenido."
        ),
        "patrol_hazardous_zones": (
            "Inicio la ronda de zonas de riesgo y te cuento lo que encuentre."
        ),
        "explore_environment": "Exploracion real iniciada con inventario orbital.",
        "guided_demo_route": str(
            route.get("start")
            or "Inicio el recorrido guiado y esperare tu decision en cada parada."
        ),
        "continue_guided_route": (
            "Continuo hacia la siguiente parada del recorrido; avisare al llegar."
        ),
        "push_object": f"Me acerco hasta {target} y le doy un empuje suave.",
        "grasp_object": (
            f"Me acerco hasta {target}, abro la pinza y lo cojo con cuidado."
        ),
        "press_button": (
            f"Me acerco hasta {target} y lo pulso una vez; te aviso al terminar."
        ),
        "release_object": "Bajo el objeto y lo suelto con cuidado en esta posicion.",
        "drop_object": "Bajo el objeto y lo dejo aqui con la pinza abierta.",
        "leave_object": "Dejo el objeto aqui y actualizo su posicion en el entorno.",
        "take_snapshot": "Voy a sacar la foto y te aviso cuando este guardada.",
        "arm_ready": "Despliego el brazo y te aviso cuando este preparado.",
        "arm_stow": "Repliego el brazo.",
        "gripper_open": "Abro la pinza con cuidado.",
        "gripper_close": "Cierro la pinza con suavidad.",
        "report_status": "Te cuento donde estoy y que estoy haciendo.",
        "status": "Te cuento donde estoy y que estoy haciendo.",
        "stop": "De acuerdo. Me detengo ahora.",
        "emergency_abort_to_safe_zone": (
            "Dejo lo que estaba haciendo y vuelvo a la zona segura."
        ),
    }
    return messages.get(
        action,
        "He recibido la peticion. Enseguida te digo si puedo hacerla.",
    )


def _goal_float(value: object, fallback: object) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return float(fallback)


def simulation_exploration_uses_orbital_refresh(
    parameters: Mapping[str, object],
) -> bool:
    mode = str(parameters.get("mode") or "navigation_tour").strip().lower()
    return parameters.get("presentation_tour") is False and mode in {
        "orbital_refresh",
        "external_orbital",
        "static_observation",
    }


class TurtleBotHriAdapter(Node):  # pragma: no cover - exercised in ROS sim
    """Adapts the hardware-facing HRI contract to the visible Go2/Nav2 simulator.

    The default visual shell is a Go2 with official Unitree geometry. Its locomotion
    remains the validated differential Gazebo/Nav2 substrate. Perception and the
    Z1-based D1 stand-in are simulation-only ROS, RViz and Gazebo evidence.
    """

    def __init__(self) -> None:
        super().__init__("turtlebot_hri_adapter")
        self.declare_parameter("cmd_vel_topic", "/cmd_vel")
        self.declare_parameter("nav_action_name", "navigate_to_pose")
        self.declare_parameter("linear_speed", 0.16)
        self.declare_parameter("angular_speed", 0.55)
        self.declare_parameter("max_linear_speed", 0.18)
        self.declare_parameter("max_angular_speed", 0.6)
        self.declare_parameter("geofence_margin_m", 0.08)
        self.declare_parameter("scenario", "lab_semantic")
        self.declare_parameter("nav_goal_timeout_s", 150.0)
        self.declare_parameter("nav_no_progress_timeout_s", 20.0)
        self.declare_parameter("interaction_navigation_timeout_s", 90.0)
        self.declare_parameter("nav_cancel_timeout_s", 5.0)
        self.declare_parameter("sim_contact_linear_speed", 0.09)
        self.declare_parameter("sim_contact_angular_speed", 0.35)
        self.declare_parameter("sim_contact_max_start_distance", 1.20)
        self.declare_parameter(
            "front_camera_source_topic",
            "/tfg/sim/go2_front/image_raw",
        )

        self.cmd_vel_topic = str(self.get_parameter("cmd_vel_topic").value)
        self.max_linear_speed = abs(float(self.get_parameter("max_linear_speed").value))
        self.max_angular_speed = abs(
            float(self.get_parameter("max_angular_speed").value)
        )
        self.geofence_margin_m = float(self.get_parameter("geofence_margin_m").value)
        self.scenario_name = str(self.get_parameter("scenario").value)
        self.nav_goal_timeout_s = max(
            30.0, float(self.get_parameter("nav_goal_timeout_s").value)
        )
        self.nav_no_progress_timeout_s = min(
            60.0,
            max(
                8.0,
                float(self.get_parameter("nav_no_progress_timeout_s").value),
            ),
        )
        self.interaction_navigation_timeout_s = min(
            120.0,
            max(
                30.0,
                float(self.get_parameter("interaction_navigation_timeout_s").value),
            ),
        )
        self.nav_cancel_timeout_s = max(
            0.5, float(self.get_parameter("nav_cancel_timeout_s").value)
        )
        # This adapter is simulation-only. A failed simulated navigation may
        # therefore run one bounded home recovery without weakening hardware
        # SafetySupervisor or TaskManager.
        self.auto_recover_home_on_failure = True
        self.cancel_navigation_emits_terminal_state = False
        self.sim_contact_linear_speed = min(
            0.12,
            max(
                0.04,
                abs(float(self.get_parameter("sim_contact_linear_speed").value)),
            ),
        )
        self.sim_contact_angular_speed = min(
            0.45,
            max(
                0.15,
                abs(float(self.get_parameter("sim_contact_angular_speed").value)),
            ),
        )
        self.sim_contact_max_start_distance = min(
            1.50,
            max(
                0.80,
                abs(float(self.get_parameter("sim_contact_max_start_distance").value)),
            ),
        )
        if self.scenario_name not in SCENARIOS:
            raise ValueError(
                f"Escenario no soportado: {self.scenario_name}. "
                f"Disponibles: {', '.join(sorted(SCENARIOS))}"
            )
        self.linear_speed = min(
            abs(float(self.get_parameter("linear_speed").value)), self.max_linear_speed
        )
        self.angular_speed = min(
            abs(float(self.get_parameter("angular_speed").value)),
            self.max_angular_speed,
        )

        self.last_command: HighLevelCommandMsg | None = None
        self.last_command_received_at = 0.0
        self.last_command_execution_at = 0.0
        self.pending_execution_result: ExecutionResult | None = None
        self.pending_execution_deadline = 0.0
        self.last_pose: tuple[float, float] | None = None
        self.current_pose: tuple[float, float] | None = None
        self.current_yaw: float | None = None
        self.motion_twist: Twist | None = None
        self.motion_kind: str | None = None
        self.motion_start_pose: tuple[float, float] | None = None
        self.motion_start_yaw: float | None = None
        self.motion_last_yaw: float | None = None
        self.motion_accumulated_rotation = 0.0
        self.motion_target = 0.0
        self.motion_timeout = 0.0
        self.trail = NavPath()
        # The trail uses odom and RViz transforms it to map; this avoids mixing
        # untransformed odometry samples into a map-framed Path.
        self.trail.header.frame_id = "odom"
        self.active_nav_goal: Any | None = None
        self.active_nav_goal_generation = 0
        self.active_nav_result_future: Any | None = None
        self.nav_generation = 0
        self.nav_cancel_pending = False
        self.nav_cancel_owner_generation = 0
        self.nav_cancel_source_generation = 0
        self.nav_request_pending = False
        self.nav_request_generation = 0
        self.deferred_nav_goal: dict[str, object] | None = None
        self.pending_task: dict[str, object] | None = None
        self.nav_queue: list[dict[str, object]] = []
        self.nav_dwell_until = 0.0
        self.nav_dwell_time_s = 0.0
        self.nav_route_name: str | None = None
        self.guided_route_active = False
        self.guided_route_id: str | None = None
        self.last_completed_guided_route_id: str | None = None
        self.guided_route_total = 0
        self.guided_route_index = -1
        self.guided_current_waypoint: dict[str, object] | None = None
        self.guided_transit_active = False
        self.guided_continue_pending = False
        self.nav_goal_deadline = 0.0
        self.nav_cancel_deadline = 0.0
        self.nav_progress_pose: tuple[float, float] | None = None
        self.nav_progress_yaw: float | None = None
        self.nav_progress_at = 0.0
        self.recovery_active = False
        self.recovery_fallbacks: list[dict[str, object]] = []
        self.recovery_action: str | None = None
        self.recovery_deadline = 0.0
        self.geofence_stop_engaged = False
        self.last_snapshot_camera: str | None = None
        self.snapshot_target_key: str | None = None
        self.latest_front_image: Image | None = None
        self.latest_front_image_received_at = 0.0
        self.latest_orbital_image: Image | None = None
        self.latest_orbital_image_received_at = 0.0
        self.perception_heartbeat_period_s = SIM_PERCEPTION_HEARTBEAT_PERIOD_S
        self.perception_heartbeat_deadline = 0.0
        self.snapshot_root = resolve_sim_snapshot_root()
        self.frame_sequence = 0
        self.action_sequence = 0
        self.active_action_id = "none"
        self.active_command_id = ""
        self.active_action_started_at = utc_now_iso()
        self.active_action = "none"
        self.active_target = "system"
        self.current_action_state = action_state_payload(
            action_id="none",
            action="none",
            target="system",
            phase="idle",
            message="Runtime HRI sin accion activa.",
            extra={"scenario": self.scenario_name},
        )
        self.arm_state = {
            "pose": "stowed",
            "gripper": "closed",
            "held_object": None,
        }
        self.vision_state = {
            "mode": "mock_ready",
            "detected_marker": None,
            "front_snapshots": 0,
            "external_snapshots": 0,
        }
        self.discovery_scan_complete = False
        self.pending_discovery_scan = False
        self.pending_orbital_refresh_deadline = 0.0
        self.discovery_inventory_revision: str | None = None
        self.status: dict[str, Any] = {
            "mode": "ready",
            "scenario": self.scenario_name,
            "last_action": None,
            "last_goal": None,
            "last_message": "Esperando orden HRI ejecutable.",
            "contract": {
                "base": "Go2 visual + locomocion diferencial Gazebo/Nav2",
                "vision": "mock ROS visible; sustituible por ArUco/camaras",
                "arm": "Z1 visual como proxy D1 solo en simulacion",
                "geofence": GEOFENCE_POLYGON,
                "velocity_clamp": {
                    "linear_mps": self.max_linear_speed,
                    "angular_radps": self.max_angular_speed,
                },
            },
        }
        self.stations = deepcopy(STATIONS)
        self.interactable_objects = deepcopy(INTERACTABLE_OBJECTS)
        self.marker_goals = deepcopy(MARKER_GOALS)
        self.routes = deepcopy(ROUTES)
        self.semantic_obstacles = deepcopy(SEMANTIC_OBSTACLES)
        (
            self.scenario_definition,
            self.visible_stations,
            self.visible_interactable_objects,
            self.visible_semantic_obstacles,
        ) = scenario_visual_catalog(self.scenario_name)
        self.object_runtime: dict[str, dict[str, object]] = {
            key: {
                "x_m": float(item["x_m"]),
                "y_m": float(item["y_m"]),
                "z_offset_m": 0.0,
                "yaw_deg": float(item.get("yaw_deg", 0.0)),
                "held": False,
                "interaction_state": "available",
            }
            for key, item in self.visible_interactable_objects.items()
        }
        self.interaction_animation: dict[str, object] | None = None
        self.interaction_generation = 0
        self.gazebo_update_sequence = 0
        self.interaction_approach: dict[str, object] | None = None
        self.button_depression_m = 0.0
        self.gazebo_entity_updates: dict[str, object] = {
            "service": "/tfg/sim/set_entity_state",
            "available": False,
            "last_target": None,
            "last_success": None,
            "last_message": "A la espera del servicio de estado de Gazebo.",
        }
        self.d1_gazebo_updates: dict[str, object] = {
            "topic": D1_GAZEBO_COMMAND_TOPIC,
            "controller": "tfg_d1_visual_pose_controller",
            "model": D1_GAZEBO_MODEL_NAME,
            "available": False,
            "last_success": None,
            "last_message": ("A la espera del controlador visual D1 de Gazebo."),
            "last_positions": None,
        }

        transient = QoSProfile(depth=1)
        transient.durability = DurabilityPolicy.TRANSIENT_LOCAL
        transient.reliability = ReliabilityPolicy.RELIABLE

        self.cmd_vel_pub = self.create_publisher(Twist, self.cmd_vel_topic, 10)
        self.status_pub = self.create_publisher(
            String, "/tfg/sim_demo/status", transient
        )
        self.action_state_pub = self.create_publisher(
            String, ACTION_STATE_TOPIC, transient
        )
        self.legacy_marker_pub = self.create_publisher(
            Marker, "/tfg/sim_demo/markers", transient
        )
        self.scene_pub = self.create_publisher(
            MarkerArray, "/tfg/sim_demo/scene", transient
        )
        self.discovery_pub = self.create_publisher(
            String, "/tfg/perception/detections", transient
        )
        self.perception_health_pub = self.create_publisher(
            String, "/tfg/perception/health", transient
        )
        self.arm_pub = self.create_publisher(
            MarkerArray, "/tfg/sim_demo/arm_mock", transient
        )
        self.d1_joint_pub = self.create_publisher(
            JointState, "/tfg/sim_demo/d1_mock/joint_states", 10
        )
        self.d1_robot_joint_pub = self.create_publisher(JointState, "/joint_states", 10)
        self.trail_pub = self.create_publisher(NavPath, "/tfg/sim_demo/trail", 10)
        self.front_image_pub = self.create_publisher(
            Image, "/tfg/sim_demo/front_camera/image_raw", 10
        )
        self.external_image_pub = self.create_publisher(
            Image, "/tfg/sim_demo/external_camera/image_raw", 10
        )
        self.snapshot_event_pub = self.create_publisher(
            String, "/tfg/sim_demo/snapshot_event", transient
        )
        self.nav_client = ActionClient(
            self, NavigateToPose, str(self.get_parameter("nav_action_name").value)
        )
        self.gazebo_state_client = self.create_client(
            SetEntityState, "/tfg/sim/set_entity_state"
        )
        self.gazebo_readback_client = self.create_client(
            GetEntityState, "/tfg/sim/get_entity_state"
        )

        self.create_subscription(
            HighLevelCommandMsg, "/hri/high_level_command", self._handle_command, 10
        )
        self.create_subscription(
            ExecutionResult, "/hri/execution_result", self._handle_result, 10
        )
        self.create_subscription(Odometry, "/odom", self._handle_odom, 10)
        self.create_subscription(
            Image,
            str(self.get_parameter("front_camera_source_topic").value),
            self._handle_front_image,
            10,
        )
        self.create_subscription(
            Image,
            "/tfg/sim/orbital/image_raw",
            self._handle_orbital_image,
            10,
        )
        # La cámara orbital cubre el laboratorio sin mover la base. En escenarios
        # conocidos y en lab_discovery publica el inventario visible al arrancar;
        # una exploración posterior refresca la observación, no impone un giro 360.
        self.discovery_scan_complete = True
        self._publish_orbital_perception()
        self.create_timer(0.1, self._tick_motion)
        self.create_timer(0.1, self._tick_interaction_approach)
        self.create_timer(0.2, self._tick_workflow)
        self.create_timer(0.5, self._publish_dynamic_outputs)
        self.orbital_perception_timer = self.create_timer(
            self.perception_heartbeat_period_s,
            self._publish_orbital_perception,
        )
        self.create_timer(1.0, self._publish_status)
        self.get_logger().info(
            "Adaptador HRI sim listo: "
            f"escenario={self.scenario_name}, Go2 visual sobre Nav2 diferencial, "
            "vision y brazo Z1/D1 de simulacion visibles en RViz/Gazebo."
        )

    def _begin_action(self, command: HighLevelCommandMsg) -> None:
        self.action_sequence += 1
        self.active_action_id = f"sim-{self.action_sequence:06d}"
        self.active_command_id = str(getattr(command, "command_id", "") or "")
        self.active_action_started_at = utc_now_iso()
        self.active_action = str(command.action or "unknown")
        self.active_target = str(command.target or "system")
        # Consultar el estado no cancela un repliegue que sigue físicamente en curso.
        if self.active_action not in {"status", "report_status"}:
            self.recovery_active = False
            self.recovery_fallbacks = []
            self.recovery_action = None

    def _prepare_action_identity(self, command: HighLevelCommandMsg) -> bool:
        """Keep the interrupted action identity while a soft stop settles it."""

        current_state = getattr(self, "current_action_state", {})
        phase = str(
            current_state.get("phase") if isinstance(current_state, dict) else "idle"
        )
        preempting_active_action = (
            command.action in {"stop", "cancel", "interrupt"} and phase in BUSY_PHASES
        )
        physical_workflow_active = (
            getattr(self, "interaction_approach", None) is not None
            or getattr(self, "interaction_animation", None) is not None
        )
        if not preempting_active_action and physical_workflow_active:
            interrupted_action = self.active_action
            self._publish_zero_twist()
            self.interaction_approach = None
            self.pending_task = None
            self._cancel_interaction_animation()
            self.status["last_message"] = (
                "La interaccion anterior queda cancelada antes de iniciar la nueva orden."
            )
            self._set_action_state(
                "canceled",
                self.status["last_message"],
                action=interrupted_action,
            )
        if not preempting_active_action:
            self._begin_action(command)
        return preempting_active_action

    def _begin_recovery_nav(
        self, fallbacks: list[dict[str, object]], *, action: str
    ) -> None:
        """Inicia una navegacion de repliegue a zona segura con puntos de reserva.

        Si Nav2 falla un punto, se prueba el siguiente (en _goal_result_callback);
        agotados, el robot para de forma segura. El abort/return NUNCA queda colgado.
        """
        self.recovery_fallbacks = list(fallbacks)
        self.recovery_active = True
        self.recovery_action = action
        self.recovery_deadline = time.monotonic() + FORCED_HOME_RECOVERY_TIMEOUT_S
        self._advance_recovery(6)

    def _clear_recovery(self) -> str:
        action = getattr(self, "recovery_action", None) or getattr(
            self, "active_action", "unknown"
        )
        self.recovery_active = False
        self.recovery_fallbacks = []
        self.recovery_action = None
        self.recovery_deadline = 0.0
        return action

    def _begin_forced_home_recovery(
        self,
        *,
        failed_action: str,
        reason: str,
        nav2_status: int | str,
    ) -> bool:
        """Clear a failed simulated workflow and start one bounded home recovery."""

        if not bool(getattr(self, "auto_recover_home_on_failure", False)):
            return False
        self._settle_terminal_runtime()
        self.status["mode"] = "forced_home_recovery"
        self.status["last_message"] = (
            f"{reason} Regreso a la zona segura y te aviso cuando llegue."
        )
        self._set_action_state(
            "preempting",
            self.status["last_message"],
            action=failed_action,
            nav2_status=nav2_status,
            suggested_next_actions=["stop", "report_status", "return_home"],
        )
        self._begin_recovery_nav(
            SAFE_ZONE_FALLBACKS,
            action=failed_action or "return_home",
        )
        self._publish_status()
        return True

    def _advance_recovery(self, status: int) -> None:
        goal, rest = next_recovery_goal(status, self.recovery_fallbacks)
        self.recovery_fallbacks = rest
        if goal is None:
            recovery_action = self._clear_recovery()
            self._publish_zero_twist()
            self.status["mode"] = "safe_stop"
            self.status["last_message"] = (
                "No hay ruta libre a zona segura ahora mismo: me quedo detenido y "
                "seguro. Puedes reintentar, pedir estado o moverme manualmente."
            )
            self._set_action_state(
                "canceled",
                self.status["last_message"],
                action=recovery_action,
                suggested_next_actions=["report_status", "return_home"],
            )
            self._publish_status()
            return
        self._send_nav_goal(deepcopy(goal))

    def _goal_label(self, goal: dict[str, object] | None) -> str | None:
        if not goal:
            return None
        for key in ("label", "short_label", "location_name", "zone_type", "marker_id"):
            value = goal.get(key)
            if value:
                return str(value).replace("\n", " ")
        x_m = goal.get("x_m")
        y_m = goal.get("y_m")
        if x_m is not None and y_m is not None:
            return f"x={float(x_m):.2f}, y={float(y_m):.2f}"
        return None

    def _settle_terminal_runtime(self) -> None:
        """Release every simulation workflow before exposing a terminal phase."""

        if bool(getattr(self, "_terminal_settle_in_progress", False)):
            return
        self._terminal_settle_in_progress = True
        try:
            active_goal = getattr(self, "active_nav_goal", None)
            self.nav_generation = int(getattr(self, "nav_generation", 0)) + 1
            if active_goal is not None:
                self._request_nav_cancel(
                    active_goal,
                    context="cierre terminal del runtime simulado",
                )
            self.active_nav_goal = None
            self.nav_request_pending = False
            self.nav_request_generation = 0
            self.deferred_nav_goal = None
            self.nav_goal_deadline = 0.0
            self.nav_progress_pose = None
            self.nav_progress_yaw = None
            self.nav_progress_at = 0.0
            # nav_generation is the cancellation fence. A late callback may be
            # consumed, but it cannot retain a lock or mutate the next action.
            self.nav_cancel_pending = False
            self.nav_cancel_deadline = 0.0

            self._publish_zero_twist()
            self.motion_twist = None
            self.motion_kind = None
            self.motion_start_pose = None
            self.motion_start_yaw = None
            self.motion_last_yaw = None
            self.motion_accumulated_rotation = 0.0
            self.motion_target = 0.0
            self.motion_timeout = 0.0

            self._clear_recovery()
            self.nav_queue = []
            self.pending_task = None
            self.pending_execution_result = None
            self.pending_execution_deadline = 0.0
            self.interaction_approach = None
            self._cancel_interaction_animation()
            self.nav_dwell_until = 0.0
            self.nav_dwell_time_s = 0.0
            self.nav_route_name = None
            self.pending_orbital_refresh_deadline = 0.0
            self.pending_discovery_scan = False
            self.snapshot_target_key = None
            self._clear_guided_route()
        finally:
            self._terminal_settle_in_progress = False

    def _set_action_state(
        self,
        phase: str,
        message: str,
        *,
        action: str | None = None,
        target: str | None = None,
        goal: dict[str, object] | None = None,
        nav2_status: int | str | None = None,
        suggested_next_actions: list[str] | None = None,
        settle_runtime: bool = True,
    ) -> None:
        phase = normalize_action_phase(phase)
        if settle_runtime and phase_releases_runtime(phase):
            self._settle_terminal_runtime()
        effective_action = action or getattr(self, "active_action", "unknown")
        arm_state = getattr(self, "arm_state", {})
        if not isinstance(arm_state, dict):
            arm_state = {}
        status = getattr(self, "status", {})
        if not isinstance(status, dict):
            status = {}
        guided_current_waypoint = getattr(self, "guided_current_waypoint", None)
        guided_extra: dict[str, object] = {
            "guided_route_active": bool(getattr(self, "guided_route_active", False)),
            "guided_route_id": getattr(self, "guided_route_id", None),
            "completed_guided_route_id": getattr(
                self, "last_completed_guided_route_id", None
            ),
            "guided_route_index": int(getattr(self, "guided_route_index", -1)),
            "guided_route_total": int(getattr(self, "guided_route_total", 0)),
            "guided_transit_active": bool(
                getattr(self, "guided_transit_active", False)
            ),
            "arm_pose": arm_state.get("pose"),
            "gripper_state": arm_state.get("gripper"),
            "held_object": arm_state.get("held_object"),
        }
        interaction_evidence = status.get("interaction_evidence")
        if (
            effective_action
            in {"push_object", "grasp_object", "press_button", "release_object"}
            and isinstance(interaction_evidence, dict)
            and str(interaction_evidence.get("action") or "") == effective_action
        ):
            guided_extra["interaction_evidence"] = deepcopy(interaction_evidence)
        snapshot_evidence = status.get("last_snapshot")
        if effective_action == "take_snapshot" and isinstance(snapshot_evidence, dict):
            guided_extra["snapshot_evidence"] = deepcopy(snapshot_evidence)
        if isinstance(guided_current_waypoint, dict):
            guided_extra.update(
                {
                    "guided_target_name": guided_current_waypoint.get("target_name"),
                    "guided_target_label": guided_current_waypoint.get("label"),
                    "guided_object_class": guided_current_waypoint.get("object_class"),
                    "guided_options": list(
                        guided_current_waypoint.get("guided_options", [])
                    ),
                }
            )
        self.current_action_state = action_state_payload(
            action_id=str(getattr(self, "active_action_id", "none")),
            command_id=str(getattr(self, "active_command_id", "") or "") or None,
            action=effective_action,
            target=target or getattr(self, "active_target", "system"),
            phase=phase,
            message=message,
            goal_label=self._goal_label(goal),
            nav2_status=nav2_status,
            started_at=getattr(self, "active_action_started_at", None),
            updated_at=utc_now_iso(),
            suggested_next_actions=suggested_next_actions,
            extra={
                "scenario": getattr(self, "scenario_name", "unknown"),
                "route_name": getattr(self, "nav_route_name", None),
                "route_remaining": len(getattr(self, "nav_queue", [])),
                **guided_extra,
            },
        )
        self._publish_action_state()

    def _publish_action_state(self) -> None:
        publisher = getattr(self, "action_state_pub", None)
        if publisher is None or not callable(getattr(publisher, "publish", None)):
            return
        publisher.publish(
            String(data=json.dumps(self.current_action_state, sort_keys=True))
        )

    def _handle_command(self, msg: HighLevelCommandMsg) -> None:
        self.last_command = msg
        self.last_command_received_at = time.monotonic()
        incoming_command_id = str(getattr(msg, "command_id", "") or "")
        self.get_logger().info(
            f"Comando HRI recibido: action={msg.action} target={msg.target}"
        )
        if self.pending_execution_result is not None:
            pending_command_id = str(
                getattr(self.pending_execution_result, "command_id", "") or ""
            )
            self.pending_execution_result = None
            self.pending_execution_deadline = 0.0
            if (
                pending_command_id
                and incoming_command_id
                and pending_command_id != incoming_command_id
            ):
                self.get_logger().warn(
                    "Descartando resultado HRI pendiente de otra orden: "
                    f"result={pending_command_id} command={incoming_command_id}."
                )
            else:
                self.get_logger().info(
                    "Emparejando resultado HRI pendiente con comando recibido tarde."
                )
        self._execute(msg)
        self.last_command_execution_at = time.monotonic()
        self.last_command = None
        self.last_command_received_at = 0.0

    def _handle_result(self, msg: ExecutionResult) -> None:
        result_command_id = str(getattr(msg, "command_id", "") or "")
        active_command_id = str(getattr(self, "active_command_id", "") or "")
        if active_command_id and not result_command_id:
            self.get_logger().warn(
                "Ignorando ExecutionResult sin correlacion mientras hay una orden "
                f"activa: active={active_command_id}."
            )
            return
        recent_command = (
            self.last_command
            if self.last_command is not None
            and time.monotonic() - self.last_command_received_at <= 1.5
            else None
        )
        recent_command_id = str(getattr(recent_command, "command_id", "") or "")
        if (
            result_command_id
            and recent_command_id
            and result_command_id != recent_command_id
        ):
            recent_command = None
        if (
            result_command_id
            and active_command_id
            and result_command_id not in {recent_command_id, active_command_id}
        ):
            self.get_logger().warn(
                "Ignorando resultado HRI atrasado de otra orden: "
                f"result={result_command_id} active={active_command_id}."
            )
            return
        if not msg.executed:
            self.status.update(
                {
                    "mode": "blocked_or_waiting",
                    "last_message": msg.reason
                    or "Orden recibida, pero no ejecutada por seguridad.",
                }
            )
            self._set_action_state(
                "blocked",
                self.status["last_message"],
                action=(
                    recent_command.action if recent_command is not None else "unknown"
                ),
                target=(
                    recent_command.target if recent_command is not None else "system"
                ),
            )
            self.last_command = None
            self.last_command_received_at = 0.0
            self._publish_status()
            return
        already_dispatched = bool(
            result_command_id
            and active_command_id
            and result_command_id == active_command_id
        ) or (
            not result_command_id
            and time.monotonic() - self.last_command_execution_at <= 1.5
        )
        if already_dispatched:
            self.get_logger().info(
                "ExecutionResult ejecutado recibido tras comando ya despachado."
            )
            return
        if recent_command is not None:
            self._execute(recent_command)
            self.last_command_execution_at = time.monotonic()
            self.last_command = None
            self.last_command_received_at = 0.0
            return

        self.pending_execution_result = msg
        self.pending_execution_deadline = time.monotonic() + 0.45
        self.status.update(
            {
                "mode": "pending_hri_pairing",
                "last_message": (
                    "Resultado ejecutado recibido; esperando comando HRI emparejado."
                ),
            }
        )
        self._set_action_state(
            "dispatching",
            self.status["last_message"],
            action="unknown",
            target="system",
        )
        self.get_logger().warn(
            "ExecutionResult ejecutado llego antes que HighLevelCommand; "
            "se esperara brevemente antes del fallback."
        )
        self._publish_status()

    def _fallback_command_from_result(
        self, msg: ExecutionResult
    ) -> HighLevelCommandMsg | None:
        payload = command_payload_from_execution_result(msg.execution_json)
        if not payload:
            return None
        command = HighLevelCommandMsg()
        command.stamp = msg.stamp
        command.command_id = str(getattr(msg, "command_id", "") or "")
        command.source = str(payload["source"])
        command.raw_text = str(payload["raw_text"])
        command.normalized_text = str(payload["normalized_text"])
        command.action = str(payload["action"])
        command.target = str(payload["target"])
        command.parameters_json = str(payload["parameters_json"])
        command.confidence = float(payload["confidence"])
        command.requires_confirmation = bool(payload["requires_confirmation"])
        return command

    def _tick_pending_execution_result(self) -> None:
        if self.pending_execution_result is None:
            return
        if time.monotonic() < self.pending_execution_deadline:
            return

        pending = self.pending_execution_result
        self.pending_execution_result = None
        self.pending_execution_deadline = 0.0
        pending_command_id = str(getattr(pending, "command_id", "") or "")
        active_command_id = str(getattr(self, "active_command_id", "") or "")
        if active_command_id and pending_command_id != active_command_id:
            self.get_logger().warn(
                "Descartando resultado HRI pendiente obsoleto antes del fallback: "
                f"result={pending_command_id or 'sin_id'} "
                f"active={active_command_id}."
            )
            return
        fallback_command = self._fallback_command_from_result(pending)
        if fallback_command is None:
            self.status.update(
                {
                    "mode": "hri_pairing_failed",
                    "last_message": (
                        "Resultado HRI ejecutado sin comando emparejable; "
                        "accion abortada de forma limpia."
                    ),
                }
            )
            self._set_action_state("failed", self.status["last_message"])
            self._publish_status()
            self.get_logger().error(self.status["last_message"])
            return

        self.get_logger().warn(
            "Ejecutando comando reconstruido desde execution_json tras carrera DDS."
        )
        self.last_command = fallback_command
        self.last_command_received_at = time.monotonic()
        self._execute(fallback_command)
        self.last_command_execution_at = time.monotonic()
        self.last_command = None
        self.last_command_received_at = 0.0

    def _handle_orbital_image(self, msg: Image) -> None:
        if msg.width <= 0 or msg.height <= 0 or not msg.data:
            return
        self.latest_orbital_image = msg
        self.latest_orbital_image_received_at = time.monotonic()

    def _handle_front_image(self, msg: Image) -> None:
        if msg.width <= 0 or msg.height <= 0 or not msg.data:
            return
        self.latest_front_image = msg
        self.latest_front_image_received_at = time.monotonic()

    def _handle_odom(self, msg: Odometry) -> None:
        x_m = float(msg.pose.pose.position.x)
        y_m = float(msg.pose.pose.position.y)
        orientation = msg.pose.pose.orientation
        self.current_pose = (x_m, y_m)
        self.current_yaw = _quaternion_to_yaw(
            float(orientation.x),
            float(orientation.y),
            float(orientation.z),
            float(orientation.w),
        )
        if self.active_nav_goal is not None or self.nav_request_pending:
            progress_pose = getattr(self, "nav_progress_pose", None)
            moved = (
                progress_pose is None
                or math.hypot(x_m - progress_pose[0], y_m - progress_pose[1]) >= 0.05
            )
            # Recovery spins are not translational progress. Counting yaw here
            # allowed a blocked Nav2 goal to live forever while rotating.
            if moved:
                self.nav_progress_pose = (x_m, y_m)
                self.nav_progress_yaw = self.current_yaw
                self.nav_progress_at = time.monotonic()
        if (
            self.last_pose is None
            or math.hypot(x_m - self.last_pose[0], y_m - self.last_pose[1]) > 0.06
        ):
            pose = PoseStamped()
            pose.header = msg.header
            pose.header.frame_id = "odom"
            pose.pose = msg.pose.pose
            self.trail.poses.append(pose)
            self.trail.poses = self.trail.poses[-300:]
            self.last_pose = (x_m, y_m)
        self.status["robot_pose"] = {"x_m": round(x_m, 3), "y_m": round(y_m, 3)}
        if not point_inside_geofence(x_m, y_m):
            self._force_geofence_stop(
                f"Robot fuera del geofence: ({x_m:.2f}, {y_m:.2f})."
            )
        elif self._near_geofence_boundary(x_m, y_m):
            self.status["geofence_warning"] = {
                "x_m": round(x_m, 3),
                "y_m": round(y_m, 3),
                "message": "Cerca del limite virtual; supervisor mantiene vigilancia.",
            }
        else:
            self.geofence_stop_engaged = False
            self.status.pop("geofence_warning", None)

    def _resolve_marker_goal(
        self, parameters: dict[str, object]
    ) -> tuple[dict[str, object] | None, str]:
        """Resuelve el goal de un marcador ArUco. Devuelve (goal|None, marker_id).

        Sin marker_id explicito ('el marcador') -> marcador de inspeccion 23 por
        defecto. Con un id ESPECIFICO que no tiene goal navegable -> None (se rechaza,
        en vez de ir silenciosamente a la marca 23 como hacia antes).
        """
        raw = parameters.get("marker_id")
        marker_id = "23" if raw is None else str(raw)
        visible_marker_ids = {
            str(item.get("marker_id"))
            for item in self.visible_stations.values()
            if item.get("marker_id") is not None
        }
        if marker_id not in visible_marker_ids:
            return None, marker_id
        goal = self.marker_goals.get(marker_id)
        return (deepcopy(goal) if goal is not None else None), marker_id

    def _reject_unknown_marker(self, marker_id: str, action: str) -> None:
        known = ", ".join(
            sorted(
                str(item.get("marker_id"))
                for item in self.visible_stations.values()
                if item.get("marker_id") is not None
            )
        )
        self.status["last_message"] = (
            f"El marcador {marker_id} no esta disponible en este escenario. "
            f"Ahora puedo trabajar con: {known or 'ninguno'}."
        )
        self.nav_queue.clear()
        self.pending_task = None
        self._set_action_state("blocked", self.status["last_message"], action=action)

    def _scenario_station_goal(self, location_name: str) -> dict[str, object] | None:
        station = self.visible_stations.get(location_name)
        return deepcopy(station) if isinstance(station, dict) else None

    def _reject_unavailable_location(self, location_name: str) -> None:
        public_location = _public_token(location_name, "ese destino")
        self.nav_queue.clear()
        self.pending_task = None
        self.status["last_message"] = (
            f"No encuentro {public_location} en este escenario. "
            "Puedo indicarte los lugares disponibles o aceptar otro destino."
        )
        self._set_action_state(
            "blocked",
            self.status["last_message"],
            suggested_next_actions=["report_status", "ask_goal"],
        )
        self._publish_status()

    def _complete_action(self, action: str, *, default: str | None = None) -> None:
        """Cierra una accion con mensaje rico + sugerencias (voz/timeline no sosos)."""
        template, suggestions = ACTION_COMPLETION.get(
            action, (default or f"Accion {action} completada.", ["report_status"])
        )
        if self.guided_route_active and self.guided_current_waypoint:
            contextual = [
                str(option.get("action"))
                for option in self.guided_current_waypoint.get("guided_options", [])
                if isinstance(option, dict) and option.get("action")
            ]
            suggestions = list(dict.fromkeys([*contextual, *suggestions]))
        self.status["last_message"] = template
        self._set_action_state(
            "completed",
            template,
            action=action,
            suggested_next_actions=list(suggestions),
        )

    def _runtime_status_message(
        self, *, previous_action: str, previous_phase: str
    ) -> str:
        mode = str(self.status.get("mode") or "ready")
        details = [
            (
                "Estoy listo y detenido."
                if mode in {"ready", "safe_zone_reached"}
                else (
                    "Estoy detenido y esperando que elijas el siguiente paso."
                    if mode == "guided_waiting_choice"
                    else (
                        "Estoy navegando hacia el destino actual."
                        if mode in {"nav2", "nav_preempting", "route_dwell"}
                        else "Estoy operativo y preparado para continuar."
                    )
                )
            )
        ]
        object_runtime = getattr(self, "object_runtime", {})
        visible_objects = [
            _public_token(key, "el objeto")
            for key, runtime in object_runtime.items()
            if isinstance(runtime, dict) and not bool(runtime.get("held"))
        ][:3]
        if visible_objects:
            if len(visible_objects) == 1:
                object_summary = visible_objects[0]
            else:
                object_summary = (
                    ", ".join(visible_objects[:-1]) + f" y {visible_objects[-1]}"
                )
            details.append(f"Tengo localizados {object_summary}.")
        if self.guided_route_active:
            route_label = GUIDED_ROUTE_PUBLIC.get(str(self.guided_route_id), {}).get(
                "label", "recorrido guiado"
            )
            details.append(
                f"El {route_label} esta en el objetivo "
                f"{self.guided_route_index + 1} de {self.guided_route_total}."
            )
        elif self.nav_route_name:
            details.append(f"Sigo con {_public_token(self.nav_route_name, 'la ruta')}.")
        elif previous_phase in BUSY_PHASES and previous_action not in {
            "none",
            "status",
            "report_status",
        }:
            details.append("Hay una tarea confirmada en curso.")
        return " ".join(details)

    def _execute(self, command: HighLevelCommandMsg) -> None:
        parameters = _safe_loads(command.parameters_json)
        action = command.action
        if action in {"status", "report_status"}:
            self._report_status_without_preemption(command)
            self._publish_dynamic_outputs()
            self._publish_status()
            return
        active_interaction = (
            self.interaction_animation
            if isinstance(getattr(self, "interaction_animation", None), dict)
            else getattr(self, "interaction_approach", None)
        )
        if (
            action in {"push_object", "grasp_object", "press_button"}
            and isinstance(active_interaction, dict)
            and str(active_interaction.get("action") or "") == action
        ):
            self.status["last_message"] = (
                "La misma interaccion sigue en curso; mantengo su identidad y "
                "terminare o fallare esa transaccion antes de aceptar otra."
            )
            self._set_action_state(
                "interacting",
                self.status["last_message"],
                action=self.active_action,
            )
            self._publish_dynamic_outputs()
            self._publish_status()
            return
        preempting_active_action = self._prepare_action_identity(command)
        guided_context_actions = {
            "continue_guided_route",
            "take_snapshot",
            "report_status",
            "status",
            "push_object",
            "grasp_object",
            "press_button",
            "inspect_marker",
            "arm_ready",
            "arm_stow",
            "gripper_open",
            "gripper_close",
        }
        if self.guided_route_active and action not in guided_context_actions:
            self.nav_queue.clear()
            self._clear_guided_route()
        self.status["last_action"] = action
        acceptance = action_acceptance_message(action, parameters)
        self.status["last_message"] = acceptance
        self._set_action_state(
            "preempting" if preempting_active_action else "accepted",
            acceptance,
            action="stop" if preempting_active_action else None,
        )

        if action == "move_forward":
            self._cancel_navigation()
            self._drive(float(parameters.get("distance_m", 0.5)))
        elif action == "move_backward":
            self._cancel_navigation()
            self._drive(-float(parameters.get("distance_m", 0.5)))
        elif action == "turn_left":
            self._cancel_navigation()
            self._turn(float(parameters.get("degrees", 90.0)))
        elif action == "turn_right":
            self._cancel_navigation()
            self._turn(-float(parameters.get("degrees", 90.0)))
        elif action == "stop":
            interrupted_action = self.active_action
            if self.pending_discovery_scan:
                self._publish_discovery_inventory(
                    available=False,
                    scan_state="canceled",
                    reason="El reconocimiento se cancelo antes de producir inventario.",
                )
            self.pending_discovery_scan = False
            self._stop()
            self.status["last_message"] = (
                "Me he detenido. La tarea anterior queda cancelada y ya puedo "
                "recibir otra orden."
            )
            # Parada suave: cancela la tarea activa y LIBERA el runtime.
            # 'emergency_stopped' queda reservado para una emergencia real
            # con reset explicito; si el stop dejara esa fase, ninguna orden
            # normal posterior pasaria el guard (candado permanente).
            self._set_action_state(
                "canceled",
                self.status["last_message"],
                action=interrupted_action,
                suggested_next_actions=["report_status", "ask_goal"],
            )
        elif action in {"cancel", "interrupt"}:
            interrupted_action = self.active_action
            self._stop()
            if bool(getattr(self, "auto_recover_home_on_failure", False)):
                self.status["mode"] = "cancel_recovery"
                self.status["last_message"] = (
                    "He cancelado la tarea. Regreso a la zona segura y te aviso "
                    "cuando llegue."
                )
                self._set_action_state(
                    "preempting",
                    self.status["last_message"],
                    action=interrupted_action,
                    suggested_next_actions=["stop", "report_status", "return_home"],
                )
                self._begin_recovery_nav(SAFE_ZONE_FALLBACKS, action=action)
            else:
                self.status["last_message"] = (
                    "He cancelado la tarea y ya puedo recibir otra orden."
                )
                self._set_action_state(
                    "canceled",
                    self.status["last_message"],
                    action=interrupted_action,
                )
        elif action == "emergency_abort_to_safe_zone":
            self._emergency_abort_to_safe_zone()
        elif action == "go_to_pose":
            self._cancel_navigation(clear_workflow=True)
            location_name = str(parameters.get("location_name") or "").strip()
            if location_name:
                goal = self._scenario_station_goal(location_name)
                if goal is None:
                    self._reject_unavailable_location(location_name)
                    return
            else:
                goal = {
                    "x_m": float(parameters.get("x_m", 0.0)),
                    "y_m": float(parameters.get("y_m", 0.0)),
                    "yaw_deg": float(parameters.get("yaw_deg", 0.0)),
                }
            self._send_nav_goal(goal)
        elif action == "go_to_charging_station":
            self._cancel_navigation(clear_workflow=True)
            goal = self._scenario_station_goal("charging_station")
            if goal is None:
                self._reject_unavailable_location("charging_station")
                return
            self._send_nav_goal(goal)
        elif action == "return_home":
            self._cancel_navigation(clear_workflow=True)
            # "Vuelve a casa" tambien con repliegue: siempre encuentra ruta a zona
            # segura o para seguro (era una de las ordenes que se quedaba parada).
            self._begin_recovery_nav(SAFE_ZONE_FALLBACKS, action=action)
        elif action == "patrol_route":
            self._cancel_navigation(clear_workflow=True)
            requested_route = str(parameters.get("route_name", "inspection"))
            route_name = (
                requested_route if requested_route in self.routes else "inspection"
            )
            self.nav_dwell_time_s = 0.0
            self.nav_route_name = route_name
            self.pending_task = None
            self.nav_queue = self._active_scenario_route(route_name)
            if not self.nav_queue:
                self.nav_route_name = None
                self.status["last_message"] = (
                    "Este escenario no contiene destinos de la patrulla solicitada."
                )
                self._set_action_state("blocked", self.status["last_message"])
                self._publish_status()
                return
            self.status["last_message"] = "Empiezo el recorrido solicitado."
            self._send_next_goal()
        elif action == "patrol_hazardous_zones":
            self._cancel_navigation(clear_workflow=True)
            self.nav_route_name = "hazardous"
            self.nav_dwell_time_s = float(parameters.get("dwell_time_s", 2.0))
            self.pending_task = None
            self.nav_queue = self._active_scenario_route("hazardous")
            if not self.nav_queue:
                self.status["last_message"] = (
                    "Este escenario no contiene objetivos de la ronda de riesgo."
                )
                self._set_action_state("blocked", self.status["last_message"])
                self._publish_status()
                return
            self.status["last_message"] = (
                "Empiezo la ronda de zonas de riesgo. Te avisare en cada parada."
            )
            self._send_next_goal()
        elif action == "explore_environment":
            self._cancel_navigation(clear_workflow=True)
            if simulation_exploration_uses_orbital_refresh(parameters):
                self.nav_route_name = "orbital_refresh"
                self.vision_state["mode"] = "orbital_inventory_refresh"
                self.discovery_scan_complete = False
                self.pending_discovery_scan = False
                self.status["exploration_evidence"] = {
                    "kind": "orbital_refresh",
                    "started_revision": self.discovery_inventory_revision,
                    "completed_revision": None,
                    "inventory_refreshed": False,
                    "completed": False,
                }
                self.pending_orbital_refresh_deadline = time.monotonic() + 1.0
                message = (
                    "Estoy actualizando el inventario del laboratorio. "
                    "En cuanto termine te cuento que objetos distingo."
                )
                self._publish_orbital_perception()
                self.status["last_message"] = message
                self._set_action_state(
                    "observing",
                    message,
                    suggested_next_actions=[
                        "report_status",
                        "take_snapshot",
                        "find_visual_target",
                        "ask_goal",
                    ],
                )
                self._publish_status()
                return
            self.nav_route_name = "exploration"
            self.nav_dwell_time_s = max(0.0, float(parameters.get("dwell_time_s", 1.5)))
            self.nav_queue = self._exploration_tour_goals()
            if not self.nav_queue:
                self.status["last_message"] = (
                    "No hay entidades visibles con una aproximacion navegable en "
                    "este escenario."
                )
                self._set_action_state("blocked", self.status["last_message"])
                self._publish_status()
                return
            self.vision_state["mode"] = "navigation_exploration"
            self.status["exploration_visited_targets"] = []
            self.status["exploration_skipped_goals"] = []
            self.status["exploration_evidence"] = {
                "kind": "navigation_tour",
                "visited_targets": 0,
                "completed": False,
            }
            self.status["last_message"] = (
                f"Empiezo a recorrer el entorno y visitare {len(self.nav_queue)} "
                "puntos. Te ire contando lo que encuentre."
            )
            self._send_next_goal()
        elif action == "guided_demo_route":
            self._start_guided_route(
                str(parameters.get("route_name", "guided_objects"))
            )
        elif action == "continue_guided_route":
            self._continue_guided_route()
        elif action == "approach_marker":
            goal, marker_id = self._resolve_marker_goal(parameters)
            if goal is None:
                self._reject_unknown_marker(marker_id, action)
                return
            self._cancel_navigation(clear_workflow=True)
            self.vision_state["detected_marker"] = marker_id
            self.vision_state["mode"] = "aruco_mock_detected"
            self._send_nav_goal(goal)
        elif action == "inspect_marker":
            goal, marker_id = self._resolve_marker_goal(parameters)
            if goal is None:
                self._reject_unknown_marker(marker_id, action)
                return
            if self.guided_route_active:
                self.vision_state["detected_marker"] = marker_id
                self.vision_state["mode"] = "inspection_complete_simulated"
                self.arm_state["pose"] = "inspection"
                self._complete_action(action)
                return
            self._cancel_navigation(clear_workflow=True)
            self.vision_state["detected_marker"] = marker_id
            self.vision_state["mode"] = "inspection_requested"
            self.arm_state["pose"] = "ready"
            self.pending_task = {"action": action, "marker_id": marker_id}
            self._send_nav_goal(goal)
        elif action == "inspect_hazard_zone":
            self._cancel_navigation(clear_workflow=True)
            goal = self._scenario_station_goal("hazard_dump")
            if goal is None:
                self._reject_unavailable_location("hazard_dump")
                return
            self.vision_state["mode"] = "hazard_inspection_requested"
            self.arm_state["pose"] = "inspection"
            self.pending_task = {"action": action, "zone": "hazard_dump"}
            self._send_nav_goal(goal)
        elif action == "find_visual_target":
            target_name = str(parameters.get("target_name", "yellow_target"))
            color = str(parameters.get("color", "yellow"))
            self._cancel_navigation(clear_workflow=True)
            self.vision_state["detected_marker"] = "color:" + color
            self.vision_state["mode"] = "visual_search_requested"
            self.arm_state["pose"] = "inspection"
            self.pending_task = {
                "action": action,
                "target_name": target_name,
                "color": color,
            }
            # El objetivo lo resuelve el parser a las coordenadas reales del objeto
            # (approach_goal de sim_catalog). NO buscar en self.stations por
            # target_name: las claves de zona ("inspection_station"...) nunca
            # coinciden con nombres de objeto ("green_bottle"...) y caian SIEMPRE al
            # fallback yellow_target -> todos los objetos iban al mismo sitio.
            fallback = self.visible_stations.get("yellow_target")
            if target_name == "yellow_target" and fallback is None:
                self._reject_unavailable_location("yellow_target")
                return
            fallback = fallback or self.stations["yellow_target"]
            if self.scenario_name == "lab_discovery":
                discovered_key, discovered_item, error = self._resolve_discovery_object(
                    parameters
                )
                if discovered_item is None:
                    self.status["last_message"] = error or (
                        "No puedo resolver el objeto descubierto."
                    )
                    self._set_action_state("blocked", self.status["last_message"])
                    self._publish_status()
                    return
                target_name = discovered_key or target_name
                approach_goal = discovered_item.get("approach_goal", {})
                parameters = {
                    **parameters,
                    "target_name": target_name,
                    "x_m": (
                        approach_goal.get("x_m")
                        if isinstance(approach_goal, dict)
                        else discovered_item.get("x_m")
                    ),
                    "y_m": (
                        approach_goal.get("y_m")
                        if isinstance(approach_goal, dict)
                        else discovered_item.get("y_m")
                    ),
                    "yaw_deg": (
                        approach_goal.get("yaw_deg")
                        if isinstance(approach_goal, dict)
                        else discovered_item.get("yaw_deg", 0.0)
                    ),
                }
                self.pending_task["target_name"] = target_name
            resolved_key, dynamic_goal = self._object_navigation_goal(
                parameters, prefer_tuned_goal=True
            )
            if resolved_key is not None:
                target_name = resolved_key
                self.pending_task["target_name"] = resolved_key
            self._send_nav_goal(
                dynamic_goal
                if isinstance(dynamic_goal, dict)
                else {
                    "x_m": _goal_float(parameters.get("x_m"), fallback["x_m"]),
                    "y_m": _goal_float(parameters.get("y_m"), fallback["y_m"]),
                    "yaw_deg": _goal_float(
                        parameters.get("yaw_deg"), fallback["yaw_deg"]
                    ),
                    "label": target_name,
                    "short_label": _compact_label(target_name),
                }
            )
        elif action == "pick_marker_object":
            goal, marker_id = self._resolve_marker_goal(parameters)
            if goal is None:
                self._reject_unknown_marker(marker_id, action)
                return
            self._cancel_navigation(clear_workflow=True)
            self.vision_state["detected_marker"] = marker_id
            self.vision_state["mode"] = "pick_requested"
            self.arm_state["pose"] = "ready"
            self.arm_state["gripper"] = "open"
            self.pending_task = {"action": action, "marker_id": marker_id}
            self._send_nav_goal(goal)
        elif action == "push_object":
            self._start_object_interaction(action, parameters)
        elif action == "grasp_object":
            self._start_object_interaction(action, parameters)
        elif action == "press_button":
            self._start_object_interaction(action, parameters)
        elif action == "take_snapshot":
            requested_target = _snapshot_requests_object(parameters)
            target_key = (
                self._object_key_for_parameters(parameters)
                if requested_target
                else None
            )
            guided_target = str(
                (self.guided_current_waypoint or {}).get("target_name") or ""
            )
            if requested_target and target_key is None:
                self.status["last_message"] = (
                    "No puedo resolver un objetivo visible unico para esa foto."
                )
                self._set_action_state("blocked", self.status["last_message"])
                self._publish_status()
                return
            if target_key is not None and target_key != guided_target:
                if self.guided_route_active:
                    self.status["last_message"] = (
                        "El recorrido guiado esta detenido ante otro objetivo. "
                        "Continua o cancela antes de fotografiar uno distinto."
                    )
                    self._set_action_state("blocked", self.status["last_message"])
                    self._publish_status()
                    return
                _, goals = self._object_navigation_goals(
                    parameters,
                )
                if not goals:
                    self.status["last_message"] = (
                        "El objetivo de la foto no tiene una aproximacion navegable."
                    )
                    self._set_action_state("blocked", self.status["last_message"])
                    self._publish_status()
                    return
                self._cancel_navigation(clear_workflow=True)
                self.pending_task = {
                    "action": action,
                    "camera": "front",
                    "target_name": target_key,
                }
                self.vision_state["mode"] = f"approaching_for_snapshot:{target_key}"
                self.status["last_message"] = (
                    f"Me acerco a {_public_token(target_key, 'el objetivo')} para "
                    "capturarlo de frente."
                )
                self._send_nav_goal(deepcopy(goals[0]))
            else:
                camera = (
                    "front"
                    if target_key is not None
                    else str(parameters.get("camera", "external"))
                )
                self._capture_snapshot(camera, target_key=target_key)
        elif action == "arm_ready":
            self.arm_state["pose"] = "ready"
            self._complete_action(action)
        elif action == "arm_stow":
            self.arm_state["pose"] = "stowed"
            self.arm_state["gripper"] = "closed"
            self._complete_action(action)
        elif action in {
            "gripper_open",
            "release_object",
            "drop_object",
            "leave_object",
        }:
            self._start_object_release(parameters, completion_action=action)
        elif action == "gripper_close":
            self.arm_state["gripper"] = "closed"
            self._complete_action(action)
        elif action == "inspect":
            self._start_object_inspection(parameters)
        self._publish_dynamic_outputs()
        self._publish_status()

    def _report_status_without_preemption(self, command: HighLevelCommandMsg) -> None:
        """Publish a correlated status result without disturbing active SIM work."""

        previous_identity = (
            getattr(self, "active_action_id", "none"),
            getattr(self, "active_command_id", ""),
            getattr(self, "active_action_started_at", None),
            getattr(self, "active_action", "none"),
            getattr(self, "active_target", "system"),
        )
        previous_state = deepcopy(getattr(self, "current_action_state", {}))
        previous_action = str(previous_state.get("action") or previous_identity[3])
        previous_phase = str(previous_state.get("phase") or "idle")
        self._begin_action(command)
        message = self._runtime_status_message(
            previous_action=previous_action,
            previous_phase=previous_phase,
        )
        self.status["last_message"] = message
        self._set_action_state(
            "completed",
            message,
            action=str(command.action or "report_status"),
            suggested_next_actions=["stop", "return_home", "ask_goal"],
            settle_runtime=False,
        )
        (
            self.active_action_id,
            self.active_command_id,
            self.active_action_started_at,
            self.active_action,
            self.active_target,
        ) = previous_identity
        self.current_action_state = previous_state

    def _hold_marker_sample(self, marker_id: str) -> str:
        sample_key = f"sample_{marker_id.strip() or '23'}"
        x_m, y_m, z_m = self._held_world_pose()
        self.object_runtime[sample_key] = {
            "x_m": x_m,
            "y_m": y_m,
            "z_offset_m": z_m,
            "yaw_deg": math.degrees(self.current_yaw or 0.0),
            "held": True,
            "interaction_state": "held",
            "virtual_marker_sample": True,
        }
        self.arm_state.update(
            {"pose": "pick", "gripper": "closed", "held_object": sample_key}
        )
        return sample_key

    def _start_object_release(
        self,
        parameters: dict[str, object],
        *,
        completion_action: str = "gripper_open",
    ) -> None:
        held_key = str(self.arm_state.get("held_object") or "")
        target_requested = any(
            str(parameters.get(key) or "").strip()
            for key in ("target_name", "object_id", "object_class", "color")
        )
        requested_key = (
            self._object_key_for_parameters(parameters) if target_requested else None
        )
        if target_requested and requested_key != held_key:
            requested_label = _public_token(
                requested_key or parameters.get("target_name"), "ese objeto"
            )
            held_label = _public_token(held_key, "ningun objeto")
            self.status["last_message"] = (
                f"No puedo soltar {requested_label}: ahora mismo sostengo "
                f"{held_label}. Mantengo la pinza cerrada."
            )
            self._set_action_state(
                "blocked",
                self.status["last_message"],
                suggested_next_actions=["report_status", "ask_goal"],
            )
            self._publish_status()
            return
        if held_key and held_key not in self.object_runtime:
            self.status["last_message"] = (
                "El objeto indicado como sostenido no aparece en el estado de la "
                "escena; mantengo la pinza cerrada y no simulo una liberacion."
            )
            self._set_action_state("failed", self.status["last_message"])
            self._publish_status()
            return
        if not held_key:
            self.arm_state["gripper"] = "open"
            self._complete_action(completion_action)
            return

        released = self.object_runtime[held_key]
        self.interaction_generation = getattr(self, "interaction_generation", 0) + 1
        started_at = time.monotonic()
        requires_gazebo_effect = not bool(released.get("virtual_marker_sample"))
        self.interaction_animation = {
            "action": "release_object",
            "completion_action": completion_action,
            "object_key": held_key,
            "generation": self.interaction_generation,
            "started_at": started_at,
            "start_x_m": float(released["x_m"]),
            "start_y_m": float(released["y_m"]),
            "start_z_m": float(released.get("z_offset_m") or 0.48),
            "last_phase": "accepted",
            "requires_gazebo_effect": requires_gazebo_effect,
            "gazebo_effect_target": held_key,
            "gazebo_effect_min_m": GAZEBO_EFFECT_MIN_M["release_object"],
            "gazebo_effect_confirmations": 0,
            "gazebo_effect_confirmed": False,
            "gazebo_effect_last_sequence": -1,
            "gazebo_effect_deadline": (
                started_at
                + interaction_duration_s("release_object")
                + GAZEBO_EFFECT_CONFIRMATION_TIMEOUT_S
            ),
        }
        released["interaction_state"] = "release_in_progress"
        self.status["mode"] = "simulated_interaction"
        self.status["last_message"] = (
            "Bajo el objeto de forma controlada y despues abro la pinza."
        )
        self._set_action_state("interacting", self.status["last_message"])

    def _drive(self, distance_m: float) -> None:
        if not self._manual_motion_allowed(distance_m):
            self._publish_zero_twist()
            self.status.update(
                {
                    "mode": "geofence_blocked",
                    "last_message": "Movimiento manual bloqueado por geofence predictivo.",
                }
            )
            self._set_action_state("blocked", self.status["last_message"])
            self._publish_status()
            return
        speed = self.linear_speed if distance_m >= 0 else -self.linear_speed
        self.motion_twist = Twist()
        self.motion_twist.linear.x = self._clamp_linear(speed)
        self.motion_kind = "translation"
        self.motion_start_pose = self.current_pose
        self.motion_target = abs(distance_m)
        self.motion_timeout = time.monotonic() + max(
            abs(distance_m) / max(self.linear_speed, 0.01) * 6.0, 15.0
        )
        self.status["mode"] = "cmd_vel"
        self.status["last_message"] = f"Estoy avanzando {abs(distance_m):.2f} metros."
        self._set_action_state("dispatching", self.status["last_message"])

    def _turn(self, degrees: float) -> None:
        speed = self.angular_speed if degrees >= 0 else -self.angular_speed
        self.motion_twist = Twist()
        self.motion_twist.angular.z = self._clamp_angular(speed)
        self.motion_kind = "rotation"
        self.motion_start_yaw = self.current_yaw
        self.motion_last_yaw = self.current_yaw
        self.motion_accumulated_rotation = 0.0
        self.motion_target = abs(math.radians(degrees))
        self.motion_timeout = time.monotonic() + max(
            abs(math.radians(degrees)) / max(self.angular_speed, 0.01) * 6.0, 15.0
        )
        self.status["mode"] = "cmd_vel"
        direction = "izquierda" if degrees >= 0 else "derecha"
        self.status["last_message"] = (
            f"Estoy girando {abs(degrees):.0f} grados a la {direction}."
        )
        self._set_action_state("dispatching", self.status["last_message"])

    def _tick_motion(self) -> None:
        if self.motion_twist is None:
            return
        progress = self._motion_progress()
        if progress < self.motion_target and time.monotonic() < self.motion_timeout:
            self.cmd_vel_pub.publish(self._clamp_twist(self.motion_twist))
            return
        timed_out = progress < self.motion_target
        completed_action = self.active_action
        completed_discovery_scan = (
            not timed_out
            and self.pending_discovery_scan
            and completed_action == "explore_environment"
        )
        self._stop()
        self.status["mode"] = "ready"
        if timed_out:
            self.pending_discovery_scan = False
            timeout_message = f"Movimiento detenido por timeout de seguridad: progreso {progress:.2f}."
            if completed_action == "explore_environment":
                self.discovery_scan_complete = False
                self.vision_state["mode"] = "discovery_scan_failed"
                self._publish_discovery_inventory(
                    available=False,
                    scan_state="failed",
                    reason=timeout_message,
                )
            self.status["last_message"] = timeout_message
            self._set_action_state("failed", self.status["last_message"])
        elif completed_discovery_scan:
            inventory = self._publish_orbital_perception()
            detections = inventory.get("detections", [])
            count = len(detections) if isinstance(detections, list) else 0
            self.pending_discovery_scan = False
            if not self.discovery_scan_complete:
                self.vision_state["mode"] = "discovery_camera_unavailable"
                self.status["mode"] = "perception_unavailable"
                self.status["last_message"] = (
                    "He completado el giro, pero no tengo un frame orbital reciente; "
                    "no publico un inventario sin evidencia."
                )
                self._set_action_state("failed", self.status["last_message"])
                self._publish_status()
                return
            self.vision_state["mode"] = "discovery_inventory_ready"
            self.status["last_message"] = (
                "Reconocimiento del entorno completado. "
                f"He localizado {count} objetos; ya puedes pedirme una accion sobre cualquiera."
            )
            self._set_action_state(
                "completed",
                self.status["last_message"],
                action="explore_environment",
                suggested_next_actions=[
                    "report_status",
                    "find_visual_target",
                    "take_snapshot",
                    "ask_goal",
                ],
            )
        else:
            self._complete_action(
                self.active_action,
                default=(
                    "Movimiento base finalizado por odometria: "
                    f"progreso {progress:.2f}."
                ),
            )
        self._publish_status()

    def _motion_progress(self) -> float:
        if (
            self.motion_kind == "translation"
            and self.motion_start_pose is not None
            and self.current_pose is not None
        ):
            return math.dist(self.motion_start_pose, self.current_pose)
        if self.motion_kind == "rotation" and self.current_yaw is not None:
            if self.motion_last_yaw is None:
                self.motion_last_yaw = self.current_yaw
                return self.motion_accumulated_rotation
            delta = self.current_yaw - self.motion_last_yaw
            self.motion_accumulated_rotation += abs(
                math.atan2(math.sin(delta), math.cos(delta))
            )
            self.motion_last_yaw = self.current_yaw
            return self.motion_accumulated_rotation
        return 0.0

    def _stop(self) -> None:
        self._cancel_navigation()
        self.recovery_active = False
        self.recovery_fallbacks = []
        self.pending_orbital_refresh_deadline = 0.0
        self.interaction_approach = None
        self._publish_zero_twist()
        self.motion_twist = None
        self.motion_kind = None

    def _cancel_interaction_animation(self) -> None:
        animation = getattr(self, "interaction_animation", None)
        if not isinstance(animation, dict):
            was_depressed = float(getattr(self, "button_depression_m", 0.0)) > 0.0
            self.button_depression_m = 0.0
            if was_depressed:
                for object_key, item in getattr(
                    self, "visible_interactable_objects", {}
                ).items():
                    if (
                        isinstance(item, dict)
                        and str(item.get("object_class") or "") == "button"
                    ):
                        self._sync_gazebo_button_plunger(str(object_key))
            return
        self.interaction_generation = (
            max(
                getattr(self, "interaction_generation", 0),
                int(animation.get("generation") or 0),
            )
            + 1
        )
        action = str(animation.get("action") or "")
        object_key = str(animation.get("object_key") or "")
        object_runtime = getattr(self, "object_runtime", {})
        runtime = (
            object_runtime.get(object_key) if isinstance(object_runtime, dict) else None
        )
        if isinstance(runtime, dict):
            runtime["interaction_state"] = "available"
            if action in {"grasp_object", "release_object"}:
                runtime.update(
                    {
                        "held": False,
                        "z_offset_m": 0.0,
                        "pose_revision": int(
                            getattr(self, "interaction_generation", 0)
                        ),
                    }
                )
                getattr(self, "arm_state", {}).update(
                    {"pose": "ready", "gripper": "open", "held_object": None}
                )
            self._sync_gazebo_object(object_key)
        self.button_depression_m = 0.0
        if action == "press_button" and object_key:
            self._sync_gazebo_button_plunger(object_key)
        self.interaction_animation = None

    def _clear_guided_route(self) -> None:
        self.guided_route_active = False
        self.guided_route_id = None
        self.guided_route_total = 0
        self.guided_route_index = -1
        self.guided_current_waypoint = None
        self.guided_transit_active = False
        self.guided_continue_pending = False

    def _active_scenario_route(self, route_name: str) -> list[dict[str, object]]:
        """Return only route goals represented by stations in this scenario.

        The catalog contains every demonstration route, while a scenario exposes
        only a subset of its stations.  Filtering here keeps patrols and recovery
        routes from attempting a hidden fixture after a scenario change.
        """

        visible_positions = {
            (round(float(item["x_m"]), 3), round(float(item["y_m"]), 3))
            for item in self.visible_stations.values()
        }
        return [
            deepcopy(goal)
            for goal in self.routes.get(route_name, [])
            if (
                round(float(goal.get("x_m", math.inf)), 3),
                round(float(goal.get("y_m", math.inf)), 3),
            )
            in visible_positions
        ]

    def _active_guided_route(self, route_name: str) -> list[dict[str, object]]:
        """Return guided stops whose object or station is active in this scenario.

        Guided routes are built from the global catalog.  They must be narrowed
        before dispatching Nav2, otherwise a partial scenario can leave a route
        waiting forever for an invisible target.
        """

        active: list[dict[str, object]] = []
        visible_station_positions = {
            (round(float(item["x_m"]), 3), round(float(item["y_m"]), 3))
            for item in self.visible_stations.values()
        }
        for waypoint in self.routes.get(route_name, []):
            target_name = str(waypoint.get("target_name") or "")
            if target_name:
                if target_name not in self.visible_interactable_objects:
                    continue
            else:
                point = (
                    round(float(waypoint.get("x_m", math.inf)), 3),
                    round(float(waypoint.get("y_m", math.inf)), 3),
                )
                if point not in visible_station_positions:
                    continue
            active.append(deepcopy(waypoint))
        return active

    def _exploration_tour_goals(self) -> list[dict[str, object]]:
        """Build one finite, navigable observation goal per visible entity."""

        goals: list[dict[str, object]] = []
        seen: set[tuple[float, float]] = set()

        def append_goal(goal: dict[str, object]) -> None:
            point = (
                round(float(goal.get("x_m", math.inf)), 3),
                round(float(goal.get("y_m", math.inf)), 3),
            )
            if point in seen or not self._goal_inside_geofence(goal):
                return
            seen.add(point)
            goals.append(deepcopy(goal))

        for goal in self._active_scenario_route("exploration"):
            append_goal(goal)
        for object_key, item in self.visible_interactable_objects.items():
            runtime = self.object_runtime.get(object_key)
            if not isinstance(runtime, dict) or bool(runtime.get("held")):
                continue
            _, candidates = self._object_navigation_goals(
                {
                    "target_name": object_key,
                    "object_class": str(item.get("object_class") or ""),
                    "color": str(item.get("color_name") or ""),
                }
            )
            if not candidates:
                continue
            goal = deepcopy(candidates[0])
            goal["exploration_target"] = object_key
            append_goal(goal)
        return goals

    def _start_guided_route(self, route_name: str) -> None:
        route = self._active_guided_route(route_name)
        if not route_name.startswith("guided_") or not route:
            self.status["last_message"] = f"Recorrido guiado desconocido: {route_name}."
            self._set_action_state("blocked", self.status["last_message"])
            return
        if self.scenario_name not in {"lab_semantic", "lab_office", "lab_stress"}:
            self.status["last_message"] = (
                "Los recorridos guiados completos requieren el escenario "
                "Semantico, Oficina o Stress, donde todos sus objetivos estan visibles."
            )
            self._set_action_state("blocked", self.status["last_message"])
            return
        self._cancel_navigation(clear_workflow=True)
        self.guided_route_active = True
        self.guided_route_id = route_name
        self.last_completed_guided_route_id = None
        self.guided_route_total = len(route)
        self.guided_route_index = -1
        self.guided_current_waypoint = None
        self.nav_route_name = route_name
        self.nav_queue = deepcopy(route)
        route_public = GUIDED_ROUTE_PUBLIC.get(route_name, {})
        self.status["last_message"] = str(
            route_public.get("start")
            or (
                f"Recorrido guiado iniciado con {self.guided_route_total} objetivos. "
                "Me detendre en cada parada para pedir una decision."
            )
        )
        self._send_next_guided_goal()

    def _continue_guided_route(self) -> None:
        if not bool(getattr(self, "guided_route_active", False)):
            self.status["last_message"] = (
                "No hay un recorrido guiado activo. Inicia una ruta guiada primero."
            )
            self._set_action_state("blocked", self.status["last_message"])
            return
        if getattr(self, "active_nav_goal", None) is not None or bool(
            getattr(self, "nav_request_pending", False)
        ):
            self.status["last_message"] = (
                "El recorrido ya esta navegando hacia el objetivo actual."
            )
            self._set_action_state("navigating", self.status["last_message"])
            return
        if (
            getattr(self, "interaction_approach", None) is not None
            or getattr(self, "interaction_animation", None) is not None
        ):
            self.guided_continue_pending = True
            self.status["last_message"] = (
                "Continuare en cuanto termine la interaccion visible de esta parada."
            )
            self._set_action_state("interacting", self.status["last_message"])
            self._publish_status()
            return
        if not getattr(self, "nav_queue", []):
            route_id = getattr(self, "guided_route_id", None) or "guiado"
            route_public = GUIDED_ROUTE_PUBLIC.get(route_id, {})
            self.status["mode"] = "ready"
            self.status["last_message"] = str(
                route_public.get("completion")
                or "Recorrido guiado completado. Estoy detenido y disponible."
            )
            self.last_completed_guided_route_id = route_id
            self._clear_guided_route()
            self.nav_route_name = None
            self._set_action_state(
                "completed",
                self.status["last_message"],
                action="guided_demo_route",
                suggested_next_actions=[
                    "report_status",
                    "take_snapshot",
                    "return_home",
                    "ask_goal",
                ],
            )
            return
        self.guided_continue_pending = False
        self._send_next_guided_goal()

    def _send_next_guided_goal(self) -> None:
        if not getattr(self, "nav_queue", []):
            self._continue_guided_route()
            return
        self.guided_route_index = int(getattr(self, "guided_route_index", -1)) + 1
        self.guided_current_waypoint = self.nav_queue.pop(0)
        transit_via = self.guided_current_waypoint.get("transit_via")
        if isinstance(transit_via, dict):
            self.guided_transit_active = True
            self.status["last_message"] = (
                "Recorrido guiado: usando el corredor seguro antes del objetivo "
                f"{self.guided_route_index + 1} de {self.guided_route_total}."
            )
            self._send_nav_goal(deepcopy(transit_via))
            return
        self.guided_transit_active = False
        self.status["last_message"] = (
            f"Recorrido guiado: navegando al objetivo "
            f"{self.guided_route_index + 1} de {self.guided_route_total}."
        )
        self._send_nav_goal(deepcopy(self.guided_current_waypoint))

    def _complete_guided_waypoint(self, status: int) -> None:
        waypoint = self.guided_current_waypoint or {}
        prompt = str(
            waypoint.get("guided_prompt")
            or "Objetivo guiado alcanzado. Elige una accion o continua."
        )
        options = list(waypoint.get("guided_options", []))
        suggestions = [
            str(option.get("action"))
            for option in options
            if isinstance(option, dict) and option.get("action")
        ]
        self.status["mode"] = "guided_waiting_choice"
        self.status["last_message"] = prompt
        self.guided_continue_pending = False
        self._set_action_state(
            "awaiting_choice",
            prompt,
            action="guided_demo_route",
            goal=waypoint,
            nav2_status=status,
            suggested_next_actions=suggestions,
        )
        self._publish_dynamic_outputs()
        self._publish_status()

    def _interaction_target(
        self, parameters: dict[str, object]
    ) -> tuple[str | None, dict[str, object] | None, dict[str, object] | None]:
        object_key = self._object_key_for_parameters(parameters)
        if object_key is None:
            return None, None, None
        item = self.visible_interactable_objects.get(object_key)
        if not isinstance(item, dict):
            return None, None, None
        runtime = self.object_runtime.get(object_key)
        if not isinstance(runtime, dict):
            runtime = {
                "x_m": float(item["x_m"]),
                "y_m": float(item["y_m"]),
                "z_offset_m": 0.0,
                "yaw_deg": float(item.get("yaw_deg", 0.0)),
                "held": False,
                "interaction_state": "available",
            }
            self.object_runtime[object_key] = runtime
        if runtime.get("present") is False or bool(runtime.get("removed")):
            return None, None, None
        return object_key, item, runtime

    def _object_navigation_goals(
        self,
        parameters: dict[str, object],
        *,
        action: str | None = None,
        prefer_tuned_goal: bool = False,
    ) -> tuple[str | None, list[dict[str, object]]]:
        object_key, item, runtime = self._interaction_target(parameters)
        if object_key is None or item is None or runtime is None:
            return None, []
        fallback = item.get("approach_goal")
        robot_pose = self.current_pose or (0.0, 0.0)
        object_moved = (
            math.hypot(
                float(runtime["x_m"]) - float(item["x_m"]),
                float(runtime["y_m"]) - float(item["y_m"]),
            )
            > 0.05
        )
        obstacle_footprints: list[tuple[float, float, float]] = []
        for other_key, other_runtime in self.object_runtime.items():
            if (
                other_key == object_key
                or bool(other_runtime.get("held"))
                or other_runtime.get("present") is False
                or bool(other_runtime.get("removed"))
            ):
                continue
            other_item = self.visible_interactable_objects.get(other_key)
            collision = (
                other_item.get("collision") if isinstance(other_item, dict) else None
            )
            if not isinstance(collision, (list, tuple)) or len(collision) < 2:
                continue
            obstacle_footprints.append(
                (
                    float(other_runtime["x_m"]),
                    float(other_runtime["y_m"]),
                    max(float(collision[0]), float(collision[1])) / 2.0,
                )
            )
        for obstacle in getattr(self, "visible_semantic_obstacles", []):
            if not isinstance(obstacle, dict):
                continue
            obstacle_footprints.append(
                (
                    float(obstacle["x_m"]),
                    float(obstacle["y_m"]),
                    max(
                        float(obstacle.get("sx", 0.0)),
                        float(obstacle.get("sy", 0.0)),
                    )
                    / 2.0,
                )
            )
        stand_off_m = (
            interaction_navigation_stand_off_m(action)
            if action is not None
            else OBJECT_NAV_STAND_OFF_M
        )
        candidates = object_approach_candidates(
            robot_pose,
            (float(runtime["x_m"]), float(runtime["y_m"])),
            stand_off_m=stand_off_m,
            fallback_goal=(
                fallback if isinstance(fallback, dict) and not object_moved else None
            ),
            obstacle_footprints=tuple(obstacle_footprints),
            # Nav2 validates the route itself. Requiring a straight escape
            # corridor to the global safe zone here rejected locally valid
            # interaction poses in furnished maps.
            escape_goal=None,
            prefer_fallback=prefer_tuned_goal and not object_moved,
        )
        goals: list[dict[str, object]] = []
        for candidate in candidates:
            if not point_inside_geofence(
                float(candidate["x_m"]), float(candidate["y_m"])
            ):
                continue
            goal: dict[str, object] = dict(candidate)
            goal.update(
                {
                    "label": str(item.get("label") or object_key),
                    "short_label": _compact_label(str(item.get("label") or object_key)),
                    "target_name": object_key,
                    "stand_off_m": stand_off_m,
                }
            )
            goals.append(goal)
        return object_key, goals

    def _object_navigation_goal(
        self,
        parameters: dict[str, object],
        *,
        prefer_tuned_goal: bool = False,
    ) -> tuple[str | None, dict[str, object] | None]:
        object_key, goals = self._object_navigation_goals(
            parameters, prefer_tuned_goal=prefer_tuned_goal
        )
        return object_key, (goals[0] if goals else None)

    def _interaction_distance_m(self, runtime: dict[str, object]) -> float | None:
        if self.current_pose is None:
            return None
        return math.hypot(
            float(runtime["x_m"]) - self.current_pose[0],
            float(runtime["y_m"]) - self.current_pose[1],
        )

    def _start_object_interaction(
        self, action: str, parameters: dict[str, object]
    ) -> None:
        if (
            getattr(self, "interaction_approach", None) is not None
            or getattr(self, "interaction_animation", None) is not None
        ):
            self.status["last_message"] = (
                "Ya hay una aproximacion o contacto en curso. Termino esa accion "
                "antes de repetirla."
            )
            self._set_action_state("blocked", self.status["last_message"])
            self._publish_status()
            return
        target_name = str(parameters.get("target_name", "object"))
        object_class = str(parameters.get("object_class", "unknown"))
        if self.scenario_name == "lab_discovery":
            discovered_key, discovered_item, error = self._resolve_discovery_object(
                parameters
            )
            if discovered_item is None:
                self.status["last_message"] = error or (
                    "No puedo resolver el objeto descubierto para interactuar."
                )
                self._set_action_state("blocked", self.status["last_message"])
                self._publish_status()
                return
            target_name = discovered_key or target_name
            object_class = str(discovered_item.get("object_class") or "unknown")
            if not catalog_allows_interaction(action, discovered_item):
                public_target = _public_token(target_name, "el objeto")
                self.status["last_message"] = (
                    f"No puedo hacer eso con {public_target}. Puedo acercarme, "
                    "describirlo o proponerte una accion compatible."
                )
                self._set_action_state("blocked", self.status["last_message"])
                self._publish_status()
                return
            parameters = {
                **parameters,
                "target_name": target_name,
                "object_class": object_class,
            }
        allowed_classes = {
            "push_object": {"ball", "soft_object"},
            "grasp_object": {"bottle", "soft_object"},
            "press_button": {"button"},
        }
        if object_class not in allowed_classes[action]:
            public_target = _public_token(target_name, "el objeto")
            self.status["last_message"] = (
                f"Esa accion no encaja con {public_target}. Puedo acercarme, "
                "describirlo o proponerte otra opcion."
            )
            self._set_action_state("blocked", self.status["last_message"])
            return

        if not self.guided_route_active:
            cancel_navigation = getattr(self, "_cancel_navigation", None)
            if callable(cancel_navigation):
                cancel_navigation(clear_workflow=True)
        object_key, approach_goals = self._object_navigation_goals(
            parameters, action=action
        )
        if object_key is None or not approach_goals:
            self.status["last_message"] = (
                "No localizo una instancia visible y navegable para esa accion. "
                "Puedo actualizar el inventario y volver a buscarla."
            )
            self._set_action_state(
                "blocked",
                self.status["last_message"],
                suggested_next_actions=["explore_environment", "report_status"],
            )
            self._publish_status()
            return
        parameters = {
            **parameters,
            "target_name": object_key,
            "object_class": object_class,
        }
        if self.guided_route_active:
            self._begin_interaction_approach(action, parameters)
            return

        self.pending_task = {
            "action": action,
            "parameters": dict(parameters),
            "target_name": target_name,
            "object_class": object_class,
            "approach_goals": deepcopy(approach_goals[1:]),
            "navigation_attempt": 1,
            "navigation_deadline": (
                time.monotonic()
                + float(getattr(self, "interaction_navigation_timeout_s", 90.0))
            ),
        }
        self.vision_state["mode"] = f"approaching_for_{action}:{target_name}"
        public_target = _public_token(target_name, "el objeto")
        self.status["last_message"] = (
            f"Me acerco a {public_target} y, cuando esté bien colocado, "
            "realizo la acción."
        )
        self._send_nav_goal(deepcopy(approach_goals[0]))

    def _fail_interaction_navigation_budget(self, *, now: float) -> None:
        task = self.pending_task if isinstance(self.pending_task, dict) else {}
        failed_action = str(task.get("action") or self.active_action)
        public_target = _public_token(task.get("target_name"), "el objeto")
        active_goal = self.active_nav_goal

        self.nav_generation += 1
        self.nav_goal_deadline = 0.0
        self.nav_request_pending = False
        self.nav_request_generation = 0
        self.deferred_nav_goal = None
        self.active_nav_goal = None
        self.nav_cancel_pending = False
        self.nav_cancel_deadline = 0.0
        if active_goal is not None and self._request_nav_cancel(
            active_goal,
            context="presupuesto total de aproximacion agotado",
        ):
            # The incremented generation owns cancellation. Do not retain an
            # interaction lock while waiting for a best-effort acknowledgement.
            self.nav_cancel_pending = False
            self.nav_cancel_deadline = 0.0

        self._publish_zero_twist()
        self._clear_recovery()
        self.nav_queue.clear()
        self.pending_task = None
        self.interaction_approach = None
        self._cancel_interaction_animation()
        self.nav_dwell_until = 0.0
        self.nav_dwell_time_s = 0.0
        self.nav_route_name = None
        if self.guided_route_active:
            self._clear_guided_route()
        self.status["mode"] = "interaction_nav_timeout"
        self.status["last_message"] = (
            f"No encuentro un acceso libre hasta {public_target}. He detenido la "
            "aproximacion y ya puedo aceptar otra orden."
        )
        if self._begin_forced_home_recovery(
            failed_action=failed_action,
            reason=self.status["last_message"],
            nav2_status="interaction_timeout",
        ):
            return
        self._set_action_state(
            "failed",
            self.status["last_message"],
            nav2_status="interaction_timeout",
            suggested_next_actions=["return_home", "report_status", "new_task"],
        )
        self._publish_status()

    def _retry_interaction_navigation(self, nav2_status: object) -> bool:
        task = self.pending_task
        if not isinstance(task, dict) or str(task.get("action")) not in {
            "push_object",
            "grasp_object",
            "press_button",
        }:
            return False
        deadline = float(task.get("navigation_deadline") or 0.0)
        now = time.monotonic()
        if deadline > 0.0 and now >= deadline:
            self._fail_interaction_navigation_budget(now=now)
            return True
        remaining = task.get("approach_goals")
        if not isinstance(remaining, list) or not remaining:
            return False
        next_goal = None
        while remaining and not isinstance(next_goal, dict):
            next_goal = remaining.pop(0)
        if not isinstance(next_goal, dict):
            return False
        attempt = int(task.get("navigation_attempt") or 1) + 1
        task["navigation_attempt"] = attempt
        task["approach_goals"] = remaining
        self.status["mode"] = "interaction_nav_retry"
        self.status["interaction_navigation_retry"] = {
            "attempt": attempt,
            "previous_nav2_status": nav2_status,
            "remaining_candidates": len(remaining),
            "goal": deepcopy(next_goal),
        }
        public_target = _public_token(str(task.get("target_name") or ""), "el objeto")
        self.status["last_message"] = (
            f"Ese acceso a {public_target} no ha quedado libre; pruebo otra "
            "aproximacion con margen para entrar y salir."
        )
        self._set_action_state(
            "navigating",
            self.status["last_message"],
            goal=next_goal,
            nav2_status=nav2_status,
        )
        self._send_nav_goal(deepcopy(next_goal))
        self._publish_status()
        return True

    def _begin_interaction_approach(
        self,
        action: str,
        parameters: dict[str, object],
        *,
        retry_goals: list[dict[str, object]] | None = None,
        navigation_attempt: int = 1,
        navigation_deadline: float = 0.0,
    ) -> None:
        object_key, item, runtime = self._interaction_target(parameters)
        if object_key is None or item is None or runtime is None:
            self.status["last_message"] = (
                "He llegado a la zona, pero el objeto ya no aparece en la escena. "
                "Actualizo el inventario antes de intentarlo de nuevo."
            )
            self._set_action_state(
                "failed",
                self.status["last_message"],
                suggested_next_actions=["explore_environment", "report_status"],
            )
            return
        distance = self._interaction_distance_m(runtime)
        if distance is None or self.current_yaw is None:
            self.status["last_message"] = (
                "Todavia no puedo confirmar que estoy lo bastante cerca del objeto. "
                "No voy a tocarlo a distancia; puedo acercarme de nuevo."
            )
            self._set_action_state("failed", self.status["last_message"])
            return
        reach_m = interaction_reach_m(action)
        if distance > self.sim_contact_max_start_distance:
            self.pending_task = {
                "action": action,
                "parameters": dict(parameters),
                "target_name": object_key,
                "approach_goals": list(retry_goals or []),
                "navigation_attempt": navigation_attempt,
                "navigation_deadline": navigation_deadline,
            }
            if self._retry_interaction_navigation(
                "nav2_stopped_outside_final_approach_envelope"
            ):
                return
            self.pending_task = None
            public_target = _public_token(object_key, "el objeto")
            self.status["interaction_proximity"] = {
                "target": object_key,
                "distance_m": round(distance, 3),
                "required_reach_m": reach_m,
                "verified": False,
                "reason": "nav2_stopped_outside_final_approach_envelope",
            }
            self.status["last_message"] = (
                f"Me he quedado demasiado lejos de {public_target} para interactuar. "
                "Puedo recalcular el acercamiento y volver a intentarlo."
            )
            self._set_action_state(
                "failed",
                self.status["last_message"],
                suggested_next_actions=["find_visual_target", "report_status"],
            )
            return
        if distance <= reach_m + INTERACTION_REACH_TOLERANCE_M:
            self.status["interaction_proximity"] = {
                "target": object_key,
                "distance_m": round(distance, 3),
                "required_reach_m": reach_m,
                "verified": True,
                "source": "simulation_odom",
            }
            self._apply_object_interaction(action, parameters)
            return

        now = time.monotonic()
        travel_m = max(0.0, distance - reach_m)
        self.interaction_approach = {
            "action": action,
            "parameters": dict(parameters),
            "object_key": object_key,
            "started_at": now,
            "deadline": now + min(20.0, max(8.0, travel_m / 0.04 * 2.5)),
            "start_pose": tuple(self.current_pose),
            "max_travel_m": min(1.10, travel_m + 0.25),
            "reach_m": reach_m,
            "last_phase": None,
            "retry_goals": list(retry_goals or []),
            "navigation_attempt": navigation_attempt,
            "navigation_deadline": navigation_deadline,
        }
        self.status["mode"] = "interaction_final_approach"
        public_target = _public_token(object_key, "el objeto")
        self.status["last_message"] = (
            f"Ya estoy cerca de {public_target}. Hago el ultimo ajuste despacio "
            "hasta quedar a distancia de contacto."
        )
        self._set_action_state(
            "navigating",
            self.status["last_message"],
            goal={
                "target_name": object_key,
                "required_reach_m": reach_m,
                "final_approach": True,
            },
        )

    def _start_object_inspection(self, parameters: dict[str, object]) -> None:
        requested_target = any(
            str(parameters.get(key) or "").strip()
            for key in ("target_name", "object_id", "object_class", "color")
        )
        target_key, goals = self._object_navigation_goals(parameters)
        if requested_target and (target_key is None or not goals):
            self.status["last_message"] = (
                "No localizo un unico objeto navegable con esa descripcion. "
                "Puedo mirar alrededor o puedes indicar otro objeto."
            )
            self._set_action_state(
                "blocked",
                self.status["last_message"],
                suggested_next_actions=["explore_environment", "take_snapshot"],
            )
            self._publish_status()
            return
        if target_key is None or not goals:
            target = _public_token(
                parameters.get("target_name") or parameters.get("marker_id"),
                "el objetivo visible",
            )
            self._complete_action(
                "inspect",
                default=(
                    f"He inspeccionado {target} desde la posicion actual y "
                    "he registrado la observacion."
                ),
            )
            return
        self._cancel_navigation(clear_workflow=True)
        self.pending_task = {
            "action": "inspect",
            "target_name": target_key,
        }
        self.vision_state["mode"] = f"approaching_for_inspection:{target_key}"
        self.status["last_message"] = (
            f"Me acerco a {_public_token(target_key, 'el objetivo')} para "
            "inspeccionarlo desde una posicion clara."
        )
        self._send_nav_goal(deepcopy(goals[0]))

    def _fail_interaction_approach(self, message: str, reason: str) -> None:
        approach = self.interaction_approach or {}
        object_key = str(approach.get("object_key") or "")
        self._publish_zero_twist()
        self.interaction_approach = None
        self.status["mode"] = "interaction_approach_failed"
        self.status["interaction_proximity"] = {
            **(
                self.status.get("interaction_proximity")
                if isinstance(self.status.get("interaction_proximity"), dict)
                else {}
            ),
            "target": object_key or None,
            "verified": False,
            "reason": reason,
        }
        retry_goals = approach.get("retry_goals")
        parameters = approach.get("parameters")
        action = str(approach.get("action") or "")
        if isinstance(retry_goals, list) and retry_goals and action:
            self.pending_task = {
                "action": action,
                "parameters": parameters if isinstance(parameters, dict) else {},
                "target_name": object_key,
                "approach_goals": retry_goals,
                "navigation_attempt": int(approach.get("navigation_attempt") or 1),
                "navigation_deadline": float(
                    approach.get("navigation_deadline") or 0.0
                ),
            }
            if self._retry_interaction_navigation(reason):
                return
        self.pending_task = None
        self.status["last_message"] = message
        self._set_action_state(
            "failed",
            message,
            suggested_next_actions=[
                "explore_environment",
                "find_visual_target",
                "report_status",
            ],
        )
        self._publish_status()

    def _tick_interaction_approach(self) -> None:
        approach = self.interaction_approach
        if not isinstance(approach, dict):
            return
        object_key = str(approach.get("object_key") or "")
        runtime = self.object_runtime.get(object_key)
        if not isinstance(runtime, dict):
            self._fail_interaction_approach(
                "El objeto ha desaparecido durante la aproximacion; me detengo sin "
                "simular el contacto.",
                "target_lost",
            )
            return
        if self.current_pose is None or self.current_yaw is None:
            self._fail_interaction_approach(
                "He perdido la odometria durante el ultimo tramo; me detengo antes "
                "de interactuar.",
                "odometry_unavailable",
            )
            return

        now = time.monotonic()
        start_pose = approach.get("start_pose")
        traveled_m = (
            math.dist(tuple(start_pose), self.current_pose)
            if isinstance(start_pose, tuple) and len(start_pose) == 2
            else 0.0
        )
        if now > float(approach.get("deadline") or 0.0):
            self._fail_interaction_approach(
                "No he conseguido cerrar la distancia de contacto a tiempo; me "
                "detengo para recalcular la aproximacion.",
                "contact_approach_timeout",
            )
            return
        if traveled_m > float(approach.get("max_travel_m") or 0.0):
            self._fail_interaction_approach(
                "La aproximacion final ha recorrido mas de lo previsto; me detengo "
                "sin ejecutar la interaccion.",
                "contact_approach_travel_limit",
            )
            return

        command = simulation_contact_approach(
            robot_pose=self.current_pose,
            robot_yaw_rad=self.current_yaw,
            object_pose=(float(runtime["x_m"]), float(runtime["y_m"])),
            reach_m=float(approach["reach_m"]),
            max_linear_mps=self.sim_contact_linear_speed,
            max_angular_radps=self.sim_contact_angular_speed,
        )
        self.status["interaction_proximity"] = {
            "target": object_key,
            "distance_m": round(command.distance_m, 3),
            "required_reach_m": round(float(approach["reach_m"]), 3),
            "heading_error_deg": round(math.degrees(command.heading_error_rad), 1),
            "traveled_m": round(traveled_m, 3),
            "verified": command.reached,
            "source": "simulation_odom",
        }
        if command.reached:
            action = str(approach["action"])
            parameters = approach.get("parameters")
            self._publish_zero_twist()
            self.interaction_approach = None
            self._apply_object_interaction(
                action,
                parameters if isinstance(parameters, dict) else {},
            )
            self._publish_dynamic_outputs()
            self._publish_status()
            return

        lookahead_s = 0.35
        predicted_x = self.current_pose[0] + (
            math.cos(self.current_yaw) * command.linear_mps * lookahead_s
        )
        predicted_y = self.current_pose[1] + (
            math.sin(self.current_yaw) * command.linear_mps * lookahead_s
        )
        if not point_inside_geofence(predicted_x, predicted_y):
            self._fail_interaction_approach(
                "El ultimo tramo alcanzaria el limite del area de trabajo; me "
                "detengo sin tocar el objeto.",
                "geofence_prediction",
            )
            return

        phase = "aligning" if command.linear_mps <= 1e-6 else "closing_distance"
        if approach.get("last_phase") != phase:
            approach["last_phase"] = phase
            public_target = _public_token(object_key, "el objeto")
            self.status["last_message"] = (
                f"Alineo la base con {public_target}."
                if phase == "aligning"
                else f"Avanzo despacio hacia {public_target}; faltan "
                f"{max(0.0, command.distance_m - float(approach['reach_m'])):.2f} m."
            )
            self._set_action_state("navigating", self.status["last_message"])
        twist = Twist()
        twist.linear.x = self._clamp_linear(command.linear_mps)
        twist.angular.z = self._clamp_angular(command.angular_radps)
        self.cmd_vel_pub.publish(twist)

    def _apply_object_interaction(
        self, action: str, parameters: dict[str, object]
    ) -> None:
        object_key, item, runtime = self._interaction_target(parameters)
        if object_key is None or item is None or runtime is None:
            self.status["last_message"] = (
                "No encuentro una instancia visual única para representar la acción. "
                "Puedo actualizar la vista orbital y volver a intentarlo."
            )
            self._set_action_state(
                "blocked",
                self.status["last_message"],
                suggested_next_actions=["explore_environment", "report_status"],
            )
            return
        distance = self._interaction_distance_m(runtime)
        reach_m = interaction_reach_m(action)
        if distance is None or distance > reach_m + INTERACTION_REACH_TOLERANCE_M:
            self.status["interaction_proximity"] = {
                "target": object_key,
                "distance_m": None if distance is None else round(distance, 3),
                "required_reach_m": reach_m,
                "verified": False,
                "reason": "interaction_out_of_reach",
            }
            self.status["last_message"] = (
                "No ejecuto la interaccion porque la base no esta dentro del "
                "alcance verificado del objeto."
            )
            self._set_action_state(
                "failed",
                self.status["last_message"],
                suggested_next_actions=["find_visual_target", "report_status"],
            )
            return
        push_vector = (
            self._push_vector(runtime) if action == "push_object" else (0.0, 0.0)
        )
        if push_vector is None:
            runtime["interaction_state"] = "available"
            self.status["interaction_space"] = {
                "target": object_key,
                "verified": False,
                "reason": "push_corridor_blocked",
            }
            self.status["last_message"] = (
                "No hay espacio libre suficiente para empujar ese objeto sin "
                "acercarlo a un limite u obstaculo. Me quedo detenido y disponible."
            )
            self._set_action_state(
                "failed",
                self.status["last_message"],
                action=action,
                suggested_next_actions=["report_status", "find_visual_target"],
            )
            self._publish_status()
            return
        push_dx, push_dy = push_vector
        self.interaction_generation = getattr(self, "interaction_generation", 0) + 1
        started_at = time.monotonic()
        requires_gazebo_effect = action in GAZEBO_EFFECT_MIN_M
        effect_target = (
            f"{object_key}_plunger" if action == "press_button" else object_key
        )
        self.status["interaction_proximity"] = {
            "target": object_key,
            "distance_m": round(distance, 3),
            "required_reach_m": reach_m,
            "verified": True,
            "source": "simulation_odom",
            "basis": "mobile_base_body_to_target_center",
        }
        self.interaction_animation = {
            "action": action,
            "object_key": object_key,
            "generation": self.interaction_generation,
            "started_at": started_at,
            "start_x_m": float(runtime["x_m"]),
            "start_y_m": float(runtime["y_m"]),
            "start_z_m": float(runtime.get("z_offset_m") or 0.0),
            "push_dx_m": push_dx,
            "push_dy_m": push_dy,
            "last_phase": "accepted",
            "contact_distance_m": distance,
            "contact_reach_m": reach_m,
            "requires_verified_contact": action in {"push_object", "press_button"},
            "requires_gazebo_effect": requires_gazebo_effect,
            "gazebo_effect_target": effect_target,
            "gazebo_effect_min_m": GAZEBO_EFFECT_MIN_M.get(action, 0.0),
            "gazebo_effect_confirmations": 0,
            "gazebo_effect_confirmed": not requires_gazebo_effect,
            "gazebo_effect_last_sequence": -1,
            "gazebo_effect_deadline": (
                started_at
                + interaction_duration_s(action)
                + GAZEBO_EFFECT_CONFIRMATION_TIMEOUT_S
            ),
        }
        runtime["interaction_state"] = "interaction_in_progress"
        self.status["mode"] = "simulated_interaction"
        label = str(item.get("label") or object_key).split(" - ", 1)[0]
        self.status["last_message"] = (
            f"Ya estoy a {distance:.2f} m de {label.lower()}. Ahora verás el "
            "movimiento del brazo y el efecto real en la escena."
        )
        self._set_action_state("interacting", self.status["last_message"])

    def _object_key_for_parameters(self, parameters: dict[str, object]) -> str | None:
        object_id = str(parameters.get("object_id") or "").strip()
        if object_id in self.visible_interactable_objects:
            return object_id
        target = str(parameters.get("target_name") or "").strip().lower()
        object_class = str(parameters.get("object_class") or "").strip().lower()
        color = str(parameters.get("color") or "").strip().lower()
        normalized_target = "_".join(sorted(part for part in target.split("_") if part))
        candidates: list[str] = []
        for key, item in self.visible_interactable_objects.items():
            normalized_key = "_".join(sorted(key.lower().split("_")))
            if target and (
                target == key.lower() or normalized_target == normalized_key
            ):
                return key
            if object_class and str(item.get("object_class") or "") != object_class:
                continue
            item_color = str(item.get("color_name") or "").lower()
            if color and item_color and item_color != color:
                continue
            candidates.append(key)
        return candidates[0] if len(candidates) == 1 else None

    def _push_vector(self, runtime: dict[str, object]) -> tuple[float, float] | None:
        object_x = float(runtime["x_m"])
        object_y = float(runtime["y_m"])
        if self.current_pose is None:
            return None
        dx = object_x - self.current_pose[0]
        dy = object_y - self.current_pose[1]
        norm = math.hypot(dx, dy)
        if norm < 0.05:
            yaw = self.current_yaw or 0.0
            dx, dy, norm = math.cos(yaw), math.sin(yaw), 1.0
        distance = 0.42
        candidate_x = object_x + distance * dx / norm
        candidate_y = object_y + distance * dy / norm
        safely_inside = (
            point_inside_geofence(candidate_x, candidate_y)
            and candidate_x >= float(GEOFENCE_BOUNDS["min_x"]) + 0.18
            and candidate_x <= float(GEOFENCE_BOUNDS["max_x"]) - 0.18
            and candidate_y >= float(GEOFENCE_BOUNDS["min_y"]) + 0.18
            and candidate_y <= float(GEOFENCE_BOUNDS["max_y"]) - 0.18
        )
        if not safely_inside:
            return None

        obstacle_footprints: list[tuple[float, float, float]] = []
        for other_key, other_runtime in self.object_runtime.items():
            if other_runtime is runtime or bool(other_runtime.get("held")):
                continue
            item = getattr(self, "visible_interactable_objects", {}).get(other_key)
            collision = item.get("collision") if isinstance(item, dict) else None
            if not isinstance(collision, (list, tuple)) or len(collision) < 2:
                continue
            obstacle_footprints.append(
                (
                    float(other_runtime["x_m"]),
                    float(other_runtime["y_m"]),
                    max(float(collision[0]), float(collision[1])) / 2.0,
                )
            )
        for obstacle in getattr(self, "visible_semantic_obstacles", []):
            obstacle_footprints.append(
                (
                    float(obstacle["x_m"]),
                    float(obstacle["y_m"]),
                    max(float(obstacle.get("sx", 0.0)), float(obstacle.get("sy", 0.0)))
                    / 2.0,
                )
            )
        translation = (distance * dx / norm, distance * dy / norm)
        if not translation_path_has_clearance(
            (object_x, object_y),
            translation,
            tuple(obstacle_footprints),
            min_clearance_m=0.12,
        ):
            return None
        self.status["interaction_space"] = {
            "target": next(
                (
                    key
                    for key, candidate in self.object_runtime.items()
                    if candidate is runtime
                ),
                None,
            ),
            "verified": True,
            "translation_m": round(distance, 3),
        }
        return translation

    def _held_world_pose(self) -> tuple[float, float, float]:
        if self.current_pose is None:
            return (0.32, 0.0, 0.48)
        yaw = self.current_yaw or 0.0
        return (
            self.current_pose[0] + 0.34 * math.cos(yaw),
            self.current_pose[1] + 0.34 * math.sin(yaw),
            0.48,
        )

    def _interaction_body_contact_verified(self, animation: dict[str, object]) -> bool:
        object_key = str(animation.get("object_key") or "")
        if self.current_pose is None:
            distance = None
            verified = False
        else:
            distance = math.hypot(
                float(animation.get("start_x_m") or 0.0) - self.current_pose[0],
                float(animation.get("start_y_m") or 0.0) - self.current_pose[1],
            )
            reach_m = float(
                animation.get("contact_reach_m")
                or interaction_reach_m(str(animation["action"]))
            )
            initial_distance = float(animation.get("contact_distance_m") or reach_m)
            hold_limit_m = max(
                reach_m + INTERACTION_REACH_TOLERANCE_M,
                initial_distance + INTERACTION_CONTACT_HOLD_HYSTERESIS_M,
            )
            verified = distance <= hold_limit_m
        self.status["interaction_proximity"] = {
            "target": object_key,
            "distance_m": None if distance is None else round(distance, 3),
            "required_reach_m": float(
                animation.get("contact_reach_m")
                or interaction_reach_m(str(animation["action"]))
            ),
            "hold_limit_m": (
                None if self.current_pose is None else round(hold_limit_m, 3)
            ),
            "verified": verified,
            "source": "simulation_odom",
            "basis": "mobile_base_body_to_initial_target_center",
        }
        return verified

    def _record_interaction_gazebo_effect(
        self,
        target: str,
        *,
        effect_m: float | None,
        success: bool,
        generation: int,
        sequence: int,
    ) -> None:
        animation = self.interaction_animation
        if not isinstance(animation, dict) or not bool(
            animation.get("requires_gazebo_effect")
        ):
            return
        if generation != int(animation.get("generation") or -1):
            return
        if target != str(animation.get("gazebo_effect_target") or "") or not success:
            return
        last_sequence = int(animation.get("gazebo_effect_last_sequence") or -1)
        if sequence <= last_sequence:
            return
        animation["gazebo_effect_last_sequence"] = sequence
        threshold = float(animation.get("gazebo_effect_min_m") or 0.0)
        if effect_m is None or float(effect_m) < threshold:
            return
        confirmations = int(animation.get("gazebo_effect_confirmations") or 0) + 1
        animation["gazebo_effect_confirmations"] = confirmations
        animation["gazebo_effect_last_m"] = round(float(effect_m), 4)
        animation["gazebo_effect_confirmed"] = (
            confirmations >= GAZEBO_EFFECT_STABLE_CONFIRMATIONS
        )

    def _fail_interaction_animation(self, message: str, reason: str) -> None:
        animation = self.interaction_animation or {}
        action = str(
            animation.get("action") or getattr(self, "active_action", "unknown")
        )
        object_key = str(animation.get("object_key") or "")
        self.status["interaction_evidence"] = {
            "action": action,
            "target": object_key or None,
            "complete": False,
            "failure_reason": reason,
            "proximity": deepcopy(self.status.get("interaction_proximity")),
            "gazebo_effect_confirmed": bool(animation.get("gazebo_effect_confirmed")),
            "gazebo_effect_confirmations": int(
                animation.get("gazebo_effect_confirmations") or 0
            ),
            "d1_contact_evidence": False,
        }
        self._publish_zero_twist()
        self._cancel_interaction_animation()
        self.interaction_approach = None
        self.pending_task = None
        self.status["mode"] = "interaction_failed"
        self.status["last_message"] = message
        self._set_action_state(
            "failed",
            message,
            action=action,
            suggested_next_actions=["report_status", "find_visual_target"],
        )
        self._publish_dynamic_outputs()
        self._publish_status()

    def _tick_interaction_animation(self) -> None:
        animation = self.interaction_animation
        if not isinstance(animation, dict):
            held_key = str(self.arm_state.get("held_object") or "")
            if held_key in self.object_runtime:
                x_m, y_m, z_m = self._held_world_pose()
                runtime = self.object_runtime[held_key]
                runtime.update({"x_m": x_m, "y_m": y_m, "z_offset_m": z_m})
                current_yaw = getattr(self, "current_yaw", None)
                if current_yaw is not None:
                    runtime["yaw_deg"] = math.degrees(current_yaw)
                self._sync_gazebo_object(held_key)
            return
        action = str(animation["action"])
        object_key = str(animation["object_key"])
        runtime = self.object_runtime.get(object_key)
        if not isinstance(runtime, dict):
            self._fail_interaction_animation(
                "El objetivo ha desaparecido durante la interaccion; cierro la "
                "transaccion sin declarar contacto.",
                "target_lost",
            )
            return
        if bool(animation.get("requires_verified_contact")) and not (
            self._interaction_body_contact_verified(animation)
        ):
            self._fail_interaction_animation(
                "La base ya no mantiene la proximidad corporal necesaria; detengo "
                "la interaccion sin declarar exito.",
                "body_contact_lost",
            )
            return
        now = time.monotonic()
        frame = simulation_interaction_frame(
            action,
            now - float(animation["started_at"]),
        )
        self.arm_state.update({"pose": frame.arm_pose, "gripper": frame.gripper})
        runtime["interaction_state"] = frame.phase
        if action == "push_object":
            runtime["x_m"] = (
                float(animation["start_x_m"])
                + float(animation["push_dx_m"]) * frame.object_translation_progress
            )
            runtime["y_m"] = (
                float(animation["start_y_m"])
                + float(animation["push_dy_m"]) * frame.object_translation_progress
            )
            runtime["z_offset_m"] = 0.0
        elif action == "grasp_object" and frame.phase in {
            "lifting",
            "holding",
            "complete",
        }:
            held_x, held_y, held_z = self._held_world_pose()
            lift_ratio = min(1.0, frame.object_lift_m / 0.24)
            runtime["x_m"] = (
                float(animation["start_x_m"])
                + (held_x - float(animation["start_x_m"])) * lift_ratio
            )
            runtime["y_m"] = (
                float(animation["start_y_m"])
                + (held_y - float(animation["start_y_m"])) * lift_ratio
            )
            runtime["z_offset_m"] = held_z * lift_ratio
            current_yaw = getattr(self, "current_yaw", None)
            if current_yaw is not None:
                runtime["yaw_deg"] = math.degrees(current_yaw)
        elif action == "release_object":
            release_progress = frame.object_release_progress
            runtime["x_m"] = float(animation["start_x_m"])
            runtime["y_m"] = float(animation["start_y_m"])
            runtime["z_offset_m"] = float(animation["start_z_m"]) * (
                1.0 - release_progress
            )
        elif action == "press_button":
            self.button_depression_m = frame.button_depression_m

        self.vision_state["mode"] = f"{action}:{frame.phase}"
        animation["last_phase"] = frame.phase
        gazebo_effect_confirmed = bool(animation.get("gazebo_effect_confirmed"))
        interaction_complete = frame.complete and (
            not bool(animation.get("requires_gazebo_effect")) or gazebo_effect_confirmed
        )
        self.status["interaction_evidence"] = {
            "action": action,
            "target": object_key,
            "phase": frame.phase,
            "progress": round(frame.progress, 3),
            "complete": interaction_complete,
            "proximity": deepcopy(self.status.get("interaction_proximity")),
            "rviz_kinematic": True,
            "orbital_gazebo_visible": True,
            "gazebo_entity_state": dict(self.gazebo_entity_updates),
            "gazebo_effect_required": bool(animation.get("requires_gazebo_effect")),
            "gazebo_effect_confirmed": gazebo_effect_confirmed,
            "gazebo_effect_confirmations": int(
                animation.get("gazebo_effect_confirmations") or 0
            ),
            "gazebo_effect_required_confirmations": (
                GAZEBO_EFFECT_STABLE_CONFIRMATIONS
                if bool(animation.get("requires_gazebo_effect"))
                else 0
            ),
            "d1_contact_evidence": False,
        }
        self._sync_gazebo_object(object_key)
        if action == "press_button":
            self._sync_gazebo_button_plunger(object_key)
        if not frame.complete:
            return
        if bool(animation.get("requires_gazebo_effect")) and not bool(
            animation.get("gazebo_effect_confirmed")
        ):
            if now >= float(animation.get("gazebo_effect_deadline") or 0.0):
                self._fail_interaction_animation(
                    "Gazebo no ha confirmado un efecto visible y estable dentro del "
                    "tiempo permitido; libero la interaccion sin declarar exito.",
                    "gazebo_effect_timeout",
                )
                return
            if not bool(animation.get("gazebo_wait_announced")):
                animation["gazebo_wait_announced"] = True
                self.status["mode"] = "awaiting_gazebo_effect"
                self.status["last_message"] = (
                    "El gesto visual ha terminado; espero la confirmacion estable "
                    "del efecto en Gazebo antes de cerrar la accion."
                )
                self._set_action_state("interacting", self.status["last_message"])
            return

        self.status["interaction_evidence"].update(
            {
                "complete": True,
                "gazebo_effect_confirmed": bool(
                    animation.get("gazebo_effect_confirmed")
                ),
                "gazebo_effect_confirmations": int(
                    animation.get("gazebo_effect_confirmations") or 0
                ),
            }
        )

        if action == "grasp_object":
            runtime.update(
                {
                    "held": True,
                    "interaction_state": "held",
                    "pose_revision": int(animation.get("generation") or 0),
                }
            )
            self.arm_state["held_object"] = object_key
        elif action == "release_object":
            runtime.update(
                {
                    "held": False,
                    "interaction_state": "available",
                    "z_offset_m": 0.0,
                    "pose_revision": int(animation.get("generation") or 0),
                }
            )
            self.arm_state["held_object"] = None
        else:
            runtime.update(
                {
                    "held": False,
                    "interaction_state": "available",
                    "pose_revision": int(animation.get("generation") or 0),
                }
            )
        self.button_depression_m = 0.0
        if action == "press_button":
            self._sync_gazebo_button_plunger(object_key)
        self.interaction_generation = (
            max(
                getattr(self, "interaction_generation", 0),
                int(animation.get("generation") or 0),
            )
            + 1
        )
        self.interaction_animation = None
        self.interaction_approach = None
        self.pending_task = None
        self.status["mode"] = "ready"
        self._publish_orbital_perception()
        if self.guided_route_active and self.guided_continue_pending:
            self.guided_continue_pending = False
            self.status["last_message"] = (
                "Interaccion completada. Continuo con el siguiente objetivo guiado."
            )
            self._send_next_guided_goal()
        else:
            self._complete_action(str(animation.get("completion_action") or action))
        self._publish_dynamic_outputs()
        self._publish_status()

    def _sync_gazebo_object(self, object_key: str) -> None:
        if not self.gazebo_state_client.service_is_ready():
            self.gazebo_entity_updates.update(
                {
                    "available": False,
                    "last_target": object_key,
                    "last_success": None,
                    "last_message": (
                        "Gazebo no expone todavía el servicio cinemático; "
                        "la evidencia sigue visible en RViz."
                    ),
                }
            )
            return
        runtime = self.object_runtime.get(object_key)
        item = self.visible_interactable_objects.get(object_key)
        if not isinstance(runtime, dict) or not isinstance(item, dict):
            return
        request = SetEntityState.Request()
        request.state.name = f"tfg_object_{object_key}"
        request.state.reference_frame = "world"
        # Generated object links already contain their scenario pose. Move the
        # model by the runtime delta so Gazebo does not apply that pose twice.
        request.state.pose.position.x = float(runtime["x_m"]) - float(item["x_m"])
        request.state.pose.position.y = float(runtime["y_m"]) - float(item["y_m"])
        request.state.pose.position.z = float(runtime.get("z_offset_m") or 0.0)
        request.state.pose.orientation.w = 1.0
        expected_pose = (
            float(request.state.pose.position.x),
            float(request.state.pose.position.y),
            float(request.state.pose.position.z),
        )
        animation = getattr(self, "interaction_animation", None)
        origin_pose = (
            (
                float(animation.get("start_x_m") or 0.0) - float(item["x_m"]),
                float(animation.get("start_y_m") or 0.0) - float(item["y_m"]),
                float(animation.get("start_z_m") or 0.0),
            )
            if isinstance(animation, dict)
            else expected_pose
        )
        effect_context = self._gazebo_effect_request_context(
            object_key,
            expected_pose,
            origin_pose=origin_pose,
        )
        future = self.gazebo_state_client.call_async(request)
        future.add_done_callback(
            lambda completed, key=object_key, context=effect_context: (
                self._record_gazebo_update(
                    key,
                    completed,
                    effect_context=context,
                )
            )
        )

    @staticmethod
    def _button_press_offset(
        item: dict[str, object], depression_m: float
    ) -> tuple[float, float]:
        """Translate into the panel along its authored face normal."""

        yaw = math.radians(float(item.get("yaw_deg", 0.0)))
        # The plunger protrudes on local +Y. Pressing moves along local -Y.
        return (
            math.sin(yaw) * float(depression_m),
            -math.cos(yaw) * float(depression_m),
        )

    def _sync_gazebo_button_plunger(self, object_key: str) -> None:
        if not self.gazebo_state_client.service_is_ready():
            return
        item = self.visible_interactable_objects.get(object_key)
        if (
            not isinstance(item, dict)
            or str(item.get("object_class") or "") != "button"
        ):
            return
        request = SetEntityState.Request()
        request.state.name = f"tfg_object_{object_key}_plunger"
        request.state.reference_frame = "world"
        # The entity embeds its world pose. SetEntityState receives only the
        # press-depth delta, rotated to the panel normal; z and tangent stay zero.
        press_x, press_y = self._button_press_offset(
            item, float(self.button_depression_m)
        )
        request.state.pose.position.x = press_x
        request.state.pose.position.y = press_y
        request.state.pose.orientation.w = 1.0
        effect_target = f"{object_key}_plunger"
        expected_pose = (
            float(request.state.pose.position.x),
            float(request.state.pose.position.y),
            float(request.state.pose.position.z),
        )
        effect_context = self._gazebo_effect_request_context(
            effect_target,
            expected_pose,
            origin_pose=(0.0, 0.0, 0.0),
        )
        future = self.gazebo_state_client.call_async(request)
        future.add_done_callback(
            lambda completed, target=effect_target, context=effect_context: (
                self._record_gazebo_update(
                    target,
                    completed,
                    effect_context=context,
                )
            )
        )

    def _gazebo_effect_request_context(
        self,
        target: str,
        expected_pose: tuple[float, float, float],
        *,
        origin_pose: tuple[float, float, float] | None = None,
    ) -> dict[str, object] | None:
        animation = getattr(self, "interaction_animation", None)
        if (
            not isinstance(animation, dict)
            or not bool(animation.get("requires_gazebo_effect"))
            or target != str(animation.get("gazebo_effect_target") or "")
        ):
            return None
        self.gazebo_update_sequence = getattr(self, "gazebo_update_sequence", 0) + 1
        if origin_pose is None:
            item = getattr(self, "visible_interactable_objects", {}).get(target)
            if isinstance(item, dict):
                origin_pose = (
                    float(animation.get("start_x_m") or 0.0)
                    - float(item.get("x_m") or 0.0),
                    float(animation.get("start_y_m") or 0.0)
                    - float(item.get("y_m") or 0.0),
                    float(animation.get("start_z_m") or 0.0),
                )
            elif target.endswith("_plunger"):
                origin_pose = (0.0, 0.0, 0.0)
            else:
                origin_pose = (
                    float(animation.get("start_x_m") or 0.0),
                    float(animation.get("start_y_m") or 0.0),
                    float(animation.get("start_z_m") or 0.0),
                )
        return {
            "generation": int(animation.get("generation") or -1),
            "sequence": self.gazebo_update_sequence,
            "expected_pose": expected_pose,
            "origin_pose": origin_pose,
        }

    def _record_gazebo_update(
        self,
        object_key: str,
        future: Any,
        *,
        effect_context: dict[str, object] | None = None,
    ) -> None:
        try:
            response = future.result()
            success = bool(response is not None and response.success)
            # gazebo_msgs/srv/SetEntityState.Response in ROS2 Humble exposes
            # only ``success``. Some test doubles and older APIs also expose a
            # diagnostic string, so consume it when present without turning a
            # successful real response into an AttributeError.
            message = str(getattr(response, "status_message", "") or "")
        except Exception as exc:  # pragma: no cover - depends on Gazebo runtime
            success = False
            message = str(exc)
        self.gazebo_entity_updates.update(
            {
                "available": True,
                "last_target": object_key,
                "last_success": success,
                "last_message": message
                or ("Estado aplicado." if success else "Falló el cambio de estado."),
            }
        )
        if not success or not isinstance(effect_context, dict):
            return
        readback_client = getattr(self, "gazebo_readback_client", None)
        if readback_client is None or not readback_client.service_is_ready():
            self.gazebo_entity_updates["last_message"] = (
                "Estado solicitado; falta la lectura autoritativa de Gazebo."
            )
            return
        request = GetEntityState.Request()
        request.name = f"tfg_object_{object_key}"
        request.reference_frame = "world"
        readback = readback_client.call_async(request)
        readback.add_done_callback(
            lambda completed, target=object_key, context=effect_context: (
                self._record_gazebo_readback(target, completed, context=context)
            )
        )

    def _record_gazebo_readback(
        self,
        target: str,
        future: Any,
        *,
        context: dict[str, object],
    ) -> None:
        try:
            response = future.result()
            success = bool(response is not None and response.success)
            point = response.state.pose.position if success else None
            actual_pose = (
                (float(point.x), float(point.y), float(point.z))
                if point is not None
                else None
            )
        except Exception as exc:  # pragma: no cover - depends on Gazebo runtime
            success = False
            actual_pose = None
            self.gazebo_entity_updates["last_message"] = str(exc)
        expected_pose = context.get("expected_pose")
        origin_pose = context.get("origin_pose")
        if (
            not success
            or actual_pose is None
            or not isinstance(expected_pose, tuple)
            or not isinstance(origin_pose, tuple)
            or len(expected_pose) != 3
            or len(origin_pose) != 3
            or not all(math.isfinite(value) for value in actual_pose)
            or not all(math.isfinite(float(value)) for value in expected_pose)
            or not all(math.isfinite(float(value)) for value in origin_pose)
        ):
            self.gazebo_entity_updates["last_message"] = (
                "Gazebo no devolvio una pose finita y verificable."
            )
            return
        pose_error_m = math.dist(actual_pose, expected_pose)
        self.gazebo_entity_updates["readback_error_m"] = round(pose_error_m, 4)
        if (
            not math.isfinite(pose_error_m)
            or pose_error_m > GAZEBO_READBACK_POSE_TOLERANCE_M
        ):
            self.gazebo_entity_updates["last_message"] = (
                "Gazebo devolvio una pose distinta a la solicitada; no confirmo el "
                "efecto fisico."
            )
            return
        effect_m = math.dist(actual_pose, origin_pose)
        if not math.isfinite(effect_m):
            self.gazebo_entity_updates["last_message"] = (
                "Gazebo devolvio un desplazamiento no finito; no confirmo el efecto."
            )
            return
        self.gazebo_entity_updates["last_message"] = "Estado verificado en Gazebo."
        self._record_interaction_gazebo_effect(
            target,
            effect_m=effect_m,
            success=True,
            generation=int(context.get("generation") or -1),
            sequence=int(context.get("sequence") or -1),
        )

    def _next_discovery_inventory_revision(self) -> str:
        candidate = datetime.now(timezone.utc)
        if self.discovery_inventory_revision is not None:
            previous = datetime.fromisoformat(self.discovery_inventory_revision)
            if candidate <= previous:
                candidate = previous + timedelta(microseconds=1)
        revision = candidate.isoformat(timespec="microseconds")
        self.discovery_inventory_revision = revision
        return revision

    def _publish_orbital_perception(self) -> dict[str, object]:
        """Refresh inventory and health without rotating the simulated base."""

        image_age_s = (
            None
            if self.latest_orbital_image is None
            else max(0.0, time.monotonic() - self.latest_orbital_image_received_at)
        )
        camera_fresh = (
            image_age_s is not None
            and math.isfinite(image_age_s)
            and image_age_s <= ORBITAL_IMAGE_HEALTH_TTL_S
        )
        reason = (
            "" if camera_fresh else "La camara orbital no entrega un frame reciente."
        )
        inventory = self._publish_discovery_inventory(
            available=camera_fresh,
            scan_state="orbital_live" if camera_fresh else "camera_unavailable",
            reason=reason,
        )
        self.discovery_scan_complete = camera_fresh
        detections = inventory.get("detections")
        detection_count = len(detections) if isinstance(detections, list) else 0
        payload = simulation_perception_health_payload(
            updated_at=str(inventory.get("updated_at") or utc_now_iso()),
            scenario=self.scenario_name,
            orbital_image_age_s=image_age_s,
            detection_count=detection_count,
        )
        msg = String()
        msg.data = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        self.perception_health_pub.publish(msg)
        self.perception_heartbeat_deadline = (
            time.monotonic() + self.perception_heartbeat_period_s
        )
        return inventory

    def _discovery_entity_overrides(self) -> dict[str, dict[str, object]]:
        """Expose the current movable-object snapshot to environment discovery."""

        overrides: dict[str, dict[str, object]] = {}
        visible = getattr(self, "visible_interactable_objects", {})
        runtime_state = getattr(self, "object_runtime", {})
        if not isinstance(visible, dict) or not isinstance(runtime_state, dict):
            return overrides
        for object_key, item in visible.items():
            runtime = runtime_state.get(object_key)
            if not isinstance(item, dict) or not isinstance(runtime, dict):
                continue
            present = runtime.get("present") is not False and not bool(
                runtime.get("removed")
            )
            override: dict[str, object] = {
                "present": present,
                "x_m": float(runtime.get("x_m", item.get("x_m", 0.0))),
                "y_m": float(runtime.get("y_m", item.get("y_m", 0.0))),
                "yaw_deg": float(runtime.get("yaw_deg", item.get("yaw_deg", 0.0))),
                "held": bool(runtime.get("held", False)),
                "interaction_state": str(
                    runtime.get("interaction_state") or "available"
                ),
                "pose_revision": int(
                    runtime.get(
                        "pose_revision",
                        getattr(self, "interaction_generation", 0),
                    )
                    or 0
                ),
            }
            if present and not bool(runtime.get("held")):
                _, goals = self._object_navigation_goals(
                    {
                        "target_name": str(object_key),
                        "object_class": str(item.get("object_class") or ""),
                        "color": str(item.get("color_name") or ""),
                    }
                )
                override["approach_goal"] = deepcopy(goals[0]) if goals else None
            else:
                override["approach_goal"] = None
            overrides[str(object_key)] = override
        return overrides

    def _publish_discovery_inventory(
        self,
        *,
        available: bool = True,
        scan_state: str = "ready",
        reason: str = "",
    ) -> dict[str, object]:
        revision = self._next_discovery_inventory_revision()
        if available:
            self.discovery_scan_complete = True
            robot_pose = getattr(self, "current_pose", None)
            current_yaw = getattr(self, "current_yaw", None)
            robot_yaw_deg = (
                math.degrees(current_yaw)
                if current_yaw is not None and math.isfinite(current_yaw)
                else None
            )
            inventory = discovery_inventory_for_scenario(
                self.scenario_name,
                robot_x_m=robot_pose[0] if robot_pose is not None else None,
                robot_y_m=robot_pose[1] if robot_pose is not None else None,
                robot_yaw_deg=robot_yaw_deg,
                # The orbital camera covers the complete simulated laboratory.
                max_range_m=20.0,
                updated_at=revision,
                entity_overrides=self._discovery_entity_overrides(),
            )
            inventory.update(
                {
                    "mode": "orbital_simulated_inventory",
                    "source": "simulated_orbital_camera_ground_truth",
                    "scan_state": scan_state,
                    "reason": reason,
                    "camera": {
                        "primary": "external_orbital",
                        "robot_camera_role": "auxiliary",
                        "base_rotation_required": False,
                    },
                }
            )
            scan_origin = inventory.get("scan_origin")
            origin_x = (
                float(scan_origin.get("x_m", 0.0))
                if isinstance(scan_origin, dict)
                else 0.0
            )
            origin_y = (
                float(scan_origin.get("y_m", 0.0))
                if isinstance(scan_origin, dict)
                else 0.0
            )
            origin_yaw_deg = (
                float(scan_origin.get("yaw_deg", 0.0))
                if isinstance(scan_origin, dict)
                else 0.0
            )
            detections = inventory.get("detections")
            if isinstance(detections, list):
                for detection in detections:
                    if not isinstance(detection, dict):
                        continue
                    runtime = self.object_runtime.get(str(detection.get("object_id")))
                    if not isinstance(runtime, dict):
                        continue
                    x_m = float(runtime["x_m"])
                    y_m = float(runtime["y_m"])
                    global_bearing_deg = math.degrees(
                        math.atan2(y_m - origin_y, x_m - origin_x)
                    )
                    relative_bearing_rad = math.radians(
                        global_bearing_deg - origin_yaw_deg
                    )
                    relative_bearing_deg = math.degrees(
                        math.atan2(
                            math.sin(relative_bearing_rad),
                            math.cos(relative_bearing_rad),
                        )
                    )
                    detection.update(
                        {
                            "x_m": round(x_m, 3),
                            "y_m": round(y_m, 3),
                            "distance_m": round(
                                math.hypot(x_m - origin_x, y_m - origin_y), 3
                            ),
                            "bearing_deg": round(relative_bearing_deg, 1),
                            "interaction_state": str(
                                runtime.get("interaction_state") or "available"
                            ),
                            "held": bool(runtime.get("held", False)),
                            "observed_in_current_frame": True,
                        }
                    )
        else:
            self.discovery_scan_complete = False
            inventory = invalidated_discovery_inventory_for_scenario(
                self.scenario_name,
                updated_at=revision,
                scan_state=scan_state,
                reason=reason,
            )
        msg = String()
        msg.data = json.dumps(inventory, ensure_ascii=False, sort_keys=True)
        self.discovery_pub.publish(msg)
        detections = inventory.get("detections", [])
        if not isinstance(detections, list):
            detections = []
        self.status["environment_inventory"] = {
            "scenario": self.scenario_name,
            "available": inventory.get("available") is True,
            "updated_at": revision,
            "scan_state": inventory.get("scan_state"),
            "detections": len(detections),
            "objects": [
                {
                    "object_id": str(item.get("object_id")),
                    "object_class": str(item.get("object_class")),
                    "color": str(item.get("color")),
                    "distance_m": item.get("distance_m"),
                }
                for item in detections
                if isinstance(item, dict)
            ],
        }
        return inventory

    @staticmethod
    def _target_color_hint(target_name: str, color: str = "") -> str:
        if color and color != "None":
            return color
        hints = {
            "orange": "orange",
            "green": "green",
            "blue": "blue",
            "red": "red",
            "naranja": "orange",
            "verde": "green",
            "azul": "blue",
            "rojo": "red",
        }
        lowered = target_name.lower()
        for token, value in hints.items():
            if token in lowered:
                return value
        return ""

    def _resolve_discovery_object(
        self, parameters: dict[str, object]
    ) -> tuple[str | None, dict[str, object] | None, str | None]:
        if self.scenario_name == "lab_discovery" and not self.discovery_scan_complete:
            return (
                None,
                None,
                "Necesito actualizar la vista orbital antes de seleccionar ese objeto.",
            )
        object_id = str(parameters.get("object_id") or "").strip()
        if object_id:
            selected = self.visible_interactable_objects.get(object_id)
            if selected is not None:
                return object_id, selected, None
            return (
                None,
                None,
                "El object_id seleccionado ya no existe en el inventario descubierto.",
            )
        object_class = str(parameters.get("object_class") or "").strip()
        target_name = str(parameters.get("target_name") or "").strip()
        color = self._target_color_hint(target_name, str(parameters.get("color") or ""))
        candidates: list[tuple[str, dict[str, object]]] = []
        for key, item in self.visible_interactable_objects.items():
            if object_class and str(item.get("object_class")) != object_class:
                continue
            if color and str(item.get("color_name")) != color:
                continue
            candidates.append((key, item))

        if len(candidates) == 1:
            key, item = candidates[0]
            return key, item, None
        if len(candidates) > 1:
            options = ", ".join(
                f"{item.get('label', key)} ({item.get('color_name', 'sin color')})"
                for key, item in candidates
            )
            return None, None, f"Referencia ambigua: he encontrado {options}."
        return None, None, "No he encontrado ese objeto en el inventario descubierto."

    def _emergency_abort_to_safe_zone(self) -> None:
        # The emergency transaction is ordered: settle every actuator first,
        # then request a fresh safe-zone goal after Nav2 cancellation clears.
        self._stop()
        self.status.update(
            {
                "mode": "emergency_abort",
                "last_message": "Abort prioritario: STOP y ruta a zona segura.",
            }
        )
        self._set_action_state("preempting", self.status["last_message"])
        # Repliegue con puntos de reserva: si la ruta directa a zona segura esta
        # bloqueada, prueba alternativas; nunca se queda colgado en 'failed'.
        self._begin_recovery_nav(
            SAFE_ZONE_FALLBACKS,
            action="emergency_abort_to_safe_zone",
        )

    def _publish_zero_twist(self) -> None:
        self.cmd_vel_pub.publish(Twist())

    def _clamp_linear(self, value: float) -> float:
        return max(-self.max_linear_speed, min(self.max_linear_speed, value))

    def _clamp_angular(self, value: float) -> float:
        return max(-self.max_angular_speed, min(self.max_angular_speed, value))

    def _clamp_twist(self, twist: Twist) -> Twist:
        clamped = Twist()
        clamped.linear.x = self._clamp_linear(float(twist.linear.x))
        clamped.linear.y = self._clamp_linear(float(twist.linear.y))
        clamped.angular.z = self._clamp_angular(float(twist.angular.z))
        return clamped

    def _manual_motion_allowed(self, distance_m: float) -> bool:
        if self.current_pose is None or self.current_yaw is None:
            return True
        target_x = self.current_pose[0] + math.cos(self.current_yaw) * distance_m
        target_y = self.current_pose[1] + math.sin(self.current_yaw) * distance_m
        return point_inside_geofence(target_x, target_y)

    def _near_geofence_boundary(self, x_m: float, y_m: float) -> bool:
        return (
            x_m - GEOFENCE_BOUNDS["min_x"] < self.geofence_margin_m
            or GEOFENCE_BOUNDS["max_x"] - x_m < self.geofence_margin_m
            or y_m - GEOFENCE_BOUNDS["min_y"] < self.geofence_margin_m
            or GEOFENCE_BOUNDS["max_y"] - y_m < self.geofence_margin_m
        )

    def _force_geofence_stop(self, message: str) -> None:
        if self.geofence_stop_engaged:
            return
        self.geofence_stop_engaged = True
        self._cancel_navigation(clear_workflow=True)
        self.motion_twist = None
        self.motion_kind = None
        self._publish_zero_twist()
        self.status.update({"mode": "geofence_stop", "last_message": message})
        self._set_action_state("emergency_stopped", message)
        self._publish_status()

    def _request_nav_cancel(self, goal_handle: Any, *, context: str) -> bool:
        try:
            goal_handle.cancel_goal_async()
        except Exception as exc:  # noqa: BLE001 - DDS cancellation may fail inline.
            logger_factory = getattr(self, "get_logger", None)
            if callable(logger_factory):
                logger_factory().warn(f"No se pudo cancelar Nav2 ({context}): {exc}")
            return False
        return True

    def _watch_canceled_nav_terminal(
        self,
        goal_handle: Any,
        *,
        source_generation: int,
        owner_generation: int,
        result_future: Any | None = None,
    ) -> bool:
        """Release a deferred goal only after the canceled Nav2 goal is terminal."""

        if result_future is None:
            get_result = getattr(goal_handle, "get_result_async", None)
            if not callable(get_result):
                return False
            try:
                result_future = get_result()
            except Exception as exc:  # noqa: BLE001 - DDS result request may fail.
                logger_factory = getattr(self, "get_logger", None)
                if callable(logger_factory):
                    logger_factory().warn(
                        f"No se pudo observar el cierre de Nav2: {exc}"
                    )
                return False
        add_done_callback = getattr(result_future, "add_done_callback", None)
        if not callable(add_done_callback):
            return False
        add_done_callback(
            lambda result, source=source_generation, owner=owner_generation: self._goal_result_callback(
                result,
                source,
                cancel_owner_generation=owner,
            )
        )
        return True

    def _settle_nav_preemption(
        self,
        owner_generation: int,
        *,
        watchdog_expired: bool = False,
    ) -> bool:
        """Atomically close one cancellation handoff and dispatch its successor."""

        configured_owner = int(getattr(self, "nav_cancel_owner_generation", 0) or 0)
        if owner_generation != int(getattr(self, "nav_generation", 0)):
            return False
        if configured_owner not in {0, owner_generation}:
            return False

        self.active_nav_goal = None
        self.active_nav_goal_generation = 0
        self.active_nav_result_future = None
        self.nav_cancel_pending = False
        self.nav_cancel_deadline = 0.0
        self.nav_cancel_owner_generation = 0
        self.nav_cancel_source_generation = 0
        self.nav_request_pending = False
        self.nav_request_generation = 0
        deferred_goal = self.deferred_nav_goal
        self.deferred_nav_goal = None
        if deferred_goal is not None:
            self.status["last_message"] = (
                "El desplazamiento anterior ya esta cerrado. "
                "Continuo con la nueva indicacion."
            )
            self._dispatch_nav_goal(deferred_goal)
            return True
        if not watchdog_expired:
            return True

        self.status["mode"] = "ready"
        self.status["last_message"] = (
            "Cancelacion completada por tiempo limite; listo para otra orden."
        )
        self._publish_zero_twist()
        action_state = getattr(self, "current_action_state", None)
        phase = str(
            action_state.get("phase") if isinstance(action_state, dict) else "idle"
        )
        if phase in BUSY_PHASES:
            self._set_action_state(
                "canceled",
                self.status["last_message"],
                suggested_next_actions=["report_status", "ask_goal"],
            )
        self._publish_status()
        return True

    def _cancel_navigation(self, clear_workflow: bool = True) -> None:
        previous_generation = int(getattr(self, "nav_generation", 0))
        active_goal = getattr(self, "active_nav_goal", None)
        request_pending = bool(getattr(self, "nav_request_pending", False))
        source_generation = int(
            getattr(self, "active_nav_goal_generation", 0)
            or getattr(self, "nav_request_generation", 0)
            or previous_generation
        )
        active_result_future = getattr(self, "active_nav_result_future", None)
        self.nav_generation = previous_generation + 1
        owner_generation = self.nav_generation
        self.deferred_nav_goal = None
        self.nav_goal_deadline = 0.0
        self.nav_progress_pose = None
        self.nav_progress_yaw = None
        self.nav_progress_at = 0.0
        had_navigation = active_goal is not None or request_pending
        self.nav_request_pending = False
        self.nav_request_generation = 0
        if had_navigation:
            self.nav_cancel_pending = True
            self.nav_cancel_owner_generation = owner_generation
            self.nav_cancel_source_generation = source_generation
            self.nav_cancel_deadline = time.monotonic() + float(
                getattr(self, "nav_cancel_timeout_s", 5.0)
            )
            self._publish_zero_twist()
            terminal_tracked = False
            if active_goal is not None:
                self.active_nav_goal = None
                self.active_nav_goal_generation = 0
                self.active_nav_result_future = None
                terminal_tracked = self._watch_canceled_nav_terminal(
                    active_goal,
                    source_generation=source_generation,
                    owner_generation=owner_generation,
                    result_future=active_result_future,
                )
                self._request_nav_cancel(
                    active_goal,
                    context="cancelacion solicitada por HRI",
                )
            if bool(getattr(self, "cancel_navigation_emits_terminal_state", True)):
                # Compatibility for isolated legacy doubles. The production
                # adapter publishes the terminal state from the owning action.
                self._set_action_state("canceled", "Cancelando navegacion activa.")
            elif not terminal_tracked and not request_pending:
                # The generation fence makes stale callbacks harmless, so a
                # minimal test double without result futures cannot lock the
                # next task. Production goals always retain the terminal fence.
                self.nav_cancel_pending = False
                self.nav_cancel_deadline = 0.0
                self.nav_cancel_owner_generation = 0
                self.nav_cancel_source_generation = 0
        else:
            self.nav_cancel_pending = False
            self.nav_cancel_deadline = 0.0
            self.nav_cancel_owner_generation = 0
            self.nav_cancel_source_generation = 0
        if clear_workflow:
            self._clear_recovery()
            self.nav_queue = []
            self.pending_task = None
            self.pending_execution_result = None
            self.pending_execution_deadline = 0.0
            self.interaction_approach = None
            self._cancel_interaction_animation()
            self.nav_dwell_until = 0.0
            self.nav_dwell_time_s = 0.0
            self.nav_route_name = None
            self.pending_orbital_refresh_deadline = 0.0
            self.pending_discovery_scan = False
            self.snapshot_target_key = None
            self._clear_guided_route()

    def _send_next_goal(self) -> None:
        self.nav_dwell_until = 0.0
        if self.nav_queue:
            self._send_nav_goal(self.nav_queue.pop(0))
        else:
            completed_action = self.active_action
            if completed_action == "explore_environment":
                self._finish_navigation_exploration()
                return
            self.nav_route_name = None
            self.status["mode"] = "ready"
            self._complete_action(
                completed_action,
                default="He terminado el recorrido y estoy detenido.",
            )
            self._publish_status()

    def _continue_exploration_after_failure(self, reason: object) -> bool:
        if self.nav_route_name != "exploration":
            return False
        failures = self.status.setdefault("exploration_skipped_goals", [])
        if isinstance(failures, list):
            failures.append(
                {
                    "goal": deepcopy(self.status.get("last_goal")),
                    "reason": str(reason),
                }
            )
        self.status["last_message"] = (
            "Ese objetivo no es alcanzable ahora; lo omito y continuo la "
            "exploracion finita."
        )
        self._set_action_state("navigating", self.status["last_message"])
        self._send_next_goal()
        return True

    def _record_exploration_arrival(self) -> str | None:
        if self.nav_route_name != "exploration":
            return None
        goal = self.status.get("last_goal")
        if not isinstance(goal, dict):
            return None
        target_key = str(goal.get("exploration_target") or "").strip()
        raw_label = (
            target_key
            or str(
                goal.get("zone_type") or goal.get("label") or "punto de observacion"
            ).strip()
        )
        public_label = _public_token(raw_label, "el punto de observacion")
        visited = self.status.setdefault("exploration_visited_targets", [])
        if isinstance(visited, list) and raw_label not in visited:
            visited.append(raw_label)
        if target_key:
            self.vision_state["mode"] = f"exploration_observed:{target_key}"
            return (
                f"He llegado hasta {public_label}. "
                "Continuo con el siguiente punto de la exploracion."
            )
        return f"He llegado hasta {public_label}. " "Continuo con la exploracion."

    def _exploration_completion_message(self) -> str:
        visited = self.status.get("exploration_visited_targets")
        visit_count = len(visited) if isinstance(visited, list) else 0
        visit_unit = "punto" if visit_count == 1 else "puntos"
        object_labels = [
            _public_token(key, "el objeto")
            for key, runtime in self.object_runtime.items()
            if isinstance(runtime, dict) and not bool(runtime.get("held"))
        ]
        if object_labels:
            visible_summary = ", ".join(object_labels[:4])
            if len(object_labels) > 4:
                visible_summary += f" y {len(object_labels) - 4} objetos mas"
            return (
                f"He terminado la exploracion tras visitar {visit_count} {visit_unit}. "
                f"Tengo localizados {len(object_labels)} objetos: {visible_summary}. "
                "Puedes pedirme que me acerque, inspeccione o fotografie uno."
            )
        return (
            f"He terminado la exploracion tras visitar {visit_count} {visit_unit}. "
            "No tengo objetos disponibles para interactuar en este escenario."
        )

    def _finish_navigation_exploration(self) -> bool:
        """Close exploration only after a reached goal and fresh perception."""

        visited = self.status.get("exploration_visited_targets")
        visit_count = len(visited) if isinstance(visited, list) else 0
        self.nav_queue.clear()
        self.pending_task = None
        self.nav_dwell_until = 0.0
        self.nav_dwell_time_s = 0.0
        self.nav_route_name = None
        self.pending_discovery_scan = False
        self._publish_zero_twist()

        inventory = self._publish_orbital_perception()
        detections = inventory.get("detections")
        evidence = {
            "kind": "navigation_tour",
            "visited_targets": visit_count,
            "inventory_revision": inventory.get("updated_at"),
            "detections": len(detections) if isinstance(detections, list) else 0,
            "camera_confirmed": self.discovery_scan_complete,
            "completed": visit_count > 0 and self.discovery_scan_complete,
        }
        self.status["exploration_evidence"] = evidence
        if visit_count <= 0:
            self.vision_state["mode"] = "navigation_exploration_no_progress"
            self.status["mode"] = "exploration_failed"
            self.status["last_message"] = (
                "No he alcanzado ningun punto de observacion. He cerrado el "
                "recorrido sin afirmar que explore el entorno y ya puedo recibir "
                "otra orden."
            )
            self._set_action_state(
                "failed",
                self.status["last_message"],
                action="explore_environment",
                nav2_status="no_observable_progress",
                suggested_next_actions=["return_home", "report_status", "new_task"],
            )
            self._publish_status()
            return False
        if not self.discovery_scan_complete:
            self.vision_state["mode"] = "navigation_exploration_unverified"
            self.status["mode"] = "perception_unavailable"
            self.status["last_message"] = (
                "He terminado el recorrido, pero no tengo una imagen orbital "
                "reciente para confirmar los objetos observados."
            )
            self._set_action_state(
                "failed",
                self.status["last_message"],
                action="explore_environment",
            )
            self._publish_status()
            return False

        self.vision_state["mode"] = "navigation_exploration_complete"
        self.status["mode"] = "ready"
        self.status["last_message"] = self._exploration_completion_message()
        self._set_action_state(
            "completed",
            self.status["last_message"],
            action="explore_environment",
            suggested_next_actions=[
                "report_status",
                "take_snapshot",
                "return_home",
                "ask_goal",
            ],
        )
        self._publish_status()
        return True

    def _send_nav_goal(self, goal: dict[str, object]) -> None:
        if not self._goal_inside_geofence(goal):
            self.status.update(
                {
                    "mode": "geofence_blocked",
                    "last_goal": deepcopy(goal),
                    "last_message": (
                        "Ese destino queda fuera del area permitida. "
                        "No voy a moverme hasta alli; puedes indicarme otro lugar."
                    ),
                }
            )
            self.nav_queue.clear()
            self.pending_task = None
            self.nav_route_name = None
            self._clear_guided_route()
            self._set_action_state("blocked", self.status["last_message"], goal=goal)
            self._publish_status()
            return
        if self.motion_twist is not None:
            self._publish_zero_twist()
            self.motion_twist = None
            self.motion_kind = None
        if self.nav_cancel_pending:
            self.deferred_nav_goal = deepcopy(goal)
            self.status.update(
                {
                    "mode": "nav_preempting",
                    "last_goal": deepcopy(goal),
                    "last_message": (
                        "Estoy cerrando el desplazamiento anterior antes de seguir "
                        "con la nueva indicacion."
                    ),
                }
            )
            self._set_action_state("preempting", self.status["last_message"], goal=goal)
            self._publish_status()
            return
        if self.active_nav_goal is not None or self.nav_request_pending:
            previous_generation = int(self.nav_generation)
            source_generation = int(
                getattr(self, "active_nav_goal_generation", 0)
                or getattr(self, "nav_request_generation", 0)
                or previous_generation
            )
            self.nav_generation = previous_generation + 1
            owner_generation = self.nav_generation
            self.deferred_nav_goal = deepcopy(goal)
            self.nav_cancel_pending = True
            self.nav_cancel_owner_generation = owner_generation
            self.nav_cancel_source_generation = source_generation
            self.nav_cancel_deadline = time.monotonic() + self.nav_cancel_timeout_s
            active_goal = self.active_nav_goal
            active_result_future = getattr(self, "active_nav_result_future", None)
            terminal_tracked = False
            if active_goal is not None:
                self.active_nav_goal = None
                self.active_nav_goal_generation = 0
                self.active_nav_result_future = None
                terminal_tracked = self._watch_canceled_nav_terminal(
                    active_goal,
                    source_generation=source_generation,
                    owner_generation=owner_generation,
                    result_future=active_result_future,
                )
                self._request_nav_cancel(
                    active_goal,
                    context="preemption de objetivo",
                )
            self.status.update(
                {
                    "mode": "nav_preempting",
                    "last_goal": deepcopy(goal),
                    "last_message": (
                        "Estoy cerrando el desplazamiento anterior antes de seguir "
                        "con la nueva indicacion."
                    ),
                }
            )
            self._set_action_state("preempting", self.status["last_message"], goal=goal)
            self._publish_status()
            if (
                active_goal is not None
                and not terminal_tracked
                and not self.nav_request_pending
                and not bool(
                    getattr(self, "cancel_navigation_emits_terminal_state", True)
                )
            ):
                self._settle_nav_preemption(owner_generation)
            return
        self._dispatch_nav_goal(goal)

    def _goal_inside_geofence(self, goal: dict[str, object]) -> bool:
        return point_inside_geofence(
            float(goal.get("x_m", 0.0)),
            float(goal.get("y_m", 0.0)),
        )

    def _dispatch_nav_goal(self, goal: dict[str, object]) -> None:
        self.nav_generation += 1
        generation = self.nav_generation
        self.nav_cancel_pending = False
        self.nav_cancel_deadline = 0.0
        self.nav_cancel_owner_generation = 0
        self.nav_cancel_source_generation = 0
        self.active_nav_goal_generation = 0
        self.active_nav_result_future = None
        now = time.monotonic()
        self.nav_goal_deadline = now + self.nav_goal_timeout_s
        self.nav_progress_pose = (
            tuple(self.current_pose) if self.current_pose is not None else None
        )
        self.nav_progress_yaw = self.current_yaw
        self.nav_progress_at = now
        pose = PoseStamped()
        pose.header.frame_id = "map"
        pose.header.stamp = self.get_clock().now().to_msg()
        pose.pose.position.x = float(goal.get("x_m", 0.0))
        pose.pose.position.y = float(goal.get("y_m", 0.0))
        qx, qy, qz, qw = _yaw_to_quaternion(float(goal.get("yaw_deg", 0.0)))
        pose.pose.orientation.x = qx
        pose.pose.orientation.y = qy
        pose.pose.orientation.z = qz
        pose.pose.orientation.w = qw
        self.status.update(
            {
                "mode": "nav2",
                "last_goal": deepcopy(goal),
                "last_message": "Voy hacia el destino indicado.",
            }
        )
        if not self.nav_client.wait_for_server(timeout_sec=2.0):
            self.nav_goal_deadline = 0.0
            self.nav_request_generation = 0
            self.nav_queue.clear()
            self.pending_task = None
            self.nav_route_name = None
            self._clear_guided_route()
            self.get_logger().warn("Nav2 NavigateToPose no disponible.")
            self.status["last_message"] = (
                "Ahora no puedo iniciar el desplazamiento. "
                "Puedo intentarlo de nuevo o volver a la zona segura."
            )
            self._set_action_state("failed", self.status["last_message"], goal=goal)
            self.get_logger().warn(str(self.status["last_message"]))
            return
        self._set_action_state("dispatching", self.status["last_message"], goal=goal)
        nav_goal = NavigateToPose.Goal()
        nav_goal.pose = pose
        self.nav_request_pending = True
        self.nav_request_generation = generation
        try:
            future = self.nav_client.send_goal_async(nav_goal)
        except Exception as exc:  # noqa: BLE001 - middleware can fail synchronously.
            self.nav_request_pending = False
            self.nav_request_generation = 0
            self.nav_cancel_pending = False
            self.nav_cancel_deadline = 0.0
            self.nav_goal_deadline = 0.0
            self.deferred_nav_goal = None
            self.active_nav_goal = None
            self._clear_recovery()
            self.nav_queue.clear()
            self.pending_task = None
            self.interaction_approach = None
            self._cancel_interaction_animation()
            self.nav_dwell_until = 0.0
            self.nav_dwell_time_s = 0.0
            self.nav_route_name = None
            self.pending_orbital_refresh_deadline = 0.0
            self.pending_discovery_scan = False
            self.snapshot_target_key = None
            self._clear_guided_route()
            self.status["mode"] = "nav_error"
            self.get_logger().warn(f"Error enviando objetivo a Nav2: {exc}")
            self.status["last_message"] = (
                "No he podido iniciar el desplazamiento. Estoy detenido y puedo "
                "probar otro destino o volver a la zona segura."
            )
            self._set_action_state("failed", self.status["last_message"])
            self._publish_status()
            return
        future.add_done_callback(
            lambda result, target_generation=generation: self._goal_response_callback(
                result, target_generation
            )
        )

    def _goal_response_callback(self, future: Any, generation: int) -> None:
        if generation != self.nav_generation:
            try:
                stale_goal_handle = future.result()
            except Exception:  # A stale failure cannot overwrite the replacement task.
                if bool(
                    getattr(self, "nav_cancel_pending", False)
                ) and generation == int(
                    getattr(self, "nav_cancel_source_generation", 0) or 0
                ):
                    self._settle_nav_preemption(
                        int(getattr(self, "nav_cancel_owner_generation", 0) or 0)
                    )
                return
            if getattr(stale_goal_handle, "accepted", False):
                owner_generation = int(
                    getattr(self, "nav_cancel_owner_generation", 0) or 0
                )
                owns_pending_cancel = (
                    bool(getattr(self, "nav_cancel_pending", False))
                    and owner_generation == self.nav_generation
                    and generation
                    == int(getattr(self, "nav_cancel_source_generation", 0) or 0)
                )
                terminal_tracked = False
                if owns_pending_cancel:
                    terminal_tracked = self._watch_canceled_nav_terminal(
                        stale_goal_handle,
                        source_generation=generation,
                        owner_generation=owner_generation,
                    )
                self._request_nav_cancel(
                    stale_goal_handle,
                    context="respuesta aceptada de objetivo obsoleto",
                )
                if owns_pending_cancel and not terminal_tracked:
                    self._settle_nav_preemption(owner_generation)
            elif bool(getattr(self, "nav_cancel_pending", False)) and generation == int(
                getattr(self, "nav_cancel_source_generation", 0) or 0
            ):
                self._settle_nav_preemption(
                    int(getattr(self, "nav_cancel_owner_generation", 0) or 0)
                )
            return
        try:
            goal_handle = future.result()
        except (
            Exception
        ) as exc:  # noqa: BLE001 - ROS action futures surface middleware errors.
            self.nav_request_pending = False
            self.nav_request_generation = 0
            self.nav_goal_deadline = 0.0
            self._clear_recovery()
            self.nav_queue.clear()
            self.pending_task = None
            self.interaction_approach = None
            self._cancel_interaction_animation()
            self.nav_route_name = None
            self._clear_guided_route()
            self.status["mode"] = "nav_error"
            self.get_logger().warn(f"Error enviando objetivo a Nav2: {exc}")
            self.status["last_message"] = (
                "No he podido confirmar el destino. Estoy detenido y puedo "
                "intentarlo de nuevo o ir a la zona segura."
            )
            self._set_action_state("failed", self.status["last_message"])
            self._publish_status()
            return
        self.nav_request_pending = False
        self.nav_request_generation = 0
        if not goal_handle.accepted:
            self.nav_goal_deadline = 0.0
            if self.recovery_active:
                self._advance_recovery(0)
                self._publish_status()
                return
            if self._retry_interaction_navigation("rejected"):
                return
            if self._continue_exploration_after_failure("rejected"):
                return
            self.status["mode"] = "nav_rejected"
            self.status["last_message"] = (
                "No puedo iniciar esa ruta desde aqui. Estoy detenido; "
                "puedo probar otro acceso o volver a la zona segura."
            )
            self.nav_queue.clear()
            self.pending_task = None
            self.nav_route_name = None
            self._clear_guided_route()
            self._set_action_state("failed", self.status["last_message"])
            self._publish_status()
            return
        self.active_nav_goal = goal_handle
        self.active_nav_goal_generation = generation
        self.status["last_message"] = "Destino confirmado. Ya voy hacia alli."
        self._set_action_state(
            "navigating",
            self.status["last_message"],
            goal=(
                self.status.get("last_goal")
                if isinstance(self.status.get("last_goal"), dict)
                else None
            ),
        )
        result_future = goal_handle.get_result_async()
        self.active_nav_result_future = result_future
        result_future.add_done_callback(
            lambda result, target_generation=generation: self._goal_result_callback(
                result, target_generation
            )
        )

    def _goal_result_callback(
        self,
        future: Any,
        generation: int,
        *,
        cancel_owner_generation: int | None = None,
    ) -> None:
        if cancel_owner_generation is not None:
            self._settle_nav_preemption(cancel_owner_generation)
            return
        if generation != self.nav_generation:
            # Generation owns every navigation mutation. A stale result is
            # observational only, even when it belongs to a canceled goal.
            return
        self.active_nav_goal = None
        self.active_nav_goal_generation = 0
        self.active_nav_result_future = None
        self.nav_cancel_pending = False
        self.nav_cancel_deadline = 0.0
        self.nav_cancel_owner_generation = 0
        self.nav_cancel_source_generation = 0
        self.nav_goal_deadline = 0.0
        self.nav_progress_pose = None
        self.nav_progress_yaw = None
        self.nav_progress_at = 0.0
        try:
            result = future.result()
            status = int(result.status)
        except (
            Exception
        ) as exc:  # noqa: BLE001 - keep TaskManager from hanging on DDS errors.
            self._clear_recovery()
            self.status["mode"] = "nav_error"
            self.get_logger().warn(f"Error recibiendo resultado Nav2: {exc}")
            self.status["last_message"] = (
                "He perdido la confirmacion del recorrido. Estoy detenido; "
                "puedo volver a intentarlo o regresar a la zona segura."
            )
            self.nav_queue.clear()
            self.pending_task = None
            self.nav_route_name = None
            self._clear_guided_route()
            self._set_action_state("failed", self.status["last_message"])
            self._publish_status()
            return
        if status != 4:
            # Repliegue a zona segura: no fallar; probar el siguiente punto abierto.
            if self.recovery_active:
                self._advance_recovery(status)
                self._publish_status()
                return
            if self._retry_interaction_navigation(status):
                return
            if self._continue_exploration_after_failure(status):
                self._publish_status()
                return
            self.status["mode"] = "nav_failed"
            self.status["last_message"] = (
                "No he podido llegar al destino. Estoy detenido; puedo probar "
                "otra ruta o volver a la zona segura."
            )
            self.nav_queue.clear()
            self.pending_task = None
            self.nav_route_name = None
            if self.guided_route_active:
                self._clear_guided_route()
            self._set_action_state(
                "failed",
                self.status["last_message"],
                nav2_status=status,
            )
            self._publish_status()
            return
        if self.recovery_active:
            # Llego a un punto de zona segura: cierre limpio (no 'failed').
            recovery_action = self._clear_recovery()
            self.nav_queue.clear()
            self.pending_task = None
            self.status["mode"] = "safe_zone_reached"
            self.status["last_message"] = (
                "He regresado a la zona segura y estoy detenido. "
                "Listo para una nueva orden."
                if recovery_action == "return_home"
                else "En zona segura y detenido. Listo para una nueva orden."
            )
            self._set_action_state(
                "completed",
                self.status["last_message"],
                action=recovery_action,
                suggested_next_actions=["report_status", "ask_goal"],
            )
            self._publish_status()
            return
        if self.guided_route_active and self.guided_current_waypoint is not None:
            if self.guided_transit_active:
                self.guided_transit_active = False
                self.status["last_message"] = (
                    "Corredor seguro alcanzado; continuo hacia el objetivo guiado."
                )
                self._send_nav_goal(deepcopy(self.guided_current_waypoint))
                return
            self._complete_guided_waypoint(status)
            return
        exploration_message = self._record_exploration_arrival()
        if self.pending_task:
            action = str(self.pending_task.get("action"))
            marker_id = str(self.pending_task.get("marker_id", "23"))
            if action == "inspect_marker":
                self.arm_state["pose"] = "inspection"
                self.vision_state["mode"] = "inspection_complete_mock"
                self.status["last_message"] = (
                    f"He llegado al marcador {marker_id} y he completado la inspeccion. "
                    "Puedo hacer una foto, recoger la muestra o continuar."
                )
            elif action == "inspect_hazard_zone":
                self.arm_state["pose"] = "inspection"
                self.vision_state["mode"] = "hazard_inspection_complete_mock"
                self.status["last_message"] = (
                    "He revisado la zona de vertido desde una distancia prudente. "
                    "Puedo hacer una foto, seguir la ronda o volver a la zona segura."
                )
            elif action == "find_visual_target":
                target_key = str(
                    self.pending_task.get("target_name")
                    or self.pending_task.get("color")
                    or "objetivo"
                )
                self.arm_state["pose"] = "inspection"
                self.vision_state["mode"] = "visual_target_found_mock"
                self.status["last_message"] = _visual_target_completion_message(
                    target_key
                )
            elif action == "take_snapshot":
                camera = str(self.pending_task.get("camera") or "front")
                target_key = str(self.pending_task.get("target_name") or "") or None
                self.pending_task = None
                self.status["mode"] = "ready"
                self._capture_snapshot(camera, target_key=target_key)
                self._publish_dynamic_outputs()
                self._publish_status()
                return
            elif action == "inspect":
                target_key = str(self.pending_task.get("target_name") or "")
                self.arm_state["pose"] = "inspection"
                self.vision_state["mode"] = f"inspection_complete:{target_key}"
                self.status["last_message"] = (
                    f"He inspeccionado {_public_token(target_key, 'el objetivo')} "
                    "desde una posicion cercana y he registrado la observacion."
                )
            elif action == "pick_marker_object":
                self._hold_marker_sample(marker_id)
                self.vision_state["mode"] = "pick_complete_mock"
                self.status["last_message"] = (
                    f"He recogido la muestra del marcador {marker_id}. "
                    "Puedo llevarla al punto de entrega o dejarla aqui."
                )
            elif action in {"push_object", "grasp_object", "press_button"}:
                parameters = self.pending_task.get("parameters")
                retry_goals = self.pending_task.get("approach_goals")
                navigation_attempt = int(
                    self.pending_task.get("navigation_attempt") or 1
                )
                navigation_deadline = float(
                    self.pending_task.get("navigation_deadline") or 0.0
                )
                self.pending_task = None
                self._begin_interaction_approach(
                    action,
                    parameters if isinstance(parameters, dict) else {},
                    retry_goals=(
                        retry_goals if isinstance(retry_goals, list) else None
                    ),
                    navigation_attempt=navigation_attempt,
                    navigation_deadline=navigation_deadline,
                )
                self._publish_dynamic_outputs()
                self._publish_status()
                return
            self.pending_task = None
        elif self.nav_queue:
            if self.nav_dwell_time_s > 0:
                self.nav_dwell_until = time.monotonic() + self.nav_dwell_time_s
                self.status["mode"] = "route_dwell"
                self.status["last_message"] = exploration_message or (
                    "Hago una pausa breve antes de continuar el recorrido."
                )
                self._set_action_state("dwell", self.status["last_message"])
                self._publish_status()
            else:
                self._send_next_goal()
            return
        else:
            if self.active_action == "explore_environment":
                self._finish_navigation_exploration()
                self._publish_dynamic_outputs()
                return
            else:
                self._complete_action(
                    self.active_action,
                    default="He llegado al destino y estoy detenido.",
                )
            self.status["mode"] = "ready"
            self._publish_dynamic_outputs()
            self._publish_status()
            return
        self.status["mode"] = "ready"
        self._set_action_state(
            "completed",
            self.status["last_message"],
            nav2_status=status,
            suggested_next_actions=[
                "report_status",
                "take_snapshot",
                "return_home",
                "new_task",
            ],
        )
        self._publish_dynamic_outputs()
        self._publish_status()

    def _tick_workflow(self) -> None:
        self._tick_pending_execution_result()
        self._tick_nav_timeout()
        self._tick_orbital_refresh()
        self._tick_perception_heartbeat()
        self._tick_interaction_animation()
        if self.nav_dwell_until and time.monotonic() >= self.nav_dwell_until:
            self.nav_dwell_until = 0.0
            self._send_next_goal()

    def _tick_perception_heartbeat(self) -> None:
        """Backstop the dedicated SIM timer without inventing new observations."""

        if time.monotonic() < self.perception_heartbeat_deadline:
            return
        self._publish_orbital_perception()

    def _tick_orbital_refresh(self) -> None:
        if self.pending_orbital_refresh_deadline <= 0.0:
            return
        if time.monotonic() < self.pending_orbital_refresh_deadline:
            return
        self.pending_orbital_refresh_deadline = 0.0
        inventory = self._publish_orbital_perception()
        self.pending_discovery_scan = False
        exploration_evidence = self.status.get("exploration_evidence")
        started_revision = (
            exploration_evidence.get("started_revision")
            if isinstance(exploration_evidence, dict)
            else None
        )
        completed_revision = inventory.get("updated_at")
        inventory_refreshed = bool(
            completed_revision and completed_revision != started_revision
        )
        self.status["exploration_evidence"] = {
            "kind": "orbital_refresh",
            "started_revision": started_revision,
            "completed_revision": completed_revision,
            "inventory_refreshed": inventory_refreshed,
            "completed": inventory_refreshed and self.discovery_scan_complete,
        }
        self.nav_route_name = None
        if not self.discovery_scan_complete:
            self.vision_state["mode"] = "orbital_camera_unavailable"
            self.status["mode"] = "perception_unavailable"
            self.status["last_message"] = (
                "No recibo una imagen orbital reciente, asi que no voy a inventar "
                "objetos. Revisa la camara y vuelve a pedirme que mire la sala."
            )
            self._set_action_state(
                "failed",
                self.status["last_message"],
                action="explore_environment",
                suggested_next_actions=["report_status", "explore_environment"],
            )
            self._publish_dynamic_outputs()
            self._publish_status()
            return
        if not inventory_refreshed:
            self.vision_state["mode"] = "orbital_inventory_not_refreshed"
            self.status["mode"] = "exploration_failed"
            self.status["last_message"] = (
                "La observacion no ha producido una revision nueva del inventario. "
                "Cierro la tarea sin afirmar que la exploracion termino."
            )
            self._set_action_state(
                "failed",
                self.status["last_message"],
                action="explore_environment",
                nav2_status="no_observable_progress",
            )
            self._publish_dynamic_outputs()
            self._publish_status()
            return
        detections = inventory.get("detections", [])
        count = len(detections) if isinstance(detections, list) else 0
        self.vision_state["mode"] = "orbital_inventory_ready"
        self.status["mode"] = "ready"
        self.status["last_message"] = (
            f"Vista orbital actualizada. Distingo {count} objetos y ya puedo "
            "describirlos, fotografiarlos o acercarme a uno."
        )
        self._set_action_state(
            "completed",
            self.status["last_message"],
            action="explore_environment",
            suggested_next_actions=[
                "report_status",
                "find_visual_target",
                "take_snapshot",
                "ask_goal",
            ],
        )
        self._publish_dynamic_outputs()
        self._publish_status()

    def _tick_nav_timeout(self) -> None:
        now = time.monotonic()
        if (
            bool(getattr(self, "recovery_active", False))
            and float(getattr(self, "recovery_deadline", 0.0) or 0.0) > 0.0
            and now >= float(getattr(self, "recovery_deadline", 0.0))
        ):
            recovery_action = str(
                getattr(self, "recovery_action", None)
                or getattr(self, "active_action", "return_home")
            )
            active_goal = getattr(self, "active_nav_goal", None)
            if active_goal is not None:
                self._request_nav_cancel(
                    active_goal,
                    context="presupuesto total de regreso a casa agotado",
                )
            self._settle_terminal_runtime()
            self.status["mode"] = "safe_stop"
            self.status["last_message"] = (
                "No he encontrado una ruta a la zona segura dentro del tiempo "
                "permitido. Me quedo detenido y disponible para estado o stop."
            )
            self._set_action_state(
                "canceled",
                self.status["last_message"],
                action=recovery_action,
                nav2_status="home_recovery_timeout",
                suggested_next_actions=["report_status", "stop", "return_home"],
            )
            self._publish_status()
            return
        # The cancellation watchdog can run one tick after a reset.  Treat a
        # partially cleared workflow as idle instead of raising and leaving the
        # next safe goal undispatched.
        pending_task = getattr(self, "pending_task", None)
        if isinstance(pending_task, dict) and str(pending_task.get("action")) in {
            "push_object",
            "grasp_object",
            "press_button",
        }:
            interaction_deadline = float(pending_task.get("navigation_deadline") or 0.0)
            if interaction_deadline > 0.0 and now >= interaction_deadline:
                self._fail_interaction_navigation_budget(now=now)
                return
        if (
            self.nav_cancel_pending
            and self.nav_cancel_deadline > 0.0
            and now > self.nav_cancel_deadline
        ):
            # Simulation must recover from a missing Nav2 cancellation callback.
            # Hardware never uses this adapter and keeps explicit recovery gates.
            owner_generation = int(
                getattr(self, "nav_cancel_owner_generation", 0)
                or getattr(self, "nav_generation", 0)
            )
            self._settle_nav_preemption(
                owner_generation,
                watchdog_expired=True,
            )
            return
        if self.active_nav_goal is None or self.nav_goal_deadline <= 0.0:
            return
        deadline_expired = now > self.nav_goal_deadline
        progress_at = float(getattr(self, "nav_progress_at", 0.0) or 0.0)
        no_progress_expired = progress_at > 0.0 and now - progress_at > float(
            getattr(self, "nav_no_progress_timeout_s", 20.0)
        )
        if not deadline_expired and not no_progress_expired:
            return
        timeout_reason = "timeout" if deadline_expired else "no_progress"
        failed_action = str(getattr(self, "active_action", "navigation"))
        self.nav_goal_deadline = 0.0
        self.nav_progress_pose = None
        self.nav_progress_yaw = None
        self.nav_progress_at = 0.0
        self.nav_generation += 1
        self.nav_request_pending = False
        self.nav_request_generation = 0
        self._request_nav_cancel(
            self.active_nav_goal,
            context=(
                "timeout de navegacion"
                if deadline_expired
                else "navegacion sin progreso observable"
            ),
        )
        self.active_nav_goal = None
        if self.recovery_active:
            # The stale callback is fenced by generation; try the next bounded
            # recovery point immediately.
            self.nav_cancel_pending = False
            self.nav_cancel_deadline = 0.0
            self._publish_zero_twist()
            self.status["mode"] = "recovery_retry"
            self.status["last_message"] = (
                "Ese acceso no ha progresado; pruebo el siguiente punto seguro."
            )
            self._advance_recovery(0)
            return
        self._publish_zero_twist()
        self.nav_cancel_pending = False
        self.nav_cancel_deadline = 0.0
        timeout_message = (
            "No he detectado progreso hacia ese destino dentro del margen permitido."
            if timeout_reason == "no_progress"
            else "El desplazamiento ha superado su tiempo maximo."
        )
        if self._begin_forced_home_recovery(
            failed_action=failed_action,
            reason=timeout_message,
            nav2_status=timeout_reason,
        ):
            return
        if self._retry_interaction_navigation(timeout_reason):
            return
        if self._continue_exploration_after_failure(timeout_reason):
            self._publish_status()
            return
        self.deferred_nav_goal = None
        self._clear_recovery()
        self.nav_queue.clear()
        self.pending_task = None
        self.interaction_approach = None
        self._cancel_interaction_animation()
        self.nav_dwell_until = 0.0
        self.nav_dwell_time_s = 0.0
        self.nav_route_name = None
        self.pending_orbital_refresh_deadline = 0.0
        self.pending_discovery_scan = False
        self.snapshot_target_key = None
        if self.guided_route_active:
            self._clear_guided_route()
        self.status["mode"] = "nav_timeout"
        self.status["last_message"] = (
            "No he detectado progreso hacia ese destino dentro del margen "
            "permitido, asi que he detenido el recorrido. "
            if timeout_reason == "no_progress"
            else "El desplazamiento ha superado su tiempo maximo, asi que he "
            "detenido el recorrido. "
        ) + "Ya puedo probar otra ruta o volver a la zona segura."
        self._set_action_state(
            "timed_out",
            self.status["last_message"],
            nav2_status=timeout_reason,
            suggested_next_actions=["report_status", "return_home", "new_task"],
        )
        self._publish_status()

    def _make_marker(
        self,
        marker_id: int,
        ns: str,
        marker_type: int,
        frame: str = "map",
    ) -> Marker:
        marker = Marker()
        marker.header.frame_id = frame
        marker.header.stamp = self.get_clock().now().to_msg()
        marker.ns = ns
        marker.id = marker_id
        marker.type = marker_type
        marker.action = Marker.ADD
        marker.pose.orientation.w = 1.0
        marker.color.a = 0.92
        return marker

    def _apply_label_style(
        self,
        marker: Any,
        entity: dict[str, Any],
        *,
        category: str,
    ) -> None:
        style = RVIZ_LABEL_STYLES[category]
        color = style["color"]
        marker.pose.position.x = float(entity["x_m"]) + float(
            entity.get("label_dx", 0.0)
        )
        marker.pose.position.y = float(entity["y_m"]) + float(
            entity.get("label_dy", 0.0)
        )
        marker.pose.position.z = float(entity.get("label_z", style["z"]))
        marker.scale.z = float(entity.get("label_scale", style["scale"]))
        marker.color.r, marker.color.g, marker.color.b = color
        marker.color.a = 1.0 if category != "obstacle" else 0.82
        marker.text = _compact_label(
            entity.get("short_label", entity.get("label", "?")),
            max_chars=int(style["max_chars"]),
        )

    def _publish_scene(self) -> None:
        markers: list[Marker] = []
        geofence = self._make_marker(1, "geofence", Marker.LINE_STRIP)
        geofence.pose.orientation.w = 1.0
        geofence.scale.x = 0.035
        geofence.color.r, geofence.color.g, geofence.color.b = (1.0, 0.18, 0.1)
        geofence.color.a = 0.95
        for x_m, y_m in (*GEOFENCE_POLYGON, GEOFENCE_POLYGON[0]):
            point = Point()
            point.x = x_m
            point.y = y_m
            point.z = 0.04
            geofence.points.append(point)
        markers.append(geofence)

        geofence_label = self._make_marker(2, "geofence_label", Marker.TEXT_VIEW_FACING)
        geofence_label.pose.position.x = GEOFENCE_BOUNDS["min_x"] + 0.55
        geofence_label.pose.position.y = GEOFENCE_BOUNDS["max_y"] - 0.35
        geofence_label.pose.position.z = 1.15
        geofence_label.scale.z = 0.13
        geofence_label.color.r, geofence_label.color.g, geofence_label.color.b = (
            1.0,
            0.32,
            0.22,
        )
        geofence_label.color.a = 1.0
        geofence_label.text = "LIMITE\nSOFTWARE"
        markers.append(geofence_label)

        for index, station in enumerate(self.visible_stations.values()):
            color = station["color"]
            base = self._make_marker(20 + index * 10, "stations", Marker.CYLINDER)
            base.pose.position.x = float(station["x_m"])
            base.pose.position.y = float(station["y_m"])
            base.pose.position.z = 0.04
            base.scale.x = base.scale.y = (
                0.52 if station.get("zone_type") == "hazard" else 0.45
            )
            base.scale.z = 0.08
            base.color.r, base.color.g, base.color.b = color
            markers.append(base)

            text = self._make_marker(
                20 + index * 10 + 1, "station_labels", Marker.TEXT_VIEW_FACING
            )
            self._apply_label_style(text, station, category="station")
            markers.append(text)

        for index, obstacle in enumerate(self.visible_semantic_obstacles):
            obstacle_marker = self._make_marker(
                200 + index * 10, "semantic_obstacles", Marker.CUBE
            )
            obstacle_marker.pose.position.x = float(obstacle["x_m"])
            obstacle_marker.pose.position.y = float(obstacle["y_m"])
            obstacle_marker.pose.position.z = 0.18
            obstacle_marker.scale.x = float(obstacle["sx"])
            obstacle_marker.scale.y = float(obstacle["sy"])
            obstacle_marker.scale.z = 0.36
            (
                obstacle_marker.color.r,
                obstacle_marker.color.g,
                obstacle_marker.color.b,
            ) = obstacle["color"]
            obstacle_marker.color.a = 0.72
            markers.append(obstacle_marker)

            obstacle_text = self._make_marker(
                200 + index * 10 + 1, "obstacle_labels", Marker.TEXT_VIEW_FACING
            )
            self._apply_label_style(obstacle_text, obstacle, category="obstacle")
            markers.append(obstacle_text)

        for index, (object_key, item) in enumerate(
            self.visible_interactable_objects.items()
        ):
            runtime = self.object_runtime.get(object_key, {})
            marker_type = Marker.CUBE
            if item["object_class"] == "ball":
                marker_type = Marker.SPHERE
            elif item["object_class"] in {"bottle", "cone"}:
                marker_type = Marker.CYLINDER
            item_marker = self._make_marker(
                400 + index * 10, "interactable_objects", marker_type
            )
            item_marker.pose.position.x = float(runtime.get("x_m", item["x_m"]))
            item_marker.pose.position.y = float(runtime.get("y_m", item["y_m"]))
            sx, sy, sz = (float(value) for value in item["collision"])
            item_marker.pose.position.z = sz / 2 + float(runtime.get("z_offset_m", 0.0))
            item_marker.scale.x = sx
            item_marker.scale.y = max(
                0.02,
                sy
                - (
                    self.button_depression_m
                    if item["object_class"] == "button"
                    else 0.0
                ),
            )
            item_marker.scale.z = sz
            (
                item_marker.color.r,
                item_marker.color.g,
                item_marker.color.b,
            ) = item["color"]
            if item["object_class"] == "button" and self.button_depression_m > 0.0:
                item_marker.color.r = 0.2
                item_marker.color.g = 1.0
                item_marker.color.b = 0.25
            item_marker.color.a = 0.9
            markers.append(item_marker)

            text = self._make_marker(
                400 + index * 10 + 1,
                "interactable_labels",
                Marker.TEXT_VIEW_FACING,
            )
            label_item = {
                **item,
                "x_m": item_marker.pose.position.x,
                "y_m": item_marker.pose.position.y,
                "label_z": max(
                    float(item.get("label_z", RVIZ_LABEL_STYLES["object"]["z"])),
                    item_marker.pose.position.z + sz / 2 + 0.28,
                ),
            }
            self._apply_label_style(text, label_item, category="object")
            markers.append(text)

        aruco = self._make_marker(90, "aruco_mock", Marker.CUBE)
        if "inspection_station" in self.visible_stations:
            aruco.pose.position.x = 1.0
            aruco.pose.position.y = 2.0
            aruco.pose.position.z = 0.25
            aruco.scale.x = 0.04
            aruco.scale.y = 0.42
            aruco.scale.z = 0.42
            aruco.color.r, aruco.color.g, aruco.color.b = (0.05, 0.95, 1.0)
            markers.append(aruco)

        if "pickup_station" in self.visible_stations:
            sample = self._make_marker(91, "sample_mock", Marker.CUBE)
            sample_runtime = next(
                (
                    runtime
                    for runtime in self.object_runtime.values()
                    if bool(runtime.get("virtual_marker_sample"))
                ),
                None,
            )
            sample.pose.position.x = float(
                sample_runtime.get("x_m", -0.4)
                if isinstance(sample_runtime, dict)
                else -0.4
            )
            sample.pose.position.y = float(
                sample_runtime.get("y_m", 1.2)
                if isinstance(sample_runtime, dict)
                else 1.2
            )
            sample.pose.position.z = max(
                0.13,
                (
                    float(sample_runtime.get("z_offset_m") or 0.0)
                    if isinstance(sample_runtime, dict)
                    else 0.13
                ),
            )
            sample.scale.x = sample.scale.y = sample.scale.z = 0.2
            sample.color.r, sample.color.g, sample.color.b = (0.98, 0.72, 0.08)
            sample.color.a = 0.95
            markers.append(sample)

        if self.status.get("last_goal"):
            goal = self.status["last_goal"]
            target = self._make_marker(100, "active_goal", Marker.ARROW)
            target.pose.position.x = float(goal.get("x_m", 0.0))
            target.pose.position.y = float(goal.get("y_m", 0.0))
            target.pose.position.z = 0.1
            _, _, qz, qw = _yaw_to_quaternion(float(goal.get("yaw_deg", 0.0)))
            target.pose.orientation.z = qz
            target.pose.orientation.w = qw
            target.scale.x, target.scale.y, target.scale.z = (0.55, 0.12, 0.12)
            target.color.r, target.color.g, target.color.b = (1.0, 0.2, 0.18)
            markers.append(target)

        banner = self._make_marker(101, "mission_state", Marker.TEXT_VIEW_FACING)
        banner.pose.position.x = -2.2
        banner.pose.position.y = 2.8
        banner.pose.position.z = 1.35
        banner.scale.z = 0.14
        banner.color.r, banner.color.g, banner.color.b = (0.1, 1.0, 0.58)
        banner.color.a = 1.0
        banner.text = (
            f"TFG HRI | {self.scenario_name}\n"
            + str(self.status.get("last_message", "READY"))[:72]
        )
        markers.append(banner)

        array = MarkerArray(markers=markers)
        self.scene_pub.publish(array)
        if "inspection_station" in self.visible_stations:
            self.legacy_marker_pub.publish(aruco)

    def _publish_arm(self) -> None:
        markers: list[Marker] = []
        arm_pose = str(self.arm_state["pose"])
        ready = arm_pose != "stowed"
        tool_positions = {
            "stowed": (-0.08, 0.46),
            "ready": (0.26, 0.67),
            "reaching": (0.43, 0.54),
            "push": (0.52, 0.34),
            "grasp": (0.48, 0.30),
            "carry": (0.34, 0.62),
            "lowering": (0.42, 0.34),
            "press": (0.50, 0.48),
            "inspection": (0.35, 0.72),
            "pick": (0.46, 0.31),
        }
        tool_x, tool_z = tool_positions.get(arm_pose, tool_positions["ready"])

        mount = self._make_marker(0, "d1_mock", Marker.CUBE, "base_link")
        mount.pose.position.z = 0.28
        mount.scale.x, mount.scale.y, mount.scale.z = (0.18, 0.16, 0.08)
        mount.color.r, mount.color.g, mount.color.b = (0.22, 0.28, 0.33)
        markers.append(mount)

        link = self._make_marker(1, "d1_mock", Marker.CYLINDER, "base_link")
        link.pose.position.x = tool_x * 0.5
        link.pose.position.z = max(0.34, (tool_z + 0.28) * 0.5)
        link.scale.x = link.scale.y = 0.07
        link.scale.z = 0.36 if ready else 0.22
        link.color.r, link.color.g, link.color.b = (0.12, 0.78, 0.9)
        markers.append(link)

        tool = self._make_marker(2, "d1_mock", Marker.SPHERE, "base_link")
        tool.pose.position.x = tool_x
        tool.pose.position.z = tool_z
        tool.scale.x = tool.scale.y = tool.scale.z = 0.1
        tool.color.r, tool.color.g, tool.color.b = (0.98, 0.75, 0.12)
        markers.append(tool)

        spread = 0.08 if self.arm_state["gripper"] == "open" else 0.035
        for side, marker_id in ((-1, 3), (1, 4)):
            finger = self._make_marker(marker_id, "d1_mock", Marker.CUBE, "base_link")
            finger.pose.position.x = tool.pose.position.x + 0.06
            finger.pose.position.y = side * spread
            finger.pose.position.z = tool.pose.position.z
            finger.scale.x, finger.scale.y, finger.scale.z = (0.12, 0.025, 0.04)
            finger.color.r, finger.color.g, finger.color.b = (0.95, 0.95, 0.98)
            markers.append(finger)

        text = self._make_marker(
            5, "d1_mock_label", Marker.TEXT_VIEW_FACING, "base_link"
        )
        text.pose.position.z = 0.86
        text.scale.z = 0.1
        text.color.r, text.color.g, text.color.b = (1.0, 0.75, 0.12)
        phase_labels = {
            "stowed": "replegado",
            "ready": "preparado",
            "reaching": "acercando",
            "push": "empujando",
            "grasp": "cerrando pinza",
            "carry": "sujetando",
            "lowering": "bajando objeto",
            "press": "pulsando",
            "inspection": "observando",
            "pick": "recogiendo",
        }
        text.text = (
            "BRAZO SIMULADO | "
            f"{phase_labels.get(arm_pose, arm_pose)} | pinza {self.arm_state['gripper']}"
        )
        markers.append(text)
        self.arm_pub.publish(MarkerArray(markers=markers))
        self._publish_d1_joint_state()

    def _publish_d1_joint_state(self) -> None:
        arm_pose = str(self.arm_state["pose"])
        ready = arm_pose != "stowed"
        joint_state = JointState()
        joint_state.header.stamp = self.get_clock().now().to_msg()
        joint_state.name = list(D1_MOCK_JOINT_NAMES)
        gripper = 0.04 if self.arm_state["gripper"] == "open" else 0.012
        if arm_pose in {"pick", "grasp"}:
            positions = [0.12, 0.48, -0.42, 0.14, gripper, gripper]
        elif arm_pose == "push":
            positions = [0.0, 0.18, -0.10, 0.0, gripper, gripper]
        elif arm_pose == "press":
            positions = [-0.08, 0.42, -0.30, 0.08, gripper, gripper]
        elif arm_pose == "carry":
            positions = [0.0, 0.75, -0.90, 0.35, gripper, gripper]
        elif arm_pose == "lowering":
            positions = [0.0, 0.42, -0.32, 0.10, gripper, gripper]
        elif arm_pose == "reaching":
            positions = [0.0, 0.42, -0.32, 0.10, gripper, gripper]
        elif ready:
            positions = [0.0, 0.45, -0.65, 0.30, gripper, gripper]
        else:
            # Fold the visual arm along the Go2 spine.  Keeping this as a
            # semantic pose (rather than a physics joint chain) prevents the
            # presentation-only arm from perturbing base odometry.
            positions = [0.0, 0.25, -0.65, 0.40, gripper, gripper]
        joint_state.position = positions
        joint_state.velocity = [0.0] * len(positions)
        joint_state.effort = [0.0] * len(positions)
        self.d1_joint_pub.publish(joint_state)
        robot_joint_pub = getattr(self, "d1_robot_joint_pub", None)
        if robot_joint_pub is not None:
            robot_joint_pub.publish(joint_state)

        subscribers = self.d1_joint_pub.get_subscription_count()
        available = subscribers > 0
        self.d1_gazebo_updates.update(
            {
                "available": available,
                "last_success": available,
                "last_message": (
                    "Controlador visual D1 siguiendo la pose simulada."
                    if available
                    else "Gazebo no ha conectado el controlador visual D1."
                ),
                "last_positions": list(positions) if available else None,
            }
        )

    def _capture_snapshot(self, camera: str, *, target_key: str | None = None) -> bool:
        self.last_snapshot_camera = camera
        self.snapshot_target_key = target_key
        counter = "external_snapshots" if camera == "external" else "front_snapshots"
        self.vision_state[counter] = int(self.vision_state[counter]) + 1
        self.vision_state["mode"] = f"snapshot_{camera}"
        snapshot = self._save_snapshot(camera)
        if snapshot is None:
            self.status["last_message"] = (
                "No he podido registrar la imagen; la camara sigue disponible "
                "y puedo volver a intentarlo."
            )
            self._set_action_state(
                "failed",
                self.status["last_message"],
                suggested_next_actions=["take_snapshot", "report_status"],
            )
            return False
        companion_camera = "external" if camera == "front" else "front"
        companion_snapshot = self._save_snapshot(companion_camera)
        if companion_snapshot is not None:
            companion_counter = (
                "external_snapshots"
                if companion_camera == "external"
                else "front_snapshots"
            )
            self.vision_state[companion_counter] = (
                int(self.vision_state[companion_counter]) + 1
            )
        if target_key is not None:
            snapshot["target_name"] = target_key
            snapshot["capture_pose"] = "front_approach"
        self.status["last_snapshot"] = snapshot
        self.snapshot_event_pub.publish(
            String(data=json.dumps(snapshot, sort_keys=True))
        )
        if target_key is None:
            self._complete_action("take_snapshot")
        else:
            public_target = _public_token(target_key, "el objetivo")
            message = (
                f"He tomado y registrado una foto frontal de {public_target} "
                "desde la posicion de observacion."
            )
            self.status["last_message"] = message
            self._set_action_state(
                "completed",
                message,
                action="take_snapshot",
                suggested_next_actions=["inspect", "report_status", "ask_goal"],
            )
        return True

    def _save_snapshot(self, camera: str) -> dict[str, object] | None:
        live_front = (
            camera == "front"
            and self.latest_front_image is not None
            and time.monotonic() - self.latest_front_image_received_at <= 2.0
        )
        live_orbital = (
            camera == "external"
            and self.latest_orbital_image is not None
            and time.monotonic() - self.latest_orbital_image_received_at <= 2.0
        )
        if camera == "front" and not live_front:
            return None
        if camera == "external" and not live_orbital:
            return None
        image = (
            self.latest_front_image
            if live_front and self.latest_front_image is not None
            else (
                self.latest_orbital_image
                if live_orbital and self.latest_orbital_image is not None
                else None
            )
        )
        if image is None:
            return None
        pixels = bytes(image.data)
        encoding = str(image.encoding or "rgb8").lower()
        if encoding == "bgr8":
            converted = bytearray(len(pixels))
            for index in range(0, len(pixels), 3):
                converted[index : index + 3] = pixels[index : index + 3][::-1]
            pixels = bytes(converted)
        elif encoding != "rgb8":
            self.get_logger().warn(
                f"Formato de captura no compatible con PPM: {image.encoding}"
            )
            return None
        timestamp = datetime.now(timezone.utc)
        filename = (
            f"{timestamp.strftime('%Y%m%dT%H%M%S_%fZ')}_{camera}_"
            f"{self.frame_sequence:06d}.ppm"
        )
        roots = (self.snapshot_root, Path("/tmp/tfg_sim_snapshots"))
        for root in roots:
            try:
                root.mkdir(parents=True, exist_ok=True)
                destination = root / filename
                destination.write_bytes(
                    f"P6\n{image.width} {image.height}\n255\n".encode("ascii") + pixels
                )
            except OSError as exc:
                self.get_logger().warn(
                    f"No se pudo guardar la captura en {root}: {exc}"
                )
                continue
            return {
                "camera": camera,
                "captured_at": timestamp.isoformat(),
                "path": str(destination),
                "width": int(image.width),
                "height": int(image.height),
                "encoding": "ppm_rgb8",
                "source": (
                    "gazebo_go2_front_camera" if live_front else "gazebo_orbital_camera"
                ),
            }
        return None

    def _render_camera_image(self, camera: str) -> Image:
        width, height = 320, 180
        pixels = bytearray(width * height * 3)

        def fill_rect(
            x0: int, y0: int, x1: int, y1: int, rgb: tuple[int, int, int]
        ) -> None:
            for y in range(max(0, y0), min(height, y1)):
                offset = (y * width + max(0, x0)) * 3
                for _x in range(max(0, x0), min(width, x1)):
                    pixels[offset : offset + 3] = bytes(rgb)
                    offset += 3

        sky = (24, 41, 52) if camera == "front" else (19, 33, 45)
        ground = (48, 61, 55) if camera == "front" else (38, 47, 42)
        fill_rect(0, 0, width, 86, sky)
        fill_rect(0, 86, width, height, ground)
        fill_rect(28, 116, 292, 120, (105, 130, 112))
        fill_rect(154, 88, 166, 180, (90, 105, 94))

        if camera == "external":
            # Vista orbital sintética: proyección cenital estable del catálogo vivo.
            # No pretende sustituir RGB-D; hace visibles desplazamientos, agarres y
            # cambios de escena en la demo sin obligar a mover la base.
            fill_rect(18, 12, width - 18, height - 12, (31, 46, 49))
            for object_key, item in self.visible_interactable_objects.items():
                runtime = self.object_runtime.get(object_key, {})
                x_m = float(runtime.get("x_m", item["x_m"]))
                y_m = float(runtime.get("y_m", item["y_m"]))
                px = int(24 + (x_m - GEOFENCE_BOUNDS["min_x"]) * 272 / 6.8)
                py = int(158 - (y_m - GEOFENCE_BOUNDS["min_y"]) * 136 / 6.5)
                color = tuple(int(float(value) * 255) for value in item["color"])
                size = 6 if item["object_class"] not in {"person", "chair"} else 10
                fill_rect(px - size, py - size, px + size, py + size, color)
            if self.current_pose is not None:
                robot_x = int(
                    24 + (self.current_pose[0] - GEOFENCE_BOUNDS["min_x"]) * 272 / 6.8
                )
                robot_y = int(
                    158 - (self.current_pose[1] - GEOFENCE_BOUNDS["min_y"]) * 136 / 6.5
                )
                fill_rect(
                    robot_x - 7,
                    robot_y - 5,
                    robot_x + 7,
                    robot_y + 5,
                    (40, 220, 235),
                )

        if camera == "front" and self.snapshot_target_key is not None:
            target = self.visible_interactable_objects.get(self.snapshot_target_key)
            if isinstance(target, dict):
                color = tuple(
                    int(float(value) * 255)
                    for value in target.get("color", (0.8, 0.8, 0.8))
                )
                object_class = str(target.get("object_class") or "object")
                if object_class == "bottle":
                    fill_rect(144, 58, 176, 138, color)
                    fill_rect(151, 46, 169, 64, color)
                elif object_class == "button":
                    fill_rect(119, 48, 201, 139, (72, 76, 78))
                    fill_rect(143, 71, 177, 105, color)
                else:
                    fill_rect(128, 58, 192, 132, color)

        marker_visible = (
            camera == "external" or self.vision_state["detected_marker"] is not None
        )
        if marker_visible:
            left, top, size = 126, 38, 58
            fill_rect(
                left - 4, top - 4, left + size + 4, top + size + 4, (235, 238, 236)
            )
            cell = size // 4
            for row in range(4):
                for col in range(4):
                    if (row * 3 + col * 5 + (1 if camera == "front" else 0)) % 2 == 0:
                        fill_rect(
                            left + col * cell,
                            top + row * cell,
                            left + (col + 1) * cell,
                            top + (row + 1) * cell,
                            (5, 10, 12),
                        )

        if self.last_snapshot_camera == camera:
            fill_rect(0, 0, width, 4, (0, 235, 180))
            fill_rect(0, height - 4, width, height, (0, 235, 180))
            fill_rect(0, 0, 4, height, (0, 235, 180))
            fill_rect(width - 4, 0, width, height, (0, 235, 180))

        msg = Image()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.header.frame_id = "base_link"
        msg.height = height
        msg.width = width
        msg.encoding = "rgb8"
        msg.is_bigendian = 0
        msg.step = width * 3
        msg.data = bytes(pixels)
        return msg

    def _publish_dynamic_outputs(self) -> None:
        self.frame_sequence += 1
        self.trail.header.stamp = self.get_clock().now().to_msg()
        self.trail_pub.publish(self.trail)
        self._publish_scene()
        self._publish_arm()
        live_front = (
            self.latest_front_image is not None
            and time.monotonic() - self.latest_front_image_received_at <= 2.0
        )
        if live_front and self.latest_front_image is not None:
            self.front_image_pub.publish(self.latest_front_image)
        live_orbital = (
            self.latest_orbital_image is not None
            and time.monotonic() - self.latest_orbital_image_received_at <= 2.0
        )
        self.external_image_pub.publish(
            self.latest_orbital_image
            if live_orbital and self.latest_orbital_image is not None
            else self._render_camera_image("external")
        )

    def _publish_status(self) -> None:
        payload = deepcopy(self.status)
        payload["arm_mock"] = deepcopy(self.arm_state)
        payload["vision_mock"] = deepcopy(self.vision_state)
        payload["simulation_evidence"] = {
            "objects": deepcopy(self.object_runtime),
            "interaction": deepcopy(self.status.get("interaction_evidence")),
            "gazebo_entity_state": deepcopy(self.gazebo_entity_updates),
            "gazebo_d1_joint_state": deepcopy(self.d1_gazebo_updates),
            "last_snapshot": deepcopy(self.status.get("last_snapshot")),
            "primary_camera": "external_orbital",
            "base_rotation_required_for_inventory": False,
        }
        payload["route_remaining"] = len(self.nav_queue)
        payload["route_name"] = self.nav_route_name
        payload["dwell_remaining_s"] = (
            max(0.0, round(self.nav_dwell_until - time.monotonic(), 2))
            if self.nav_dwell_until
            else 0.0
        )
        payload["geofence"] = {
            "polygon": GEOFENCE_POLYGON,
            "stop_engaged": self.geofence_stop_engaged,
        }
        payload["velocity_clamp"] = {
            "max_linear_mps": self.max_linear_speed,
            "max_angular_radps": self.max_angular_speed,
        }
        payload["action_state"] = deepcopy(self.current_action_state)
        self.status_pub.publish(String(data=json.dumps(payload, sort_keys=True)))
        self._publish_action_state()


def main() -> None:  # pragma: no cover - ROS integration only
    if rclpy is None:
        raise RuntimeError("rclpy/nav2_msgs son obligatorios.") from _ROS_IMPORT_ERROR
    rclpy.init()
    node = TurtleBotHriAdapter()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()
