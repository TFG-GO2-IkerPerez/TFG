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
    from gazebo_msgs.srv import SetEntityState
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
    interaction_navigation_stand_off_m,
    interaction_reach_m,
    object_approach_candidates,
    simulation_contact_approach,
    simulation_interaction_frame,
)


ORBITAL_IMAGE_HEALTH_TTL_S = 2.5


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
        "He terminado de avanzar y estoy detenido. Puedo "
        "informar de la pose, girar o recibir otro desplazamiento.",
        ["report_status", "ask_goal"],
    ),
    "move_backward": (
        "Retroceso completado con la distancia acotada. He quedado detenido y "
        "mantengo la parada disponible.",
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
        "informar de la pose o navegar a otro punto.",
        ["take_snapshot", "report_status", "return_home"],
    ),
    "return_home": (
        "He regresado a la zona segura y estoy detenido. Puedo resumir el estado "
        "o esperar una nueva tarea.",
        ["report_status", "ask_goal"],
    ),
    "go_to_charging_station": (
        "He llegado a la estacion de carga. Puedo registrar una foto, informar "
        "de la pose o volver a la zona segura.",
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
        "Ronda de zonas de riesgo completada con sus esperas. Estoy detenido y "
        "puedo informar de los puntos visitados.",
        ["report_status", "return_home", "ask_goal"],
    ),
    "explore_environment": (
        "He terminado de explorar y he actualizado los objetos conocidos del "
        "entorno y puedo informar de objetos, hacer una foto o volver a base.",
        ["report_status", "take_snapshot", "return_home", "ask_goal"],
    ),
    "take_snapshot": (
        "Foto tomada y registrada sin moverme. Si quieres, inspecciono la zona, "
        "me acerco a un objeto o sigo con otra tarea.",
        ["report_status", "ask_goal"],
    ),
    "inspect_marker": (
        "Marcador inspeccionado y registrado desde la pose de observacion. Puedo "
        "hacer una foto adicional, continuar la ruta o informar del estado.",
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
            "agarre simulado, empuje suave, fotografia y pulsado. Estoy detenido; "
            "puedo resumir el estado o empezar otra tarea."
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
        "charging_station": "la estacion de carga",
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
            f"Entendido. Avanzo {distance:.2f} metros con velocidad limitada y "
            "te aviso cuando quede detenido."
        ),
        "move_backward": (
            f"Entendido. Retrocedo {distance:.2f} metros de forma controlada y "
            "terminare detenido."
        ),
        "turn_left": f"Giro {degrees:.0f} grados a la izquierda y verifico la orientacion.",
        "turn_right": f"Giro {degrees:.0f} grados a la derecha y verifico la orientacion.",
        "go_to_pose": f"Voy hacia {target} y te aviso cuando llegue.",
        "return_home": (
            "Regreso a la zona segura. Mantengo activa la parada durante todo el trayecto."
        ),
        "go_to_charging_station": (
            "Voy a la estacion de carga y te avisare cuando la pose quede confirmada."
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
            "Inicio la ronda de zonas de riesgo con esperas controladas en cada parada."
        ),
        "explore_environment": (
            "Actualizo la vista orbital del entorno sin mover la base y te cuento "
            "que objetos distingo."
        ),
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
        "take_snapshot": "Capturo la imagen solicitada sin desplazar la base.",
        "arm_ready": "Despliego el brazo simulado y te aviso cuando esté preparado.",
        "arm_stow": "Repliego el brazo simulado.",
        "gripper_open": "Abro la pinza con el brazo detenido.",
        "gripper_close": "Cierro la pinza con fuerza suave simulada.",
        "report_status": "Reviso dónde estoy y qué tarea tengo activa.",
        "status": "Reviso dónde estoy y qué tarea tengo activa.",
        "stop": "De acuerdo, me detengo y cancelo la tarea actual.",
        "emergency_abort_to_safe_zone": (
            "Interrumpo la tarea y preparo el regreso a la zona segura."
        ),
    }
    return messages.get(
        action,
        f"He recibido {_public_token(action, 'la tarea')}; la paso por seguridad antes de ejecutarla.",
    )


def _goal_float(value: object, fallback: object) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return float(fallback)


class TurtleBotHriAdapter(Node):  # pragma: no cover - exercised in ROS sim
    """Adapts the hardware-facing HRI contract to a visible TurtleBot/Nav2 simulator.

    Base locomotion is executed by Gazebo/Nav2. Perception and D1 manipulation are
    explicitly represented as mock ROS topics and markers until real hardware is
    available.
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
        self.declare_parameter("nav_cancel_timeout_s", 5.0)
        self.declare_parameter("sim_contact_linear_speed", 0.09)
        self.declare_parameter("sim_contact_angular_speed", 0.35)
        self.declare_parameter("sim_contact_max_start_distance", 1.20)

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
        self.nav_cancel_timeout_s = max(
            0.5, float(self.get_parameter("nav_cancel_timeout_s").value)
        )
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
        self.nav_generation = 0
        self.nav_cancel_pending = False
        self.nav_request_pending = False
        self.deferred_nav_goal: dict[str, object] | None = None
        self.pending_task: dict[str, object] | None = None
        self.nav_queue: list[dict[str, object]] = []
        self.nav_dwell_until = 0.0
        self.nav_dwell_time_s = 0.0
        self.nav_route_name: str | None = None
        self.guided_route_active = False
        self.guided_route_id: str | None = None
        self.guided_route_total = 0
        self.guided_route_index = -1
        self.guided_current_waypoint: dict[str, object] | None = None
        self.guided_transit_active = False
        self.nav_goal_deadline = 0.0
        self.nav_cancel_deadline = 0.0
        self.recovery_active = False
        self.recovery_fallbacks: list[dict[str, object]] = []
        self.recovery_action: str | None = None
        self.geofence_stop_engaged = False
        self.last_snapshot_camera: str | None = None
        self.latest_orbital_image: Image | None = None
        self.latest_orbital_image_received_at = 0.0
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
        self.arm_state = {"pose": "stowed", "gripper": "open", "held_object": None}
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
                "base": "TurtleBot3 + Gazebo + Nav2 real",
                "vision": "mock ROS visible; sustituible por ArUco/camaras",
                "arm": "mock ROS visible; sustituible por MoveIt/D1",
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
                "held": False,
                "interaction_state": "available",
            }
            for key, item in self.visible_interactable_objects.items()
        }
        self.interaction_animation: dict[str, object] | None = None
        self.interaction_approach: dict[str, object] | None = None
        self.button_depression_m = 0.0
        self.gazebo_entity_updates: dict[str, object] = {
            "service": "/tfg/sim/set_entity_state",
            "available": False,
            "last_target": None,
            "last_success": None,
            "last_message": "A la espera del servicio de estado de Gazebo.",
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

        self.create_subscription(
            HighLevelCommandMsg, "/hri/high_level_command", self._handle_command, 10
        )
        self.create_subscription(
            ExecutionResult, "/hri/execution_result", self._handle_result, 10
        )
        self.create_subscription(Odometry, "/odom", self._handle_odom, 10)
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
        self.create_timer(1.0, self._publish_orbital_perception)
        self.create_timer(1.0, self._publish_status)
        self.get_logger().info(
            "Adaptador HRI sim listo: "
            f"escenario={self.scenario_name}, base real TurtleBot/Nav2, "
            "vision y brazo mock visibles."
        )

    def _begin_action(self, command: HighLevelCommandMsg) -> None:
        self.action_sequence += 1
        self.active_action_id = f"sim-{self.action_sequence:06d}"
        self.active_command_id = str(getattr(command, "command_id", "") or "")
        self.active_action_started_at = utc_now_iso()
        self.active_action = str(command.action or "unknown")
        self.active_target = str(command.target or "system")
        # Cualquier orden nueva cancela una recuperacion a zona segura en curso.
        self.recovery_active = False
        self.recovery_fallbacks = []

    def _prepare_action_identity(self, command: HighLevelCommandMsg) -> bool:
        """Keep the interrupted action identity while a soft stop settles it."""

        phase = str(self.current_action_state.get("phase") or "idle")
        preempting_active_action = command.action == "stop" and phase in BUSY_PHASES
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
        self._advance_recovery(6)

    def _clear_recovery(self) -> str:
        action = self.recovery_action or self.active_action
        self.recovery_active = False
        self.recovery_fallbacks = []
        self.recovery_action = None
        return action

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
    ) -> None:
        guided_extra: dict[str, object] = {
            "guided_route_active": self.guided_route_active,
            "guided_route_id": self.guided_route_id,
            "guided_route_index": self.guided_route_index,
            "guided_route_total": self.guided_route_total,
            "guided_transit_active": self.guided_transit_active,
        }
        if self.guided_current_waypoint:
            guided_extra.update(
                {
                    "guided_target_name": self.guided_current_waypoint.get(
                        "target_name"
                    ),
                    "guided_target_label": self.guided_current_waypoint.get("label"),
                    "guided_object_class": self.guided_current_waypoint.get(
                        "object_class"
                    ),
                    "guided_options": list(
                        self.guided_current_waypoint.get("guided_options", [])
                    ),
                }
            )
        self.current_action_state = action_state_payload(
            action_id=self.active_action_id,
            command_id=self.active_command_id or None,
            action=action or self.active_action,
            target=target or self.active_target,
            phase=phase,
            message=message,
            goal_label=self._goal_label(goal),
            nav2_status=nav2_status,
            started_at=self.active_action_started_at,
            updated_at=utc_now_iso(),
            suggested_next_actions=suggested_next_actions,
            extra={
                "scenario": self.scenario_name,
                "route_name": self.nav_route_name,
                "route_remaining": len(self.nav_queue),
                **guided_extra,
            },
        )
        self._publish_action_state()

    def _publish_action_state(self) -> None:
        self.action_state_pub.publish(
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
            and self.active_command_id
            and result_command_id not in {recent_command_id, self.active_command_id}
        ):
            self.get_logger().warn(
                "Ignorando resultado HRI atrasado de otra orden: "
                f"result={result_command_id} active={self.active_command_id}."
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
            and self.active_command_id
            and result_command_id == self.active_command_id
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
        goal = self.marker_goals.get(marker_id)
        return (deepcopy(goal) if goal is not None else None), marker_id

    def _reject_unknown_marker(self, marker_id: str, action: str) -> None:
        known = ", ".join(sorted(self.marker_goals))
        self.status["last_message"] = (
            f"Marcador {marker_id} sin goal de navegacion (conocidos: {known})."
        )
        self.nav_queue.clear()
        self.pending_task = None
        self._set_action_state("blocked", self.status["last_message"], action=action)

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

    def _execute(self, command: HighLevelCommandMsg) -> None:
        parameters = _safe_loads(command.parameters_json)
        action = command.action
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
            if self.pending_discovery_scan:
                self._publish_discovery_inventory(
                    available=False,
                    scan_state="canceled",
                    reason="El reconocimiento se cancelo antes de producir inventario.",
                )
            self.pending_discovery_scan = False
            self._stop()
            self.status["last_message"] = "Me he detenido y la tarea queda cancelada."
            # Parada suave: cancela la tarea activa y LIBERA el runtime.
            # 'emergency_stopped' queda reservado para una emergencia real
            # con reset explicito; si el stop dejara esa fase, ninguna orden
            # normal posterior pasaria el guard (candado permanente).
            self._set_action_state(
                "canceled",
                self.status["last_message"],
                action="stop",
                suggested_next_actions=["report_status", "ask_goal"],
            )
        elif action == "emergency_abort_to_safe_zone":
            self._emergency_abort_to_safe_zone()
        elif action == "go_to_pose":
            self.nav_queue.clear()
            self.pending_task = None
            self._send_nav_goal(
                {
                    "x_m": float(parameters.get("x_m", 0.0)),
                    "y_m": float(parameters.get("y_m", 0.0)),
                    "yaw_deg": float(parameters.get("yaw_deg", 0.0)),
                    "location_name": parameters.get("location_name"),
                }
            )
        elif action == "go_to_charging_station":
            self.nav_queue.clear()
            self.pending_task = None
            self._send_nav_goal(deepcopy(self.stations["charging_station"]))
        elif action == "return_home":
            self.nav_queue.clear()
            self.pending_task = None
            # "Vuelve a casa" tambien con repliegue: siempre encuentra ruta a zona
            # segura o para seguro (era una de las ordenes que se quedaba parada).
            self._begin_recovery_nav(SAFE_ZONE_FALLBACKS, action=action)
        elif action == "patrol_route":
            self._clear_guided_route()
            route_name = str(parameters.get("route_name", "inspection"))
            self.nav_dwell_time_s = 0.0
            self.nav_route_name = route_name
            self.pending_task = None
            self.nav_queue = deepcopy(
                self.routes.get(route_name, self.routes["inspection"])
            )
            self.status["last_message"] = "Empiezo el recorrido solicitado."
            self._send_next_goal()
        elif action == "patrol_hazardous_zones":
            self._clear_guided_route()
            self.nav_route_name = "hazardous"
            self.nav_dwell_time_s = float(parameters.get("dwell_time_s", 2.0))
            self.pending_task = None
            self.nav_queue = deepcopy(self.routes["hazardous"])
            self.status["last_message"] = (
                f"Patrulla de zonas peligrosas iniciada; dwell {self.nav_dwell_time_s:.1f}s."
            )
            self._send_next_goal()
        elif action == "explore_environment":
            self._clear_guided_route()
            self.nav_route_name = "orbital_refresh"
            self.nav_dwell_time_s = 0.0
            self.pending_task = None
            self.nav_queue.clear()
            self.vision_state["mode"] = "orbital_inventory_refresh"
            self.discovery_scan_complete = True
            self.pending_discovery_scan = False
            self.pending_orbital_refresh_deadline = time.monotonic() + 1.0
            message = (
                "Actualizo la vista orbital del laboratorio sin moverme. "
                "Te resumire cualquier cambio cuando termine."
            )
            self._publish_discovery_inventory(
                available=True,
                scan_state="orbital_refreshing",
                reason=message,
            )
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
            self.nav_queue.clear()
            self.pending_task = None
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
            self.nav_queue.clear()
            self.vision_state["detected_marker"] = marker_id
            self.vision_state["mode"] = "inspection_requested"
            self.arm_state["pose"] = "ready"
            self.pending_task = {"action": action, "marker_id": marker_id}
            self._send_nav_goal(goal)
        elif action == "inspect_hazard_zone":
            self.nav_queue.clear()
            self.vision_state["mode"] = "hazard_inspection_requested"
            self.arm_state["pose"] = "inspection"
            self.pending_task = {"action": action, "zone": "hazard_dump"}
            self._send_nav_goal(deepcopy(self.stations["hazard_dump"]))
        elif action == "find_visual_target":
            target_name = str(parameters.get("target_name", "yellow_target"))
            color = str(parameters.get("color", "yellow"))
            self.nav_queue.clear()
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
            fallback = self.stations["yellow_target"]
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
            resolved_key, dynamic_goal = self._object_navigation_goal(parameters)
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
            self.nav_queue.clear()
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
            camera = str(parameters.get("camera", "external"))
            self.last_snapshot_camera = camera
            key = "external_snapshots" if camera == "external" else "front_snapshots"
            self.vision_state[key] = int(self.vision_state[key]) + 1
            self.vision_state["mode"] = f"snapshot_{camera}"
            snapshot = self._save_snapshot(camera)
            if snapshot is None:
                self.status["last_message"] = (
                    "No he podido registrar la imagen; la cámara sigue disponible "
                    "y puedo volver a intentarlo."
                )
                self._set_action_state(
                    "failed",
                    self.status["last_message"],
                    suggested_next_actions=["take_snapshot", "report_status"],
                )
            else:
                self.status["last_snapshot"] = snapshot
                self.snapshot_event_pub.publish(
                    String(data=json.dumps(snapshot, sort_keys=True))
                )
                self._complete_action(action)
        elif action == "arm_ready":
            self.arm_state["pose"] = "ready"
            self._complete_action(action)
        elif action == "arm_stow":
            self.arm_state["pose"] = "stowed"
            self._complete_action(action)
        elif action == "gripper_open":
            held_key = str(self.arm_state.get("held_object") or "")
            if held_key in self.object_runtime:
                released = self.object_runtime[held_key]
                self.interaction_animation = {
                    "action": "release_object",
                    "completion_action": action,
                    "object_key": held_key,
                    "started_at": time.monotonic(),
                    "start_x_m": float(released["x_m"]),
                    "start_y_m": float(released["y_m"]),
                    "start_z_m": float(released.get("z_offset_m") or 0.48),
                    "last_phase": "accepted",
                }
                released["interaction_state"] = "release_in_progress"
                self.status["mode"] = "simulated_interaction"
                self.status["last_message"] = (
                    "Bajo el objeto de forma controlada y después abro la pinza."
                )
                self._set_action_state("interacting", self.status["last_message"])
            else:
                self.arm_state["gripper"] = "open"
                self._complete_action(action)
        elif action == "gripper_close":
            self.arm_state["gripper"] = "closed"
            self._complete_action(action)
        elif action in {"inspect", "status", "report_status"}:
            pose = self.status.get("robot_pose")
            pose_text = (
                f" Estoy en x={pose.get('x_m')}, y={pose.get('y_m')}."
                if isinstance(pose, dict)
                else ""
            )
            route_label = GUIDED_ROUTE_PUBLIC.get(str(self.guided_route_id), {}).get(
                "label", "recorrido guiado"
            )
            guided_text = (
                f" El {route_label} espera una eleccion en "
                f"el objetivo {self.guided_route_index + 1} de {self.guided_route_total}."
                if self.guided_route_active
                else ""
            )
            self._complete_action(
                action,
                default=(
                    "Estado actualizado: runtime preparado y controles de "
                    f"seguridad activos.{pose_text}{guided_text}"
                ),
            )

        self._publish_dynamic_outputs()
        self._publish_status()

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
            inventory = self._publish_discovery_inventory()
            detections = inventory.get("detections", [])
            count = len(detections) if isinstance(detections, list) else 0
            self.pending_discovery_scan = False
            self.discovery_scan_complete = True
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
        self._cancel_interaction_animation()
        self._publish_zero_twist()
        self.motion_twist = None
        self.motion_kind = None

    def _cancel_interaction_animation(self) -> None:
        animation = self.interaction_animation
        if not isinstance(animation, dict):
            self.button_depression_m = 0.0
            return
        action = str(animation.get("action") or "")
        object_key = str(animation.get("object_key") or "")
        runtime = self.object_runtime.get(object_key)
        if isinstance(runtime, dict) and action in {"grasp_object", "release_object"}:
            runtime.update(
                {
                    "held": False,
                    "interaction_state": "available",
                    "z_offset_m": 0.0,
                }
            )
            self.arm_state.update(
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

    def _start_guided_route(self, route_name: str) -> None:
        route = self.routes.get(route_name)
        if not route_name.startswith("guided_") or not route:
            self.status["last_message"] = f"Recorrido guiado desconocido: {route_name}."
            self._set_action_state("blocked", self.status["last_message"])
            return
        if self.scenario_name not in {"lab_semantic", "lab_stress"}:
            self.status["last_message"] = (
                "Los recorridos guiados completos requieren el escenario "
                "Semantico o Stress, donde todos sus objetivos estan visibles."
            )
            self._set_action_state("blocked", self.status["last_message"])
            return
        self._cancel_navigation(clear_workflow=True)
        self.guided_route_active = True
        self.guided_route_id = route_name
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
        if not self.guided_route_active:
            self.status["last_message"] = (
                "No hay un recorrido guiado activo. Inicia una ruta guiada primero."
            )
            self._set_action_state("blocked", self.status["last_message"])
            return
        if self.active_nav_goal is not None or self.nav_request_pending:
            self.status["last_message"] = (
                "El recorrido ya esta navegando hacia el objetivo actual."
            )
            self._set_action_state("blocked", self.status["last_message"])
            return
        if not self.nav_queue:
            route_id = self.guided_route_id or "guiado"
            route_public = GUIDED_ROUTE_PUBLIC.get(route_id, {})
            self.status["mode"] = "ready"
            self.status["last_message"] = str(
                route_public.get("completion")
                or "Recorrido guiado completado. Estoy detenido y disponible."
            )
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
        self._send_next_guided_goal()

    def _send_next_guided_goal(self) -> None:
        if not self.nav_queue:
            self._continue_guided_route()
            return
        self.guided_route_index += 1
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
        runtime = self.object_runtime.setdefault(
            object_key,
            {
                "x_m": float(item["x_m"]),
                "y_m": float(item["y_m"]),
                "z_offset_m": 0.0,
                "held": False,
                "interaction_state": "available",
            },
        )
        return object_key, item, runtime

    def _object_navigation_goals(
        self,
        parameters: dict[str, object],
        *,
        action: str | None = None,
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
            if other_key == object_key or bool(other_runtime.get("held")):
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
            escape_goal=(
                float(SAFE_ZONE_FALLBACKS[0]["x_m"]),
                float(SAFE_ZONE_FALLBACKS[0]["y_m"]),
            ),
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
    ) -> tuple[str | None, dict[str, object] | None]:
        object_key, goals = self._object_navigation_goals(parameters)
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
        }
        self.vision_state["mode"] = f"approaching_for_{action}:{target_name}"
        public_target = _public_token(target_name, "el objeto")
        self.status["last_message"] = (
            f"Me acerco a {public_target} y, cuando esté bien colocado, "
            "realizo la acción."
        )
        self._send_nav_goal(deepcopy(approach_goals[0]))

    def _retry_interaction_navigation(self, nav2_status: object) -> bool:
        task = self.pending_task
        if not isinstance(task, dict) or str(task.get("action")) not in {
            "push_object",
            "grasp_object",
            "press_button",
        }:
            return False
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
                "No tengo odometria suficiente para verificar que estoy al alcance "
                "del objeto; no ejecuto la interaccion a distancia."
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
                f"Nav2 me ha dejado demasiado lejos de {public_target} "
                f"({distance:.2f} m). No simulo el contacto; puedo recalcular la "
                "aproximacion."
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
        if distance is None or distance > reach_m + 0.06:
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
        push_dx, push_dy = self._push_vector(runtime)
        self.interaction_animation = {
            "action": action,
            "object_key": object_key,
            "started_at": time.monotonic(),
            "start_x_m": float(runtime["x_m"]),
            "start_y_m": float(runtime["y_m"]),
            "push_dx_m": push_dx,
            "push_dy_m": push_dy,
            "last_phase": "accepted",
            "contact_distance_m": distance,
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

    def _push_vector(self, runtime: dict[str, object]) -> tuple[float, float]:
        object_x = float(runtime["x_m"])
        object_y = float(runtime["y_m"])
        if self.current_pose is None:
            return (0.42, 0.0)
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
            return (-distance * dx / norm, -distance * dy / norm)
        return (distance * dx / norm, distance * dy / norm)

    def _held_world_pose(self) -> tuple[float, float, float]:
        if self.current_pose is None:
            return (0.32, 0.0, 0.48)
        yaw = self.current_yaw or 0.0
        return (
            self.current_pose[0] + 0.34 * math.cos(yaw),
            self.current_pose[1] + 0.34 * math.sin(yaw),
            0.48,
        )

    def _tick_interaction_animation(self) -> None:
        animation = self.interaction_animation
        if not isinstance(animation, dict):
            held_key = str(self.arm_state.get("held_object") or "")
            if held_key in self.object_runtime:
                x_m, y_m, z_m = self._held_world_pose()
                runtime = self.object_runtime[held_key]
                runtime.update({"x_m": x_m, "y_m": y_m, "z_offset_m": z_m})
                self._sync_gazebo_object(held_key)
            return
        action = str(animation["action"])
        object_key = str(animation["object_key"])
        runtime = self.object_runtime[object_key]
        frame = simulation_interaction_frame(
            action,
            time.monotonic() - float(animation["started_at"]),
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
        self.status["interaction_evidence"] = {
            "action": action,
            "target": object_key,
            "phase": frame.phase,
            "progress": round(frame.progress, 3),
            "complete": frame.complete,
            "proximity": deepcopy(self.status.get("interaction_proximity")),
            "rviz_kinematic": True,
            "orbital_gazebo_visible": True,
            "gazebo_entity_state": dict(self.gazebo_entity_updates),
        }
        self._sync_gazebo_object(object_key)
        if action == "press_button":
            self._sync_gazebo_button_plunger(object_key)
        if not frame.complete:
            return

        if action == "grasp_object":
            runtime.update({"held": True, "interaction_state": "held"})
            self.arm_state["held_object"] = object_key
        elif action == "release_object":
            runtime.update(
                {
                    "held": False,
                    "interaction_state": "available",
                    "z_offset_m": 0.0,
                }
            )
            self.arm_state["held_object"] = None
        else:
            runtime.update({"held": False, "interaction_state": "available"})
            self.arm_state["held_object"] = None
        self.button_depression_m = 0.0
        if action == "press_button":
            self._sync_gazebo_button_plunger(object_key)
        self.interaction_animation = None
        self.interaction_approach = None
        self.pending_task = None
        self.status["mode"] = "ready"
        self._publish_discovery_inventory(scan_state="orbital_ready")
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
        request.state.pose.position.x = float(runtime["x_m"]) - float(item["x_m"])
        request.state.pose.position.y = float(runtime["y_m"]) - float(item["y_m"])
        request.state.pose.position.z = float(runtime.get("z_offset_m") or 0.0)
        request.state.pose.orientation.w = 1.0
        future = self.gazebo_state_client.call_async(request)
        future.add_done_callback(
            lambda completed, key=object_key: self._record_gazebo_update(key, completed)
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
        request.state.pose.position.y = float(self.button_depression_m)
        request.state.pose.orientation.w = 1.0
        future = self.gazebo_state_client.call_async(request)
        future.add_done_callback(
            lambda completed, key=object_key: self._record_gazebo_update(
                f"{key}_plunger", completed
            )
        )

    def _record_gazebo_update(self, object_key: str, future: Any) -> None:
        try:
            response = future.result()
            success = bool(response is not None and response.success)
            message = str(response.status_message if response is not None else "")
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

    def _next_discovery_inventory_revision(self) -> str:
        candidate = datetime.now(timezone.utc)
        if self.discovery_inventory_revision is not None:
            previous = datetime.fromisoformat(self.discovery_inventory_revision)
            if candidate <= previous:
                candidate = previous + timedelta(microseconds=1)
        revision = candidate.isoformat(timespec="microseconds")
        self.discovery_inventory_revision = revision
        return revision

    def _publish_orbital_perception(self) -> None:
        """Refresh inventory and health without rotating the simulated base."""

        inventory = self._publish_discovery_inventory(scan_state="orbital_live")
        detections = inventory.get("detections")
        detection_count = len(detections) if isinstance(detections, list) else 0
        image_age_s = (
            None
            if self.latest_orbital_image is None
            else max(0.0, time.monotonic() - self.latest_orbital_image_received_at)
        )
        payload = simulation_perception_health_payload(
            updated_at=utc_now_iso(),
            scenario=self.scenario_name,
            orbital_image_age_s=image_age_s,
            detection_count=detection_count,
        )
        msg = String()
        msg.data = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        self.perception_health_pub.publish(msg)

    def _publish_discovery_inventory(
        self,
        *,
        available: bool = True,
        scan_state: str = "ready",
        reason: str = "",
    ) -> dict[str, object]:
        revision = self._next_discovery_inventory_revision()
        if available:
            inventory = discovery_inventory_for_scenario(
                self.scenario_name,
                updated_at=revision,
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
                    detection.update(
                        {
                            "x_m": round(x_m, 3),
                            "y_m": round(y_m, 3),
                            "distance_m": round(
                                math.hypot(x_m - origin_x, y_m - origin_y), 3
                            ),
                            "bearing_deg": round(
                                math.degrees(
                                    math.atan2(y_m - origin_y, x_m - origin_x)
                                ),
                                1,
                            ),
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
        self.nav_queue.clear()
        self.pending_task = None
        self.nav_dwell_until = 0.0
        self.nav_dwell_time_s = 0.0
        self.nav_route_name = None
        self._cancel_navigation(clear_workflow=True)
        self._publish_zero_twist()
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

    def _cancel_navigation(self, clear_workflow: bool = True) -> None:
        self.nav_generation += 1
        self.deferred_nav_goal = None
        self.nav_goal_deadline = 0.0
        if self.active_nav_goal is not None or self.nav_request_pending:
            self.nav_cancel_pending = True
            self.nav_cancel_deadline = time.monotonic() + self.nav_cancel_timeout_s
            if self.active_nav_goal is not None:
                self.active_nav_goal.cancel_goal_async()
            self.active_nav_goal = None
            self._set_action_state("canceled", "Cancelando navegacion activa.")
        if clear_workflow:
            self._clear_recovery()
            self.nav_queue.clear()
            self.pending_task = None
            self.interaction_approach = None
            self.nav_dwell_until = 0.0
            self.nav_dwell_time_s = 0.0
            self._clear_guided_route()

    def _send_next_goal(self) -> None:
        self.nav_dwell_until = 0.0
        if self.nav_queue:
            self._send_nav_goal(self.nav_queue.pop(0))
        else:
            self.nav_route_name = None
            self.status["mode"] = "ready"
            self.status["last_message"] = "Patrulla Nav2 completada."
            self._set_action_state(
                "completed",
                self.status["last_message"],
                suggested_next_actions=[
                    "report_status",
                    "take_snapshot",
                    "return_home",
                    "new_task",
                ],
            )
            self._publish_status()

    def _send_nav_goal(self, goal: dict[str, object]) -> None:
        if not self._goal_inside_geofence(goal):
            self.status.update(
                {
                    "mode": "geofence_blocked",
                    "last_goal": deepcopy(goal),
                    "last_message": "Objetivo Nav2 bloqueado por geofence software.",
                }
            )
            self.nav_queue.clear()
            self.pending_task = None
            self._set_action_state("blocked", self.status["last_message"], goal=goal)
            self._publish_status()
            return
        if self.motion_twist is not None:
            self._publish_zero_twist()
            self.motion_twist = None
            self.motion_kind = None
        if (
            self.active_nav_goal is not None
            or self.nav_cancel_pending
            or self.nav_request_pending
        ):
            self.nav_generation += 1
            self.deferred_nav_goal = deepcopy(goal)
            self.nav_cancel_pending = True
            self.nav_cancel_deadline = time.monotonic() + self.nav_cancel_timeout_s
            if self.active_nav_goal is not None:
                self.active_nav_goal.cancel_goal_async()
                self.active_nav_goal = None
            self.status.update(
                {
                    "mode": "nav_preempting",
                    "last_goal": deepcopy(goal),
                    "last_message": "Cancelando objetivo anterior antes de enviar el nuevo a Nav2.",
                }
            )
            self._set_action_state("preempting", self.status["last_message"], goal=goal)
            self._publish_status()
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
        self.nav_goal_deadline = time.monotonic() + self.nav_goal_timeout_s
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
                "last_message": "Enviando objetivo real a Nav2 NavigateToPose.",
            }
        )
        if not self.nav_client.wait_for_server(timeout_sec=2.0):
            self.nav_goal_deadline = 0.0
            self.status["last_message"] = "Nav2 NavigateToPose no disponible."
            self._set_action_state("failed", self.status["last_message"], goal=goal)
            self.get_logger().warn(str(self.status["last_message"]))
            return
        self._set_action_state("dispatching", self.status["last_message"], goal=goal)
        nav_goal = NavigateToPose.Goal()
        nav_goal.pose = pose
        self.nav_request_pending = True
        future = self.nav_client.send_goal_async(nav_goal)
        future.add_done_callback(
            lambda result, target_generation=generation: self._goal_response_callback(
                result, target_generation
            )
        )

    def _goal_response_callback(self, future: Any, generation: int) -> None:
        try:
            goal_handle = future.result()
        except (
            Exception
        ) as exc:  # noqa: BLE001 - ROS action futures surface middleware errors.
            self.nav_request_pending = False
            self.nav_goal_deadline = 0.0
            self.status["mode"] = "nav_error"
            self.status["last_message"] = f"Error enviando objetivo a Nav2: {exc}"
            self._set_action_state("failed", self.status["last_message"])
            self._publish_status()
            return
        if generation != self.nav_generation:
            self.nav_request_pending = False
            if goal_handle.accepted:
                self.nav_cancel_pending = True
                self.nav_cancel_deadline = time.monotonic() + self.nav_cancel_timeout_s
                goal_handle.cancel_goal_async()
                goal_handle.get_result_async().add_done_callback(
                    lambda result, old_generation=generation: self._goal_result_callback(
                        result, old_generation
                    )
                )
            elif self.deferred_nav_goal is not None:
                deferred_goal = self.deferred_nav_goal
                self.deferred_nav_goal = None
                self._dispatch_nav_goal(deferred_goal)
            return
        self.nav_request_pending = False
        if not goal_handle.accepted:
            self.nav_goal_deadline = 0.0
            if self._retry_interaction_navigation("rejected"):
                return
            self.status["mode"] = "nav_rejected"
            self.status["last_message"] = "Nav2 rechazo el objetivo solicitado."
            self._set_action_state("failed", self.status["last_message"])
            self._publish_status()
            return
        self.active_nav_goal = goal_handle
        self.status["last_message"] = "Objetivo aceptado; Nav2 esta navegando."
        self._set_action_state(
            "navigating",
            self.status["last_message"],
            goal=(
                self.status.get("last_goal")
                if isinstance(self.status.get("last_goal"), dict)
                else None
            ),
        )
        goal_handle.get_result_async().add_done_callback(
            lambda result, target_generation=generation: self._goal_result_callback(
                result, target_generation
            )
        )

    def _goal_result_callback(self, future: Any, generation: int) -> None:
        if generation != self.nav_generation:
            # A late result from a canceled goal must not clear the deadline of
            # the replacement goal already in flight.
            if self.active_nav_goal is None and not self.nav_request_pending:
                self.nav_cancel_pending = False
                self.nav_cancel_deadline = 0.0
            if (
                self.active_nav_goal is None
                and not self.nav_request_pending
                and self.deferred_nav_goal is not None
            ):
                deferred_goal = self.deferred_nav_goal
                self.deferred_nav_goal = None
                self._dispatch_nav_goal(deferred_goal)
            return
        self.active_nav_goal = None
        self.nav_cancel_pending = False
        self.nav_cancel_deadline = 0.0
        self.nav_goal_deadline = 0.0
        try:
            result = future.result()
            status = int(result.status)
        except (
            Exception
        ) as exc:  # noqa: BLE001 - keep TaskManager from hanging on DDS errors.
            self._clear_recovery()
            self.status["mode"] = "nav_error"
            self.status["last_message"] = f"Error recibiendo resultado Nav2: {exc}"
            self.nav_queue.clear()
            self.pending_task = None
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
            self.status["mode"] = "nav_failed"
            self.status["last_message"] = f"Nav2 termino con estado {status}."
            self.nav_queue.clear()
            self.pending_task = None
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
        if self.pending_task:
            action = str(self.pending_task.get("action"))
            marker_id = str(self.pending_task.get("marker_id", "23"))
            if action == "inspect_marker":
                self.arm_state["pose"] = "inspection"
                self.vision_state["mode"] = "inspection_complete_mock"
                self.status["last_message"] = (
                    f"Inspeccion mock completada sobre ArUco {marker_id}; base movida por Nav2."
                )
            elif action == "inspect_hazard_zone":
                self.arm_state["pose"] = "inspection"
                self.vision_state["mode"] = "hazard_inspection_complete_mock"
                self.status["last_message"] = (
                    "Inspeccion mock completada en zona de material peligroso; "
                    "camara/ArUco real pendiente."
                )
            elif action == "find_visual_target":
                color = str(self.pending_task.get("color", "yellow"))
                self.arm_state["pose"] = "inspection"
                self.vision_state["mode"] = "visual_target_found_mock"
                self.status["last_message"] = (
                    f"Objetivo visual {color} localizado en simulacion; "
                    "percepcion real pendiente."
                )
            elif action == "pick_marker_object":
                self.arm_state.update(
                    {
                        "pose": "pick",
                        "gripper": "closed",
                        "held_object": f"sample_{marker_id}",
                    }
                )
                self.vision_state["mode"] = "pick_complete_mock"
                self.status["last_message"] = (
                    f"Recogida mock completada en ArUco {marker_id}; MoveIt/D1 pendiente."
                )
            elif action in {"push_object", "grasp_object", "press_button"}:
                parameters = self.pending_task.get("parameters")
                retry_goals = self.pending_task.get("approach_goals")
                navigation_attempt = int(
                    self.pending_task.get("navigation_attempt") or 1
                )
                self.pending_task = None
                self._begin_interaction_approach(
                    action,
                    parameters if isinstance(parameters, dict) else {},
                    retry_goals=(
                        retry_goals if isinstance(retry_goals, list) else None
                    ),
                    navigation_attempt=navigation_attempt,
                )
                self._publish_dynamic_outputs()
                self._publish_status()
                return
            self.pending_task = None
        elif self.nav_queue:
            if self.nav_dwell_time_s > 0:
                self.nav_dwell_until = time.monotonic() + self.nav_dwell_time_s
                self.status["mode"] = "route_dwell"
                self.status["last_message"] = (
                    f"Esperando {self.nav_dwell_time_s:.1f}s antes del siguiente waypoint."
                )
                self._set_action_state("dwell", self.status["last_message"])
                self._publish_status()
            else:
                self._send_next_goal()
            return
        else:
            self._complete_action(
                self.active_action,
                default="Objetivo Nav2 alcanzado.",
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
        self._tick_interaction_animation()
        if self.nav_dwell_until and time.monotonic() >= self.nav_dwell_until:
            self.nav_dwell_until = 0.0
            self._send_next_goal()

    def _tick_orbital_refresh(self) -> None:
        if self.pending_orbital_refresh_deadline <= 0.0:
            return
        if time.monotonic() < self.pending_orbital_refresh_deadline:
            return
        self.pending_orbital_refresh_deadline = 0.0
        inventory = self._publish_discovery_inventory(scan_state="orbital_ready")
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
            self.nav_cancel_pending
            and self.nav_cancel_deadline > 0.0
            and now > self.nav_cancel_deadline
        ):
            # Simulation must recover from a missing Nav2 cancellation callback.
            # Hardware never uses this adapter and keeps explicit recovery gates.
            self.nav_cancel_pending = False
            self.nav_cancel_deadline = 0.0
            self.nav_request_pending = False
            deferred_goal = self.deferred_nav_goal
            self.deferred_nav_goal = None
            if deferred_goal is not None:
                self.status["last_message"] = (
                    "Nav2 no confirmo la cancelacion; continuo con la nueva orden "
                    "en simulacion."
                )
                self._dispatch_nav_goal(deferred_goal)
            else:
                self.status["mode"] = "ready"
                self.status["last_message"] = (
                    "Cancelacion completada por tiempo limite; listo para otra orden."
                )
                self._publish_status()
            return
        if self.active_nav_goal is None or self.nav_goal_deadline <= 0.0:
            return
        if now <= self.nav_goal_deadline:
            return
        self.nav_goal_deadline = 0.0
        self.nav_generation += 1
        try:
            self.active_nav_goal.cancel_goal_async()
        except Exception as exc:  # noqa: BLE001 - DDS/action cancellation can fail.
            self.get_logger().warn(f"No se pudo cancelar Nav2 tras timeout: {exc}")
        self.active_nav_goal = None
        if self.recovery_active:
            # Keep the recovery transaction alive. The next fallback remains
            # deferred until Nav2 confirms cancellation (or its own timeout).
            self.nav_cancel_pending = True
            self.nav_cancel_deadline = now + self.nav_cancel_timeout_s
            self._publish_zero_twist()
            self.status["mode"] = "recovery_retry"
            self.status["last_message"] = (
                "Ese acceso no ha progresado; pruebo el siguiente punto seguro."
            )
            self._advance_recovery(0)
            if not self.recovery_active:
                self.nav_cancel_pending = False
                self.nav_cancel_deadline = 0.0
            return
        self._publish_zero_twist()
        if self._retry_interaction_navigation("timeout"):
            return
        self.nav_cancel_pending = False
        self._clear_recovery()
        self.nav_queue.clear()
        self.pending_task = None
        if self.guided_route_active:
            self._clear_guided_route()
        self.status["mode"] = "nav_timeout"
        self.status["last_message"] = (
            "Nav2 no confirmo avance suficiente dentro del tiempo de seguridad; "
            "objetivo cancelado para liberar la consola HRI."
        )
        self._set_action_state(
            "failed",
            self.status["last_message"],
            nav2_status="timeout",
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
            sample.pose.position.x = -0.4
            sample.pose.position.y = 1.2
            sample.pose.position.z = 0.13
            sample.scale.x = sample.scale.y = sample.scale.z = 0.2
            sample.color.r, sample.color.g, sample.color.b = (0.98, 0.72, 0.08)
            sample.color.a = 0.15 if self.arm_state["held_object"] else 0.95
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
        joint_state.name = [
            "d1_mock_shoulder_pan",
            "d1_mock_shoulder_lift",
            "d1_mock_elbow",
            "d1_mock_wrist",
            "d1_mock_gripper_left",
            "d1_mock_gripper_right",
        ]
        gripper = 0.04 if self.arm_state["gripper"] == "open" else 0.012
        if arm_pose in {"pick", "grasp"}:
            positions = [0.15, 0.85, -0.7, 0.28, gripper, gripper]
        elif arm_pose == "push":
            positions = [0.0, 1.0, -0.9, 0.18, gripper, gripper]
        elif arm_pose == "press":
            positions = [-0.08, 0.88, -0.72, 0.12, gripper, gripper]
        elif arm_pose == "carry":
            positions = [0.0, 0.55, -0.3, 0.1, gripper, gripper]
        elif arm_pose == "lowering":
            positions = [0.0, 0.9, -0.78, 0.15, gripper, gripper]
        elif arm_pose == "reaching":
            positions = [0.0, 0.8, -0.6, 0.16, gripper, gripper]
        elif ready:
            positions = [0.0, 0.65, -0.45, 0.2, gripper, gripper]
        else:
            positions = [0.0, 0.1, -0.2, 0.0, gripper, gripper]
        joint_state.position = positions
        joint_state.velocity = [0.0] * len(positions)
        joint_state.effort = [0.0] * len(positions)
        self.d1_joint_pub.publish(joint_state)

    def _save_snapshot(self, camera: str) -> dict[str, object] | None:
        live_orbital = (
            camera == "external"
            and self.latest_orbital_image is not None
            and time.monotonic() - self.latest_orbital_image_received_at <= 2.0
        )
        if camera == "external" and not live_orbital:
            return None
        image = (
            self.latest_orbital_image
            if live_orbital and self.latest_orbital_image is not None
            else self._render_camera_image(camera)
        )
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
                    "gazebo_orbital_camera"
                    if live_orbital
                    else "simulated_robot_camera"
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
        self.front_image_pub.publish(self._render_camera_image("front"))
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
