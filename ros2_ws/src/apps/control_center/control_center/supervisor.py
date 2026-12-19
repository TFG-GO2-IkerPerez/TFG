from __future__ import annotations

import importlib.util
import json
import os
import platform
import re
import signal
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
import uuid
import zipfile
from collections import deque
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
import sys
from typing import Any, Callable

from .action_catalog import build_action_context
from .gpu_watchdog import collect_resource_snapshot


SIMULATION_SCENARIOS = {
    "lab_basic": "Basico",
    "lab_semantic": "Semantico",
    "lab_obstacles": "Obstaculos",
    "lab_interaction": "Interaccion",
    "lab_discovery": "Descubrimiento",
    "lab_office": "Oficina",
    "lab_stress": "Stress",
}
DEFAULT_PRODUCT_SCENARIO = "lab_discovery"
HRI_OFFLINE_RELEASE_SCHEMA = "tfg.hri-offline-release.v2"
HRI_OFFLINE_RELEASE_VERSION = "2026.07.hri-offline-release-v2"
HRI_OFFLINE_RELEASE_MAX_AGE_S = 24 * 60 * 60
HRI_OFFLINE_RELEASE_FUTURE_SKEW_S = 5 * 60
GO2_APPROVAL_PROFILE_BY_MODE = {
    "HARDWARE_MICRO_LAB": "micro_lab",
    "HARDWARE_MAPPED_LAB": "mapped_lab",
    "HARDWARE_FULL_LAB": "full_lab",
}

VOICE_BACKENDS = {"mock", "whisper", "openai"}
RMW_IMPLEMENTATIONS = {"rmw_cyclonedds_cpp"}
ROS_LOCALHOST_VALUES = {"0", "1", ""}
TRANSITION_OPERATIONS = {"starting", "stopping"}
PROCESS_TERM_TIMEOUT_S = 2.0
PROCESS_KILL_TIMEOUT_S = 1.0
SIMULATION_RESIDUAL_PATTERN = (
    "gzserver.*tfg_semantic_lab|gzclient|rviz2.*voice_nav2_sim_demo|"
    "ros2 launch nav2_bringup|go2_visual|turtlebot_legacy|"
    "robot_state_publisher.*turtlebot3|turtlebot_hri_adapter|"
    "controller_server|planner_server|bt_navigator|"
    "waypoint_follower|velocity_smoother"
)
STARTUP_LOG_MILESTONES: tuple[tuple[str, str, str, str], ...] = (
    (
        "ros_build",
        "Summary:",
        "info",
        "Paquetes ROS preparados.",
    ),
    (
        "gazebo_factory",
        "Gazebo factory listo",
        "pass",
        "Gazebo listo para insertar el robot.",
    ),
    (
        "cmd_vel_safe",
        "cadena fail-closed lista",
        "pass",
        "Cadena de seguridad /cmd_vel_safe lista.",
    ),
    (
        "nav2_ready",
        "Nav2 operativo",
        "pass",
        "Nav2 operativo y pose inicial publicada.",
    ),
    (
        "gateway_build",
        "PROGRESO: build gateway sigue activo",
        "info",
        "Build del gateway de voz en progreso.",
    ),
    (
        "voice_gateway",
        "Arrancando Voice Gateway",
        "info",
        "Voice Gateway arrancando en red local.",
    ),
    (
        "demo_ready",
        "[PASS] Demo lista",
        "pass",
        "Demo lista.",
    ),
)
ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")


def start_failure_detail(log_file: Path, return_code: int) -> str:
    fallback = f"Arranque fallo con codigo {return_code}"
    try:
        lines = log_file.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return fallback

    for raw_line in reversed(lines[-100:]):
        line = ANSI_ESCAPE_RE.sub("", raw_line).strip()
        if line.startswith("[FAIL]"):
            detail = line.removeprefix("[FAIL]").strip()
            if detail:
                return detail
    return fallback


ROSBAG_PRESETS = {
    "simulation_core": [
        "/tf",
        "/tf_static",
        "/odom",
        "/cmd_vel",
        "/scan",
        "/map",
        "/plan",
        "/go2/front_camera/image_raw",
        "/tfg/hri/status",
        "/tfg/hri/action_state",
    ],
    "go2_observability": [
        "/tf",
        "/tf_static",
        "/utlidar/robot_odom",
        "/utlidar/robot_pose",
        "/utlidar/cloud",
        "/frontvideostream",
        "/sportmodestate",
        "/lowstate",
        "/rosout",
    ],
    "all": [],
}
GATEWAY_CONTRACT_ENDPOINTS = {
    "action_contract": "/api/action-contract",
    "runtime_contract": "/api/runtime-contract",
    "go2_real_adapter_contract": "/api/go2-real-adapter-contract",
    "hri_contract_audit": "/api/hri-contract-audit",
    "semantic_interpreter_candidate_schema": (
        "/api/semantic-interpreter-candidate-schema"
    ),
}
GATEWAY_READ_ENDPOINTS = {
    *GATEWAY_CONTRACT_ENDPOINTS.values(),
    "/api/asr/status",
    "/api/lab-voice-cheatsheet",
    "/api/perception/inventory",
    "/api/runtime/go2-bridge",
    "/api/runtime/motion-safety",
}
GATEWAY_EMERGENCY_STOP_ENDPOINT = "/api/emergency-stop"
BUSY_ACTION_PHASES = {"accepted", "dispatching", "navigating", "dwell", "preempting"}
TERMINAL_ACTION_PHASES = {
    "completed",
    "failed",
    "blocked",
    "canceled",
    "emergency_stopped",
    "awaiting_choice",
}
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
}
GUIDE_COLOR_LABELS_ES: dict[str, str] = {
    "black": "negra",
    "blue": "azul",
    "brown": "marron",
    "green": "verde",
    "grey": "gris",
    "orange": "naranja",
    "purple": "morada",
    "red": "roja",
    "white": "blanca",
    "yellow": "amarilla",
}

REDACTION_TOKEN = "[REDACTED]"
SENSITIVE_KEY_RE = re.compile(
    r"(API[_-]?KEY|TOKEN|SECRET|PASSWORD|CREDENTIAL|AUTH|PRIVATE[_-]?KEY)",
    re.IGNORECASE,
)
SENSITIVE_ASSIGNMENT_RE = re.compile(
    r"\b([A-Z0-9_]*(?:API[_-]?KEY|TOKEN|SECRET|PASSWORD|CREDENTIAL|AUTH|PRIVATE[_-]?KEY)[A-Z0-9_]*)\b"
    r"\s*[:=]\s*"
    r"(?:'[^']*'|\"[^\"]*\"|[^\s,\]\}\)]+)",
    re.IGNORECASE,
)
SECRET_VALUE_RES = (
    re.compile(r"\bsk-proj-[A-Za-z0-9_-]{12,}\b"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{12,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b"),
    re.compile(r"\bgh[pousr]_[0-9A-Za-z_]{20,}\b"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
)
CREDENTIAL_URI_RE = re.compile(r"(https?://[^:/\s]+:)[^@/\s]+(@)")


def sanitize_evidence_value(value: Any, *, key: str = "") -> Any:
    if SENSITIVE_KEY_RE.search(key):
        return REDACTION_TOKEN if value not in (None, "") else value
    if isinstance(value, str):
        redacted = CREDENTIAL_URI_RE.sub(r"\1" + REDACTION_TOKEN + r"\2", value)
        redacted = SENSITIVE_ASSIGNMENT_RE.sub(
            lambda match: f"{match.group(1)}={REDACTION_TOKEN}", redacted
        )
        for pattern in SECRET_VALUE_RES:
            redacted = pattern.sub(REDACTION_TOKEN, redacted)
        return redacted
    if isinstance(value, dict):
        return {
            str(item_key): sanitize_evidence_value(item_value, key=str(item_key))
            for item_key, item_value in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [sanitize_evidence_value(item) for item in value]
    return value


PRODUCT_MODES = {
    "IDLE",
    "SIMULATION",
    "HARDWARE_SAFE_LAB",
    "HARDWARE_MICRO_LAB",
    "HARDWARE_MAPPED_LAB",
    "HARDWARE_FULL_LAB",
}

REAL_MODE_POLICIES = {
    "HARDWARE_SAFE_LAB": {
        "label": "Go2 seguro",
        "movement": "blocked",
        "requires_presence": False,
        "requires_map": False,
        "requires_full_enable": False,
        "description": "Conexion, camaras, topics, rosbag y parada. No publica movimiento real.",
    },
    "HARDWARE_MICRO_LAB": {
        "label": "Go2 micro-movimientos",
        "movement": "micro",
        "requires_presence": True,
        "requires_map": False,
        "requires_full_enable": False,
        "description": "Permite pasos muy cortos y acciones presenciales con confirmacion tecnica.",
    },
    "HARDWARE_MAPPED_LAB": {
        "label": "Go2 navegacion con mapa",
        "movement": "mapped",
        "requires_presence": True,
        "requires_map": True,
        "requires_full_enable": False,
        "description": "Permite navegacion real solo si existe mapa de laboratorio validado.",
    },
    "HARDWARE_FULL_LAB": {
        "label": "Go2 completo",
        "movement": "full",
        "requires_presence": True,
        "requires_map": True,
        "requires_full_enable": True,
        "description": "Modo final futuro. Requiere habilitacion explicita y no es el modo por defecto.",
    },
}

TECHNICAL_TESTS = {
    "doctor_bootstrap_ready": {
        "label": "Doctor base",
        "command": ["bash", "scripts/doctor_bootstrap_ready.sh"],
        "timeout": 120,
    },
    "doctor_robotics_tools": {
        "label": "Doctor ROS/Nav2/Gazebo",
        "command": ["bash", "scripts/doctor_ubuntu_robotics_tools.sh"],
        "timeout": 180,
    },
    "doctor_go2_network": {
        "label": "Doctor red laboratorio",
        "command": ["bash", "scripts/doctor_ros_lab_network.sh"],
        "timeout": 120,
    },
    "go2_static_readiness": {
        "label": "Readiness Go2 estatico",
        "command": [
            "bash",
            "scripts/go2_lab_static_readiness.sh",
            "--no-preflight",
            "--no-ping",
            "--no-probe",
        ],
        "timeout": 120,
    },
    "smoke_contract": {
        "label": "Smoke contrato voz/Nav2",
        "command": ["bash", "scripts/smoke_voice_nav2_contract.sh"],
        "timeout": 180,
    },
    "smoke_motion": {
        "label": "Smoke movimiento voz/Nav2",
        "command": ["bash", "scripts/smoke_voice_nav2_motion.sh"],
        "timeout": 240,
    },
    "smoke_hri_action_lifecycle": {
        "label": "Smoke ciclo accion HRI",
        "command": ["bash", "scripts/smoke_hri_action_lifecycle.sh"],
        "timeout": 180,
    },
    "smoke_stress": {
        "label": "Smoke stress voz/Nav2",
        "command": ["bash", "scripts/smoke_voice_nav2_stress.sh"],
        "timeout": 360,
    },
    "validate_offline_release": {
        "label": "Gate HRI offline",
        "command": ["bash", "scripts/validate_hri_offline_release.sh"],
        "timeout": 300,
    },
    "smoke_asr_readiness": {
        "label": "Smoke readiness ASR",
        "command": ["bash", "scripts/smoke_asr_readiness.sh"],
        "timeout": 60,
    },
    "smoke_control_center": {
        "label": "Smoke Centro de Control",
        "command": ["bash", "scripts/smoke_tfg_control_center.sh"],
        "timeout": 420,
    },
    "smoke_control_center_graphical": {
        "label": "Smoke grafico Centro",
        "command": ["bash", "scripts/smoke_tfg_control_center_graphical.sh"],
        "timeout": 600,
    },
    "validate_lab_discovery_release": {
        "label": "Gate lab_discovery completo",
        "command": ["bash", "scripts/validate_lab_discovery_release.sh"],
        "timeout": 1800,
    },
    "benchmark_semantic_interpreter": {
        "label": "Benchmark comprension HRI",
        "command": [
            "bash",
            "scripts/benchmark_semantic_interpreters.sh",
            "--backend",
            "rules",
            "--compact",
        ],
        "timeout": 60,
    },
    "smoke_semantic_gemini_config": {
        "label": "Smoke Gemini semantico",
        "command": ["bash", "scripts/smoke_semantic_gemini_config.sh"],
        "timeout": 60,
    },
    "smoke_semantic_local_model_config": {
        "label": "Smoke modelo local semantico",
        "command": ["bash", "scripts/smoke_semantic_local_model_config.sh"],
        "timeout": 60,
    },
    "smoke_hri_utterance_eval": {
        "label": "Evaluacion frases HRI",
        "command": [
            "bash",
            "-lc",
            "TFG_HRI_UTTERANCE_REPORT="
            "var/control_center/evidence/hri_utterance/latest.json "
            "scripts/smoke_hri_utterance_eval.sh",
        ],
        "timeout": 90,
    },
    "preview_lab_discovery_map": {
        "label": "Preview mapa lab_discovery",
        "command": [
            "bash",
            "scripts/render_lab_discovery_map_preview.sh",
            "--seed",
            "42",
            "--min-objects",
            "8",
            "--max-objects",
            "8",
        ],
        "timeout": 60,
    },
}

OPEN_TOOLS = {
    "voice_gateway": {
        "label": "Abrir panel voz",
        "command": ["xdg-open", "http://127.0.0.1:8000/demo"],
        "requires_display": True,
    },
    "rviz_sim": {
        "label": "Abrir RViz simulacion",
        "command": [
            "bash",
            "-lc",
            "source scripts/source_ros_env.sh && rviz2 -d "
            "config/rviz/voice_nav2_sim_demo.rviz --ros-args -p use_sim_time:=true",
        ],
        "requires_display": True,
    },
    "rviz_sim_software": {
        "label": "Abrir RViz perfil software",
        "command": [
            "bash",
            "-lc",
            "source scripts/source_ros_env.sh && rviz2 -d "
            "config/rviz/voice_nav2_sim_demo_software.rviz --ros-args -p use_sim_time:=true",
        ],
        "requires_display": True,
    },
    "gazebo_client": {
        "label": "Abrir Gazebo client",
        "command": ["gzclient"],
        "requires_display": True,
    },
    "rqt_graph": {
        "label": "Abrir rqt_graph",
        "command": ["bash", "-lc", "source scripts/source_ros_env.sh && rqt_graph"],
        "requires_display": True,
    },
    "rqt_image_view": {
        "label": "Abrir rqt_image_view",
        "command": [
            "bash",
            "-lc",
            "source scripts/source_ros_env.sh && rqt_image_view",
        ],
        "requires_display": True,
    },
    "logs": {
        "label": "Abrir carpeta de logs",
        "command": ["xdg-open", "var/control_center"],
        "requires_display": True,
    },
    "rosbags": {
        "label": "Abrir carpeta de rosbags",
        "command": ["xdg-open", "var/rosbags"],
        "requires_display": True,
    },
}

VISUAL_EVIDENCE_COMMANDS = {
    "gnome-screenshot": lambda output: ["gnome-screenshot", "-f", str(output)],
    "grim": lambda output: ["grim", str(output)],
    "scrot": lambda output: ["scrot", str(output)],
    "import": lambda output: ["import", "-window", "root", str(output)],
}


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


@lru_cache(maxsize=1)
def _go2_command_set_approval_validator() -> Callable[..., dict[str, object]]:
    """Load the shared bridge verifier without making it a runtime dependency."""

    authority_path = (
        Path(__file__).resolve().parents[3]
        / "bridges"
        / "go2_bridge"
        / "go2_bridge"
        / "authority.py"
    )
    module_name = "_tfg_control_center_go2_authority"
    existing = sys.modules.get(module_name)
    if existing is not None:
        return existing.validate_command_set_approval
    spec = importlib.util.spec_from_file_location(module_name, authority_path)
    if spec is None or spec.loader is None:
        raise ImportError("Go2 approval verifier is unavailable")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop(module_name, None)
        raise
    return module.validate_command_set_approval


def find_repo_root(start: Path | None = None) -> Path:
    if os.environ.get("TFG_REPO_ROOT"):
        return Path(os.environ["TFG_REPO_ROOT"]).expanduser().resolve()
    cursor = (start or Path(__file__).resolve()).resolve()
    for candidate in [cursor, *cursor.parents]:
        if (candidate / "scripts").is_dir() and (candidate / "ros2_ws").is_dir():
            return candidate
    raise RuntimeError("No se pudo resolver TFG_REPO_ROOT.")


def command_exists(command: str) -> bool:
    return shutil.which(command) is not None


def pid_is_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def is_transitioning(state: dict[str, Any]) -> bool:
    return str(state.get("operation") or "") in TRANSITION_OPERATIONS


@dataclass
class ControlEvent:
    id: int
    time: str
    level: str
    message: str
    detail: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "time": self.time,
            "level": self.level,
            "message": self.message,
            "detail": self.detail,
        }


class ControlCenterSupervisor:
    """Small host-side supervisor for launching fixed TFG workflows."""

    def __init__(
        self,
        repo_root: Path | None = None,
        runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
        popen_factory: Callable[..., subprocess.Popen[str]] | None = None,
        async_start_jobs: bool = True,
        network_probes_enabled: bool = True,
    ) -> None:
        self.repo_root = (
            repo_root.expanduser().resolve() if repo_root else find_repo_root()
        )
        self.var_dir = self.repo_root / "var" / "control_center"
        self.runs_dir = self.var_dir / "runs"
        self.evidence_dir = self.var_dir / "evidence"
        self.state_file = self.var_dir / "state.json"
        self.config_file = self.var_dir / "runtime_config.json"
        self.lock_file = self.var_dir / "control.lock"
        self.tool_registry_file = self.var_dir / "tool_processes.json"
        self._runner = runner or subprocess.run
        self._popen_factory = popen_factory or subprocess.Popen
        self._async_start_jobs = async_start_jobs
        self._network_probes_enabled = network_probes_enabled
        self._thread_lock = threading.RLock()
        self._events: deque[ControlEvent] = deque(maxlen=300)
        self._event_counter = 0
        self._gateway_health_cache: tuple[float, dict[str, Any]] | None = None
        self._gateway_health_ttl_s = 2.0
        self.var_dir.mkdir(parents=True, exist_ok=True)
        self.runs_dir.mkdir(parents=True, exist_ok=True)
        self.evidence_dir.mkdir(parents=True, exist_ok=True)
        if not self.state_file.exists():
            self._write_state(self._default_state())
        if not self.config_file.exists():
            self._write_runtime_config(self._default_runtime_config())
        self.reconcile_stale_state()
        self.emit(
            "info",
            "Centro de Control inicializado.",
            {"repo_root": str(self.repo_root)},
        )

    def _default_state(self) -> dict[str, Any]:
        return {
            "mode": "IDLE",
            "operation": "idle",
            "status": "ready",
            "run_id": None,
            "scenario": None,
            "backend": None,
            "interface": None,
            "visualizers": False,
            "last_error": None,
            "started_at": None,
            "updated_at": utc_now(),
            "gateway_url": "http://127.0.0.1:8000/demo",
            "launched_profile": "IDLE",
            "real_mode_armed": False,
            "real_mode_configured": False,
            "real_mode_policy": REAL_MODE_POLICIES["HARDWARE_SAFE_LAB"],
        }

    def _default_runtime_config(self) -> dict[str, Any]:
        return {
            "ros_domain_id": "42",
            "rmw_implementation": "rmw_cyclonedds_cpp",
            "ros_localhost_only": "0",
            "target_mode": "SIMULATION",
            "default_scenario": DEFAULT_PRODUCT_SCENARIO,
            "default_backend": "whisper",
            "go2_interface": os.environ.get("TFG_GO2_INTERFACE", "").strip(),
        }

    def _read_runtime_config(self) -> dict[str, Any]:
        try:
            raw = json.loads(self.config_file.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            raw = {}
        prepared_interface = os.environ.get("TFG_GO2_INTERFACE", "").strip()
        stored_interface = str(raw.get("go2_interface", "")).strip()
        if stored_interface == "enp2s0":
            # Remove the historical guessed interface. A prepared host value is
            # explicit; otherwise the operator must select the real device.
            raw["go2_interface"] = prepared_interface
        elif not stored_interface and prepared_interface:
            raw["go2_interface"] = prepared_interface
        config = {
            **self._default_runtime_config(),
            **{k: v for k, v in raw.items() if v is not None},
        }
        return self._validate_runtime_config(config)

    def _write_runtime_config(self, config: dict[str, Any]) -> dict[str, Any]:
        validated = self._validate_runtime_config(config)
        self.var_dir.mkdir(parents=True, exist_ok=True)
        self.config_file.write_text(
            json.dumps(validated, indent=2, sort_keys=True), encoding="utf-8"
        )
        return validated

    def _validate_runtime_config(self, config: dict[str, Any]) -> dict[str, Any]:
        domain = str(config.get("ros_domain_id", "42")).strip()
        if not domain.isdigit() or not 0 <= int(domain) <= 232:
            raise ValueError("ROS_DOMAIN_ID debe ser un entero entre 0 y 232.")
        rmw = str(config.get("rmw_implementation", "rmw_cyclonedds_cpp")).strip()
        if rmw not in RMW_IMPLEMENTATIONS:
            raise ValueError(f"RMW no soportado: {rmw}")
        localhost = str(config.get("ros_localhost_only", "0")).strip()
        if localhost not in ROS_LOCALHOST_VALUES:
            raise ValueError("ROS_LOCALHOST_ONLY debe ser 0, 1 o vacio.")
        target_mode = str(config.get("target_mode", "SIMULATION")).strip()
        if target_mode not in PRODUCT_MODES or target_mode == "IDLE":
            raise ValueError(f"TFG_TARGET_MODE no soportado: {target_mode}")
        scenario = str(config.get("default_scenario", DEFAULT_PRODUCT_SCENARIO)).strip()
        if scenario not in SIMULATION_SCENARIOS:
            raise ValueError(f"Escenario por defecto no soportado: {scenario}")
        backend = str(config.get("default_backend", "whisper")).strip()
        if backend not in VOICE_BACKENDS:
            raise ValueError(f"Backend por defecto no soportado: {backend}")
        interface = str(config.get("go2_interface", "")).strip()
        if interface and (
            any(char.isspace() for char in interface) or "/" in interface
        ):
            raise ValueError("Interfaz Go2 no valida.")
        return {
            "ros_domain_id": domain,
            "rmw_implementation": rmw,
            "ros_localhost_only": localhost,
            "target_mode": target_mode,
            "default_scenario": scenario,
            "default_backend": backend,
            "go2_interface": interface,
        }

    def update_runtime_config(self, updates: dict[str, Any]) -> dict[str, Any]:
        allowed = set(self._default_runtime_config())
        unknown = sorted(set(updates) - allowed)
        if unknown:
            raise ValueError(
                "Claves de configuracion no permitidas: " + ", ".join(unknown)
            )
        current = self._read_runtime_config()
        current.update(updates)
        config = self._write_runtime_config(current)
        self.emit("info", "Configuracion runtime actualizada.", {"config": config})
        return config

    def _runtime_env(self, target_mode: str | None = None) -> dict[str, str]:
        env = os.environ.copy()
        config = self._read_runtime_config()
        env["ROS_DOMAIN_ID"] = config["ros_domain_id"]
        env["TFG_SIM_ROS_DOMAIN_ID"] = config["ros_domain_id"]
        env["RMW_IMPLEMENTATION"] = config["rmw_implementation"]
        if config["ros_localhost_only"]:
            env["ROS_LOCALHOST_ONLY"] = config["ros_localhost_only"]
            env["TFG_SIM_ROS_LOCALHOST_ONLY"] = config["ros_localhost_only"]
        else:
            env.pop("ROS_LOCALHOST_ONLY", None)
            env.pop("TFG_SIM_ROS_LOCALHOST_ONLY", None)
        env["TFG_TARGET_MODE"] = target_mode or config["target_mode"]
        return env

    def _shutdown_env(self) -> dict[str, str]:
        """Keep shutdown routing/runtime variables without forwarding secrets."""

        env = self._runtime_env()
        for key in list(env):
            if SENSITIVE_KEY_RE.search(key) or key.lower() in {
                "http_proxy",
                "https_proxy",
                "all_proxy",
            }:
                env.pop(key, None)
        env["NO_PROXY"] = "127.0.0.1,localhost,::1"
        env["no_proxy"] = env["NO_PROXY"]
        return env

    def emit(
        self, level: str, message: str, detail: dict[str, Any] | None = None
    ) -> ControlEvent:
        with self._thread_lock:
            self._event_counter += 1
            event = ControlEvent(
                id=self._event_counter,
                time=utc_now(),
                level=level,
                message=message,
                detail=detail or {},
            )
            self._events.append(event)
            return event

    def events_after(self, last_id: int) -> list[dict[str, Any]]:
        with self._thread_lock:
            return [event.as_dict() for event in self._events if event.id > last_id]

    def _read_state(self) -> dict[str, Any]:
        try:
            return json.loads(self.state_file.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            return self._default_state()

    def _write_state(self, state: dict[str, Any]) -> None:
        state["updated_at"] = utc_now()
        self.var_dir.mkdir(parents=True, exist_ok=True)
        self.state_file.write_text(
            json.dumps(state, indent=2, sort_keys=True), encoding="utf-8"
        )

    def _set_state(self, **changes: Any) -> dict[str, Any]:
        with self._thread_lock:
            state = self._read_state()
            state.update(changes)
            self._write_state(state)
            return state

    def reconcile_stale_state(self) -> dict[str, Any]:
        state = self._read_state()
        mode = str(state.get("mode") or "IDLE")
        operation = str(state.get("operation") or "idle")
        age_seconds = self._state_age_seconds(state)
        if mode == "IDLE":
            if operation != "idle" or str(state.get("status") or "") != "ready":
                if age_seconds >= 30:
                    stale = self._default_state()
                    stale["last_error"] = (
                        f"Estado IDLE anterior {operation}/{state.get('status')} "
                        "reconciliado: no habia runtime activo."
                    )
                    self._write_state(stale)
                    self.emit(
                        "warn",
                        "Estado IDLE obsoleto limpiado automaticamente.",
                        {"previous_operation": operation},
                    )
                    return stale
            return state
        if age_seconds < 30:
            return state
        snapshot = self.process_snapshot()
        has_alive_pid = any(item.get("alive") for item in snapshot.get("tracked", []))
        has_alive_tool = any(item.get("alive") for item in snapshot.get("tools", []))
        if (
            not has_alive_pid
            and not has_alive_tool
            and not self.gateway_health().get("available")
        ):
            stale = self._default_state()
            stale["last_error"] = (
                f"Estado anterior {mode}/{operation} reconciliado: no habia procesos vivos."
            )
            self._write_state(stale)
            self.emit(
                "warn",
                "Estado activo obsoleto limpiado automaticamente.",
                {"previous_mode": mode},
            )
            return stale
        return state

    def _state_age_seconds(self, state: dict[str, Any]) -> float:
        raw_time = str(state.get("updated_at") or "")
        if not raw_time:
            return 0.0
        try:
            updated = datetime.fromisoformat(raw_time)
        except ValueError:
            return 0.0
        if updated.tzinfo is None:
            updated = updated.replace(tzinfo=timezone.utc)
        return max(
            0.0,
            (
                datetime.now(timezone.utc) - updated.astimezone(timezone.utc)
            ).total_seconds(),
        )

    @contextmanager
    def operation_lock(self) -> Any:
        with self._thread_lock:
            if self.lock_file.exists():
                try:
                    data = json.loads(self.lock_file.read_text(encoding="utf-8"))
                except json.JSONDecodeError:
                    data = {}
                lock_pid = int(data.get("pid") or 0)
                if lock_pid and pid_is_alive(lock_pid) and lock_pid != os.getpid():
                    raise RuntimeError(f"Operacion bloqueada por PID {lock_pid}.")
                self.lock_file.unlink(missing_ok=True)
            self.lock_file.write_text(
                json.dumps({"pid": os.getpid(), "time": utc_now()}, indent=2),
                encoding="utf-8",
            )
            try:
                yield
            finally:
                self.lock_file.unlink(missing_ok=True)

    def build_simulation_command(
        self,
        scenario: str,
        backend: str,
        visualizers: bool,
        rebuild_gateway: bool = False,
    ) -> list[str]:
        if scenario not in SIMULATION_SCENARIOS:
            raise ValueError(f"Escenario no soportado: {scenario}")
        if backend not in VOICE_BACKENDS:
            raise ValueError(f"Backend de voz no soportado: {backend}")
        command = [
            "bash",
            "scripts/run_voice_nav2_demo.sh",
            "--backend",
            backend,
            "--scenario",
            scenario,
            "--no-browser",
            # "Levantar todo" owns the TFG simulation runtime. Stop only
            # containers carrying this repository's Compose project label so a
            # stale gateway cannot block a required image rebuild.
            "--stop-compose-project",
        ]
        if not visualizers:
            command.append("--headless")
        if rebuild_gateway:
            command.append("--rebuild-gateway")
        return command

    def build_real_safe_command(
        self,
        backend: str,
        interface: str,
        visualizers: bool,
        run_preflight: bool = True,
        confirm_readonly: bool = False,
    ) -> list[str]:
        if backend not in VOICE_BACKENDS:
            raise ValueError(f"Backend de voz no soportado: {backend}")
        interface = str(interface).strip()
        if not interface:
            raise ValueError(
                "La interfaz Go2 es obligatoria para iniciar el modo real seguro."
            )
        if any(char.isspace() for char in interface) or "/" in interface:
            raise ValueError("Interfaz Go2 no valida.")
        if not confirm_readonly:
            raise ValueError(
                "Confirma expresamente que este arranque es solo lectura y no autoriza movimiento."
            )
        command = [
            "bash",
            "scripts/run_go2_lab_safe_voice.sh",
            "--backend",
            backend,
            "--interface",
            interface,
            "--confirm-readonly",
            "--no-browser",
        ]
        if not visualizers:
            command.append("--headless")
        if not run_preflight:
            command.append("--no-preflight")
        return command

    def start_simulation(
        self,
        scenario: str = DEFAULT_PRODUCT_SCENARIO,
        backend: str = "whisper",
        visualizers: bool = True,
        rebuild_gateway: bool = False,
        force_stop_existing: bool = True,
    ) -> dict[str, Any]:
        command = self.build_simulation_command(
            scenario, backend, visualizers, rebuild_gateway
        )
        with self.operation_lock():
            self.reconcile_stale_state()
            state = self._read_state()
            if is_transitioning(state):
                raise RuntimeError(
                    "El runtime esta cambiando de estado. Espera a que termine antes de lanzar otra simulacion."
                )
            if state.get("mode") != "IDLE":
                if not force_stop_existing:
                    raise RuntimeError(
                        "Hay un runtime activo. Paralo antes de cambiar de modo."
                    )
                errors = self._teardown_active_runtime(
                    state, "transition_to_simulation"
                )
                if errors:
                    raise RuntimeError(
                        "No se pudo limpiar el runtime anterior: " + "; ".join(errors)
                    )
            run_id = (
                f"sim-{datetime.now().strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
            )
            run_dir = self.runs_dir / run_id
            run_dir.mkdir(parents=True, exist_ok=True)
            self._set_state(
                mode="SIMULATION",
                operation="starting",
                status="starting",
                run_id=run_id,
                scenario=scenario,
                backend=backend,
                interface=None,
                visualizers=visualizers,
                last_error=None,
                started_at=utc_now(),
                launched_profile="SIMULATION",
                real_mode_armed=False,
                real_mode_configured=False,
                real_mode_policy=None,
            )
            self.emit(
                "info",
                "Arranque de simulacion solicitado.",
                {"run_id": run_id, "scenario": scenario},
            )
            self._dispatch_start_job(run_id, run_dir, command, "SIMULATION")
            return self._read_state()

    def start_real_safe(
        self,
        backend: str = "whisper",
        interface: str = "",
        visualizers: bool = True,
        run_preflight: bool = True,
        force_stop_existing: bool = True,
        confirm_readonly: bool = False,
    ) -> dict[str, Any]:
        command = self.build_real_safe_command(
            backend,
            interface,
            visualizers,
            run_preflight,
            confirm_readonly,
        )
        with self.operation_lock():
            self.reconcile_stale_state()
            state = self._read_state()
            if is_transitioning(state):
                raise RuntimeError(
                    "El runtime esta cambiando de estado. Espera a que termine antes de pasar a robot real."
                )
            if state.get("mode") != "IDLE":
                if not force_stop_existing:
                    raise RuntimeError(
                        "Hay un runtime activo. Paralo antes de iniciar robot real."
                    )
                errors = self._teardown_active_runtime(state, "transition_to_go2_safe")
                if errors:
                    raise RuntimeError(
                        "No se pudo limpiar el runtime anterior: " + "; ".join(errors)
                    )
            run_id = f"go2-safe-{datetime.now().strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
            run_dir = self.runs_dir / run_id
            run_dir.mkdir(parents=True, exist_ok=True)
            self._set_state(
                mode="HARDWARE_SAFE_LAB",
                operation="starting",
                status="starting",
                run_id=run_id,
                scenario=None,
                backend=backend,
                interface=interface,
                visualizers=visualizers,
                last_error=None,
                started_at=utc_now(),
                launched_profile="HARDWARE_SAFE_LAB",
                real_mode_armed=False,
                real_mode_configured=True,
                real_mode_policy=REAL_MODE_POLICIES["HARDWARE_SAFE_LAB"],
            )
            self.emit(
                "warn",
                "Modo Go2 seguro solicitado. Movimiento real permanece bloqueado.",
                {"run_id": run_id},
            )
            self._dispatch_start_job(run_id, run_dir, command, "HARDWARE_SAFE_LAB")
            return self._read_state()

    def configure_real_mode(
        self,
        mode: str,
        confirm_physical_presence: bool = False,
        map_validated: bool = False,
        allow_full: bool = False,
    ) -> dict[str, Any]:
        if mode not in REAL_MODE_POLICIES:
            raise ValueError(f"Modo real no soportado: {mode}")
        policy = REAL_MODE_POLICIES[mode]
        with self.operation_lock():
            self.reconcile_stale_state()
            state = self._read_state()
            if is_transitioning(state):
                raise RuntimeError(
                    "No se puede cambiar la fase real mientras el runtime esta arrancando o parando."
                )
            current_mode = str(state.get("mode") or "IDLE")
            if current_mode == "SIMULATION":
                raise RuntimeError(
                    "No se puede armar robot real mientras la simulacion esta activa."
                )
            if not current_mode.startswith("HARDWARE") and current_mode != "IDLE":
                raise RuntimeError(f"Modo actual incompatible: {current_mode}")
            launched_profile = str(state.get("launched_profile") or "IDLE")
            if launched_profile != mode:
                raise RuntimeError(
                    "La seleccion de fase no cambia el proceso activo. "
                    f"El Centro lanzo {launched_profile}; para verificar {mode} debe "
                    "existir un launcher presencial que arranque exactamente ese perfil."
                )
            runtime_contract = self._fetch_gateway_json("/api/runtime-contract")
            runtime_contract_data = runtime_contract.get("data")
            runtime_contract_data = (
                runtime_contract_data if isinstance(runtime_contract_data, dict) else {}
            )
            observed_profile = str(
                runtime_contract_data.get("deployment_profile") or ""
            ).upper()
            observed_target = str(
                runtime_contract_data.get("target_mode") or ""
            ).upper()
            if (
                runtime_contract.get("available") is not True
                or observed_target != "HARDWARE"
                or observed_profile != mode
            ):
                raise RuntimeError(
                    "No se puede verificar la fase: el gateway vivo no declara "
                    f"{mode} (perfil observado: {observed_profile or 'no disponible'})."
                )
            if policy["requires_presence"] and not confirm_physical_presence:
                raise RuntimeError(
                    "Este modo requiere confirmacion presencial tecnica."
                )
            if policy["requires_map"] and not map_validated:
                raise RuntimeError("Este modo requiere mapa real validado.")
            if policy["requires_full_enable"] and not allow_full:
                raise RuntimeError("HARDWARE_FULL_LAB requiere habilitacion explicita.")
            if policy["movement"] != "blocked":
                release_gate = self.hri_offline_release_snapshot()
                if release_gate.get("eligible") is not True:
                    raise RuntimeError(
                        "Movimiento real bloqueado: falta release evidence HRI v2 "
                        "completa, integra y fresca."
                    )
                command_set = self.go2_command_set_snapshot(mode=mode)
                approval = command_set.get("approval")
                if not isinstance(approval, dict) or approval.get("valid") is not True:
                    raise RuntimeError(
                        "Movimiento real bloqueado: falta una aprobacion privada, "
                        "vigente y valida del command-set para esta fase."
                    )
                runtime_action = self.gateway_runtime_action_state()
                if runtime_action.get("available") is not True:
                    raise RuntimeError(
                        "Movimiento real bloqueado: el gateway no expone estado vivo "
                        "de la accion ROS."
                    )
                bridge = self._fetch_gateway_json("/api/runtime/go2-bridge")
                bridge_payload = bridge.get("data")
                bridge_payload = (
                    bridge_payload if isinstance(bridge_payload, dict) else {}
                )
                bridge_state = bridge_payload.get("state")
                bridge_state = bridge_state if isinstance(bridge_state, dict) else {}
                if not (
                    bridge.get("available") is True
                    and bridge_payload.get("available") is True
                    and bridge_payload.get("fresh") is True
                    and bridge_state.get("backend") == "sdk2"
                    and bridge_state.get("armed") is True
                ):
                    raise RuntimeError(
                        "Movimiento real bloqueado: falta un bridge SDK2 armado, "
                        "vivo y fresco."
                    )
                motion_safety = self._fetch_gateway_json("/api/runtime/motion-safety")
                motion_payload = motion_safety.get("data")
                motion_payload = (
                    motion_payload if isinstance(motion_payload, dict) else {}
                )
                live_state = motion_payload.get("state")
                live_state = live_state if isinstance(live_state, dict) else {}
                permission_key = (
                    "navigation_allowed"
                    if policy["movement"] in {"mapped", "full"}
                    else "movement_allowed"
                )
                if not (
                    motion_safety.get("available") is True
                    and motion_payload.get("available") is True
                    and motion_payload.get("fresh") is True
                    and live_state.get("target_mode") == mode
                    and live_state.get(permission_key) is True
                ):
                    reasons = live_state.get(
                        "navigation_blocking_reasons"
                        if permission_key == "navigation_allowed"
                        else "blocking_reasons"
                    )
                    detail = (
                        ", ".join(map(str, reasons or [])) or "sin telemetria valida"
                    )
                    raise RuntimeError(
                        "Movimiento real bloqueado por los gates vivos: " + detail
                    )
            new_state = self._set_state(
                mode=mode,
                operation=(
                    "configured"
                    if current_mode == "IDLE"
                    else state.get("operation", "running")
                ),
                status="ready",
                real_mode_armed=False,
                real_mode_configured=True,
                real_mode_policy=policy,
                last_error=None,
            )
            self.emit(
                "warn" if policy["movement"] != "blocked" else "info",
                f"Perfil real vivo verificado: {policy['label']}.",
                {
                    "mode": mode,
                    "movement": policy["movement"],
                    "launched_profile": launched_profile,
                    "gateway_profile": observed_profile,
                    "configured": True,
                    "armed": False,
                },
            )
            return new_state

    def _dispatch_start_job(
        self, run_id: str, run_dir: Path, command: list[str], mode: str
    ) -> None:
        if not self._async_start_jobs:
            self._run_start_job(run_id, run_dir, command, mode)
            return
        thread = threading.Thread(
            target=self._run_start_job,
            args=(run_id, run_dir, command, mode),
            daemon=True,
        )
        thread.start()

    def _emit_startup_milestones(
        self,
        run_id: str,
        log_file: Path,
        emitted: set[str],
        read_offset: int,
    ) -> int:
        try:
            with log_file.open("r", encoding="utf-8", errors="replace") as handle:
                handle.seek(read_offset)
                chunk = handle.read()
                new_offset = handle.tell()
        except OSError:
            return read_offset
        if not chunk:
            return read_offset
        for key, marker, level, message in STARTUP_LOG_MILESTONES:
            if key in emitted or marker not in chunk:
                continue
            emitted.add(key)
            self.emit(level, message, {"run_id": run_id, "marker": key})
        return new_offset

    def _wait_start_process_with_milestones(
        self, run_id: str, log_file: Path, proc: subprocess.Popen[str]
    ) -> int:
        poll = getattr(proc, "poll", None)
        if not callable(poll):
            return int(proc.wait())
        emitted: set[str] = set()
        read_offset = 0
        while True:
            return_code = poll()
            read_offset = self._emit_startup_milestones(
                run_id, log_file, emitted, read_offset
            )
            if return_code is not None:
                return int(return_code)
            time.sleep(1.0)

    def _run_start_job(
        self, run_id: str, run_dir: Path, command: list[str], mode: str
    ) -> None:
        log_file = run_dir / "start.log"
        wrapper_pid_file = run_dir / "wrapper_pid.txt"
        self.emit(
            "info", "Ejecutando arranque.", {"run_id": run_id, "command": command}
        )
        return_code = 1
        launch_error: str | None = None
        try:
            with log_file.open("w", encoding="utf-8") as handle:
                with self._thread_lock:
                    current = self._read_state()
                    if (
                        current.get("run_id") != run_id
                        or current.get("operation") != "starting"
                    ):
                        self.emit(
                            "warn",
                            "Arranque cancelado antes de crear su proceso wrapper.",
                            {"run_id": run_id},
                        )
                        return
                    proc = self._popen_factory(
                        command,
                        cwd=self.repo_root,
                        env=self._runtime_env(mode),
                        stdout=handle,
                        stderr=subprocess.STDOUT,
                        text=True,
                        start_new_session=True,
                    )
                    wrapper_pid_file.write_text(str(proc.pid), encoding="utf-8")
                return_code = self._wait_start_process_with_milestones(
                    run_id, log_file, proc
                )
        except Exception as exc:
            launch_error = f"No se pudo ejecutar el arranque: {exc}"
        finally:
            wrapper_pid_file.unlink(missing_ok=True)

        with self.operation_lock():
            current = self._read_state()
            if (
                current.get("run_id") != run_id
                or current.get("operation") != "starting"
            ):
                self.emit(
                    "warn",
                    "Resultado de arranque descartado porque el runtime cambio o fue cancelado.",
                    {"run_id": run_id, "return_code": return_code},
                )
                return
            if return_code == 0 and launch_error is None:
                self._set_state(operation="running", status="ready", last_error=None)
                self.emit(
                    "pass",
                    "Runtime listo.",
                    {"run_id": run_id, "mode": mode, "log": str(log_file)},
                )
                return
            error = launch_error or start_failure_detail(log_file, return_code)
            self._set_state(operation="error", status="error", last_error=error)
            self.emit(
                "error",
                f"El arranque fallo. {error}",
                {
                    "run_id": run_id,
                    "return_code": return_code,
                    "error": error,
                    "log": str(log_file),
                },
            )

    def _terminate_start_wrapper(self, state: dict[str, Any], reason: str) -> list[str]:
        if state.get("operation") != "starting":
            return []
        run_id = str(state.get("run_id") or "")
        if not re.fullmatch(r"[A-Za-z0-9._-]+", run_id):
            return ["wrapper de arranque sin run_id valido"]
        pid_file = self.runs_dir / run_id / "wrapper_pid.txt"
        try:
            pid = int(pid_file.read_text(encoding="utf-8").strip())
        except FileNotFoundError:
            return []
        except (OSError, ValueError):
            return [f"wrapper PID no legible: {pid_file}"]
        if pid <= 1 or pid == os.getpid():
            return [f"wrapper PID inseguro: {pid}"]
        try:
            os.killpg(pid, signal.SIGTERM)
        except ProcessLookupError:
            pid_file.unlink(missing_ok=True)
            return []
        except OSError as exc:
            return [f"no se pudo terminar wrapper PID {pid}: {exc}"]

        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and pid_is_alive(pid):
            time.sleep(0.05)
        if pid_is_alive(pid):
            try:
                os.killpg(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            except OSError as exc:
                return [f"no se pudo forzar wrapper PID {pid}: {exc}"]
        if pid_is_alive(pid):
            return [f"wrapper PID {pid} sigue vivo tras cancelar"]
        pid_file.unlink(missing_ok=True)
        self.emit(
            "pass",
            "Wrapper de arranque cancelado antes del teardown.",
            {"run_id": run_id, "pid": pid, "reason": reason},
        )
        return []

    def stop_runtime(self) -> dict[str, Any]:
        with self.operation_lock():
            state = self._read_state()
            mode = state.get("mode")
            self._set_state(operation="stopping", status="stopping")
            self.emit("warn", "Parando runtime activo.", {"mode": mode})
            errors = self._teardown_active_runtime(state, "manual_stop")
            tools_result = self.close_tools()
            errors.extend(
                str(item.get("error") or f"PID {item.get('pid')} sigue vivo")
                for item in tools_result.get("failed", [])
            )
            if errors:
                state = self._set_state(
                    operation="error", status="error", last_error="; ".join(errors)
                )
            else:
                state = self._default_state()
                self._write_state(state)
                self.emit("pass", "Runtime parado y estado limpiado.")
            return state

    def emergency_stop(self) -> dict[str, Any]:
        self.emit("error", "PARADA EXTREMA solicitada desde Centro de Control.")
        previous_state = self._read_state()
        mode = str(previous_state.get("mode") or "IDLE")
        gateway_stop: dict[str, Any] | None = None
        physical_stop_confirmed = False
        ros_stop_requested = False
        physical_errors: list[str] = []
        if mode.startswith("HARDWARE"):
            gateway_stop = self._post_gateway_emergency_stop()
            stop_data = (
                gateway_stop.get("data") if isinstance(gateway_stop, dict) else {}
            )
            stop_data = stop_data if isinstance(stop_data, dict) else {}
            stop_status = stop_data.get("emergency_stop")
            stop_status = stop_status if isinstance(stop_status, dict) else {}
            bridge_command_id = str(stop_status.get("bridge_command_id") or "")
            correlated_command = bool(
                re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", bridge_command_id)
            )
            ros_stop_requested = bool(
                stop_status.get("sdk_stop_dispatched") is True
                and stop_status.get("sdk_stop_state") == "priority_stop_dispatched"
                and correlated_command
            )
            if not ros_stop_requested:
                if gateway_stop.get("available"):
                    physical_errors.append(
                        "El bridge SDK2 no confirmo priority_stop_dispatched para "
                        "un command_id correlacionado; usa la parada fisica."
                    )
                else:
                    physical_errors.append(
                        "La parada ROS del gateway no pudo confirmarse: "
                        + str(gateway_stop.get("error") or "error desconocido")
                    )

        teardown_state = previous_state
        if mode == "IDLE":
            # State can be stale after a crashed launcher. Both stop scripts are
            # ownership-checked and must still sweep residual local runtime.
            teardown_state = {**previous_state, "mode": "UNKNOWN"}
        local_errors = self._teardown_active_runtime(
            teardown_state,
            "emergency_stop",
            preserve_errors=True,
            sanitized_environment=True,
        )
        tools_result = self.close_tools()
        local_errors.extend(
            str(item.get("error") or f"PID {item.get('pid')} sigue vivo")
            for item in tools_result.get("failed", [])
        )
        local_shutdown_completed = not local_errors
        errors = [*physical_errors, *local_errors]
        state = self._set_state(
            mode=mode,
            operation="emergency_stop",
            status="blocked",
            last_error="; ".join(errors) if errors else None,
        )
        if errors:
            self.emit(
                "warn",
                "Parada extrema parcial.",
                {
                    "errors": errors,
                    "local_shutdown_completed": local_shutdown_completed,
                    "ros_stop_requested": ros_stop_requested,
                },
            )
        return {
            "state": state,
            "errors": errors,
            "gateway_stop": gateway_stop,
            "physical_stop_confirmed": physical_stop_confirmed,
            "ros_stop_requested": ros_stop_requested,
            "local_shutdown_completed": local_shutdown_completed,
            "local_shutdown_errors": local_errors,
            "stop_path": (
                "gateway_ros_emergency"
                if mode.startswith("HARDWARE")
                else (
                    "simulation_emergency_script"
                    if mode == "SIMULATION"
                    else "local_shutdown_only"
                )
            ),
        }

    def open_tool(self, tool_id: str) -> dict[str, Any]:
        if tool_id not in OPEN_TOOLS:
            raise ValueError(f"Herramienta no permitida: {tool_id}")
        state = self._read_state()
        if is_transitioning(state):
            raise RuntimeError(
                "Espera a que el runtime termine de arrancar o parar antes de abrir herramientas."
            )
        tool = OPEN_TOOLS[tool_id]
        if tool.get("requires_display") and not self.display_status()["available"]:
            raise RuntimeError(
                "No hay sesion grafica local disponible para abrir ventanas nativas."
            )
        run_id = f"tool-{tool_id}-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
        run_dir = self.runs_dir / run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        log_file = run_dir / "tool.log"
        with log_file.open("w", encoding="utf-8") as handle:
            proc = self._popen_factory(
                tool["command"],
                cwd=self.repo_root,
                stdout=handle,
                stderr=subprocess.STDOUT,
                text=True,
                start_new_session=True,
            )
        self._register_tool_process(tool_id, int(proc.pid), run_id, log_file)
        self.emit(
            "info",
            f"Herramienta abierta: {tool['label']}",
            {"pid": proc.pid, "tool": tool_id},
        )
        return {"tool": tool_id, "pid": proc.pid, "log": str(log_file)}

    def _read_tool_registry(self) -> list[dict[str, Any]]:
        try:
            payload = json.loads(self.tool_registry_file.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            return []
        if not isinstance(payload, list):
            return []
        return [entry for entry in payload if isinstance(entry, dict)]

    def _write_tool_registry(self, entries: list[dict[str, Any]]) -> None:
        self.tool_registry_file.write_text(
            json.dumps(entries, indent=2, sort_keys=True), encoding="utf-8"
        )

    def _register_tool_process(
        self, tool_id: str, pid: int, run_id: str, log_file: Path
    ) -> None:
        with self._thread_lock:
            entries = self._read_tool_registry()
            entries.append(
                {
                    "tool": tool_id,
                    "pid": pid,
                    "run_id": run_id,
                    "log": str(log_file),
                    "started_at": utc_now(),
                }
            )
            self._write_tool_registry(entries[-100:])

    def close_tools(self, tool_id: str | None = None) -> dict[str, Any]:
        closed: list[dict[str, Any]] = []
        failed: list[dict[str, Any]] = []
        remaining: list[dict[str, Any]] = []
        with self._thread_lock:
            for entry in self._read_tool_registry():
                entry_tool = str(entry.get("tool") or "")
                pid = int(entry.get("pid") or 0)
                should_close = tool_id is None or entry_tool == tool_id
                if should_close:
                    if pid_is_alive(pid):
                        termination = self._terminate_process_group(pid)
                        result = {"tool": entry_tool, "pid": pid, **termination}
                        if termination["terminated"]:
                            closed.append(result)
                        else:
                            failed.append(result)
                            retained = dict(entry)
                            retained["termination_error"] = termination.get("error")
                            remaining.append(retained)
                    else:
                        closed.append(
                            {"tool": entry_tool, "pid": pid, "already_dead": True}
                        )
                elif pid_is_alive(pid):
                    remaining.append(entry)
            self._write_tool_registry(remaining)
        if closed:
            self.emit("warn", "Herramientas nativas cerradas.", {"closed": closed})
        if failed:
            self.emit(
                "error",
                "Hay herramientas que siguen vivas tras intentar cerrarlas.",
                {"failed": failed},
            )
        return {"closed": closed, "failed": failed, "remaining": remaining}

    def start_rosbag(
        self, preset: str = "simulation_core", label: str = "control-center"
    ) -> dict[str, Any]:
        if preset not in ROSBAG_PRESETS:
            raise ValueError(f"Preset rosbag no permitido: {preset}")
        if is_transitioning(self._read_state()):
            raise RuntimeError(
                "No se inicia rosbag mientras el runtime esta arrancando o parando."
            )
        safe_label = self._sanitize_label(label or "control-center")
        if not safe_label:
            safe_label = "control-center"
        active = [
            entry
            for entry in self._read_tool_registry()
            if entry.get("tool") == "rosbag2_record"
            and pid_is_alive(int(entry.get("pid") or 0))
        ]
        if active:
            raise RuntimeError("Ya hay una grabacion rosbag activa desde el Centro.")
        command = ["bash", "scripts/rosbag_record.sh", "--label", safe_label]
        if preset == "all":
            command.append("--all")
        else:
            command.extend(ROSBAG_PRESETS[preset])
        run_id = f"rosbag-{preset}-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
        run_dir = self.runs_dir / run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        log_file = run_dir / "rosbag.log"
        with log_file.open("w", encoding="utf-8") as handle:
            proc = self._popen_factory(
                command,
                cwd=self.repo_root,
                env=self._runtime_env(),
                stdout=handle,
                stderr=subprocess.STDOUT,
                text=True,
                start_new_session=True,
            )
        self._register_tool_process("rosbag2_record", int(proc.pid), run_id, log_file)
        self.emit(
            "info",
            "Grabacion rosbag iniciada.",
            {"preset": preset, "pid": proc.pid, "label": safe_label},
        )
        return {
            "preset": preset,
            "pid": proc.pid,
            "label": safe_label,
            "log": str(log_file),
        }

    def stop_rosbag(self) -> dict[str, Any]:
        result = self.close_tools("rosbag2_record")
        self.emit("warn", "Solicitud de parada rosbag procesada.", result)
        return result

    def _sanitize_label(self, value: str) -> str:
        return "".join(
            char if char.isalnum() or char in "_.-" else "-" for char in value.strip()
        )[:80]

    def _terminate_process_group(self, pid: int) -> dict[str, Any]:
        if pid <= 1 or pid == os.getpid():
            return {
                "terminated": False,
                "error": f"PID inseguro para terminar: {pid}",
            }
        if not pid_is_alive(pid):
            return {"terminated": True, "already_dead": True}

        def send(sig: signal.Signals) -> str | None:
            try:
                os.killpg(pid, sig)
                return "process_group"
            except ProcessLookupError:
                return "already_dead"
            except (AttributeError, OSError):
                try:
                    os.kill(pid, sig)
                    return "process"
                except ProcessLookupError:
                    return "already_dead"
                except OSError:
                    return None

        target = send(signal.SIGTERM)
        if target is None:
            return {
                "terminated": False,
                "error": f"No se pudo enviar SIGTERM al PID {pid}",
            }
        deadline = time.monotonic() + PROCESS_TERM_TIMEOUT_S
        while pid_is_alive(pid) and time.monotonic() < deadline:
            time.sleep(0.05)
        if not pid_is_alive(pid):
            return {"terminated": True, "signal": "SIGTERM", "target": target}

        target = send(signal.SIGKILL)
        if target is None:
            return {
                "terminated": False,
                "escalated": True,
                "error": f"No se pudo enviar SIGKILL al PID {pid}",
            }
        deadline = time.monotonic() + PROCESS_KILL_TIMEOUT_S
        while pid_is_alive(pid) and time.monotonic() < deadline:
            time.sleep(0.05)
        if pid_is_alive(pid):
            return {
                "terminated": False,
                "escalated": True,
                "error": f"PID {pid} sigue vivo tras SIGTERM y SIGKILL",
            }
        return {
            "terminated": True,
            "signal": "SIGKILL",
            "target": target,
            "escalated": True,
        }

    def run_test(self, test_id: str) -> dict[str, Any]:
        if test_id not in TECHNICAL_TESTS:
            raise ValueError(f"Test no permitido: {test_id}")
        test = TECHNICAL_TESTS[test_id]
        run_id = f"test-{test_id}-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
        run_dir = self.runs_dir / run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        self.emit("info", f"Test tecnico iniciado: {test['label']}", {"run_id": run_id})
        log_file = run_dir / "test.log"
        started = time.monotonic()
        with log_file.open("w", encoding="utf-8") as handle:
            try:
                result = self._runner(
                    test["command"],
                    cwd=self.repo_root,
                    env=self._runtime_env(),
                    stdout=handle,
                    stderr=subprocess.STDOUT,
                    text=True,
                    timeout=int(test["timeout"]),
                    check=False,
                )
                return_code = result.returncode
                status = "PASS" if return_code == 0 else "FAIL"
            except subprocess.TimeoutExpired:
                return_code = 124
                status = "TIMEOUT"
                handle.write(f"\n[TIMEOUT] Superado timeout de {test['timeout']}s\n")
        duration_s = round(time.monotonic() - started, 2)
        payload = {
            "run_id": run_id,
            "test": test_id,
            "label": test["label"],
            "status": status,
            "return_code": return_code,
            "duration_s": duration_s,
            "log": str(log_file),
        }
        artifacts = self._collect_test_artifacts(test_id, log_file)
        if artifacts:
            payload["artifacts"] = artifacts
        self.emit(
            "pass" if status == "PASS" else "warn",
            f"Test tecnico terminado: {status}",
            payload,
        )
        return payload

    def resolve_evidence_file(self, requested_path: str) -> Path:
        raw = requested_path.strip()
        if not raw:
            raise ValueError("Ruta de evidencia vacia.")
        candidate = Path(raw)
        if not candidate.is_absolute():
            candidate = self.repo_root / candidate
        resolved = candidate.resolve(strict=False)
        evidence_root = self.evidence_dir.resolve(strict=False)
        try:
            resolved.relative_to(evidence_root)
        except ValueError as exc:
            raise ValueError("Ruta de evidencia no permitida.") from exc
        if not resolved.is_file():
            raise FileNotFoundError(str(resolved))
        return resolved

    def _collect_test_artifacts(self, test_id: str, log_file: Path) -> dict[str, Any]:
        if test_id == "smoke_hri_utterance_eval":
            return self._collect_hri_utterance_eval_artifact(log_file)
        if test_id == "go2_static_readiness":
            return self._collect_go2_static_readiness_artifact(log_file)
        if test_id == "validate_lab_discovery_release":
            return self._collect_lab_discovery_release_artifact(log_file)
        if test_id != "preview_lab_discovery_map":
            return {}
        try:
            lines = log_file.read_text(encoding="utf-8").splitlines()
        except OSError:
            return {}

        allowed_root = (self.evidence_dir / "lab_discovery_map").resolve(strict=False)
        files: dict[str, dict[str, str]] = {}
        markers = {
            "[PASS] Preview lab_discovery:": ("map_preview_svg", "image/svg+xml"),
            "[INFO] Summary:": ("map_preview_json", "application/json"),
        }
        for line in lines:
            for marker, (key, media_type) in markers.items():
                if not line.startswith(marker):
                    continue
                raw_path = line.split(":", 1)[1].strip()
                candidate = Path(raw_path)
                if not candidate.is_absolute():
                    candidate = self.repo_root / candidate
                resolved = candidate.resolve(strict=False)
                try:
                    resolved.relative_to(allowed_root)
                except ValueError:
                    continue
                if not resolved.is_file():
                    continue
                try:
                    relative_path = str(resolved.relative_to(self.repo_root))
                except ValueError:
                    relative_path = str(resolved)
                files[key] = {
                    "path": str(resolved),
                    "relative_path": relative_path,
                    "media_type": media_type,
                }
        if not files:
            return {}
        directories = sorted(
            {str(Path(item["path"]).parent) for item in files.values()}
        )
        return {
            "kind": "lab_discovery_map_preview",
            "files": files,
            "directories": directories,
        }

    def _collect_lab_discovery_release_artifact(self, log_file: Path) -> dict[str, Any]:
        try:
            lines = log_file.read_text(encoding="utf-8").splitlines()
        except OSError:
            return {}

        allowed_root = (self.evidence_dir / "lab_discovery_release").resolve(
            strict=False
        )
        markers = {
            "[INFO] Smoke log:": ("smoke_log", "text/plain"),
            "[INFO] Summary JSON:": ("summary_json", "application/json"),
            "[INFO] Summary Markdown:": ("summary_markdown", "text/markdown"),
            "[INFO] Gate JSON:": ("gate_json", "application/json"),
        }
        files: dict[str, dict[str, str]] = {}
        for line in lines:
            for marker, (key, media_type) in markers.items():
                if not line.startswith(marker):
                    continue
                candidate = Path(line.split(":", 1)[1].strip())
                if not candidate.is_absolute():
                    candidate = self.repo_root / candidate
                resolved = candidate.resolve(strict=False)
                try:
                    resolved.relative_to(allowed_root)
                except ValueError:
                    continue
                if not resolved.is_file():
                    continue
                files[key] = {
                    "path": str(resolved),
                    "relative_path": str(resolved.relative_to(self.repo_root)),
                    "media_type": media_type,
                }
        if "gate_json" not in files:
            return {}
        try:
            gate = json.loads(
                Path(files["gate_json"]["path"]).read_text(encoding="utf-8")
            )
        except (OSError, json.JSONDecodeError):
            return {}
        if gate.get("schema") != "tfg.lab-discovery-release.v1":
            return {}
        return {
            "kind": "lab_discovery_release",
            "status": gate.get("status"),
            "files": files,
            "directories": sorted(
                {str(Path(item["path"]).parent) for item in files.values()}
            ),
        }

    def _collect_go2_static_readiness_artifact(self, log_file: Path) -> dict[str, Any]:
        try:
            lines = log_file.read_text(encoding="utf-8").splitlines()
        except OSError:
            return {}

        raw_dirs: list[str] = []
        for line in lines:
            stripped = line.strip()
            if stripped.startswith("logs="):
                raw_dirs.append(stripped.split("=", 1)[1].strip())
            elif stripped.startswith("Logs:"):
                raw_dirs.append(stripped.split(":", 1)[1].strip())

        allowed_root = (self.repo_root / "var" / "go2_lab_safe").resolve(strict=False)
        for raw_dir in reversed(raw_dirs):
            candidate = Path(raw_dir)
            if not candidate.is_absolute():
                candidate = self.repo_root / candidate
            resolved = candidate.resolve(strict=False)
            try:
                resolved.relative_to(allowed_root)
            except ValueError:
                continue
            if not resolved.is_dir() or not resolved.name.startswith(
                "static_readiness_"
            ):
                continue
            summary_file = resolved / "summary.txt"
            if not summary_file.is_file():
                continue
            try:
                summary_lines = summary_file.read_text(encoding="utf-8").splitlines()
            except OSError:
                continue
            summary: dict[str, Any] = {}
            for item in summary_lines:
                if "=" not in item:
                    continue
                key, value = item.split("=", 1)
                key = key.strip()
                value = value.strip()
                if key in {"pass", "warn", "fail"} and value.isdigit():
                    summary[key] = int(value)
                else:
                    summary[key] = value

            files: dict[str, dict[str, str]] = {}
            for key, filename, media_type in (
                ("summary_txt", "summary.txt", "text/plain"),
                ("env_txt", "env.txt", "text/plain"),
                (
                    "blocked_motion_policy_txt",
                    "blocked_motion_policy.txt",
                    "text/plain",
                ),
                ("webrtc_catalog_json", "webrtc_catalog.json", "application/json"),
            ):
                path = resolved / filename
                if not path.is_file():
                    continue
                try:
                    relative_path = str(path.relative_to(self.repo_root))
                except ValueError:
                    relative_path = str(path)
                files[key] = {
                    "path": str(path),
                    "relative_path": relative_path,
                    "media_type": media_type,
                }

            return {
                "kind": "go2_static_readiness",
                "summary": summary,
                "files": files,
                "directories": [str(resolved)],
            }
        return {}

    def _collect_hri_utterance_eval_artifact(self, log_file: Path) -> dict[str, Any]:
        try:
            lines = log_file.read_text(encoding="utf-8").splitlines()
        except OSError:
            return {}

        allowed_root = (self.evidence_dir / "hri_utterance").resolve(strict=False)
        for line in lines:
            if not line.startswith("[INFO] Report:"):
                continue
            raw_path = line.split(":", 1)[1].strip()
            candidate = Path(raw_path)
            if not candidate.is_absolute():
                candidate = self.repo_root / candidate
            resolved = candidate.resolve(strict=False)
            try:
                resolved.relative_to(allowed_root)
            except ValueError:
                continue
            if not resolved.is_file():
                continue
            try:
                report = json.loads(resolved.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                report = {}
            try:
                relative_path = str(resolved.relative_to(self.repo_root))
            except ValueError:
                relative_path = str(resolved)
            return {
                "kind": "hri_utterance_eval",
                "files": {
                    "report_json": {
                        "path": str(resolved),
                        "relative_path": relative_path,
                        "media_type": "application/json",
                    }
                },
                "summary": {
                    key: report.get(key)
                    for key in (
                        "corpus_version",
                        "total_scenarios",
                        "total_turns",
                        "passed_scenarios",
                        "failed_scenarios",
                        "pass_rate",
                        "expectation_summary",
                    )
                    if key in report
                },
            }
        return {}

    def export_evidence(
        self, tests: list[str] | None = None, include_diagnostics: bool = True
    ) -> dict[str, Any]:
        timestamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        target_dir = self.evidence_dir / timestamp
        target_dir.mkdir(parents=True, exist_ok=True)
        state = self._read_state()
        test_results = []
        for test_id in tests or []:
            if test_id not in TECHNICAL_TESTS:
                self.emit(
                    "warn",
                    "Test de evidencia ignorado por no estar permitido.",
                    {"test": test_id},
                )
                continue
            test_results.append(self.run_test(test_id))
        if include_diagnostics:
            (target_dir / "diagnostics.json").write_text(
                json.dumps(
                    sanitize_evidence_value(self.diagnostics_snapshot()),
                    indent=2,
                    sort_keys=True,
                ),
                encoding="utf-8",
            )
            (target_dir / "contracts.json").write_text(
                json.dumps(
                    sanitize_evidence_value(self.contract_snapshot()),
                    indent=2,
                    sort_keys=True,
                ),
                encoding="utf-8",
            )
        sanitized_state = sanitize_evidence_value(state)
        (target_dir / "control_state.json").write_text(
            json.dumps(sanitized_state, indent=2), encoding="utf-8"
        )
        readiness_gates = {
            "schema": "tfg.control_center.readiness_gates.v1",
            "generated_at": utc_now(),
            "release_gate": self.hri_offline_release_snapshot(),
            "go2_readiness": self.go2_static_readiness_snapshot(),
            "policy": {
                "cloud_required": False,
                "real_motion_requires_explicit_confirmation": True,
                "go2_warn_with_zero_failures_is_reviewable": True,
            },
        }
        (target_dir / "readiness_gates.json").write_text(
            json.dumps(sanitize_evidence_value(readiness_gates), indent=2),
            encoding="utf-8",
        )
        (target_dir / "selected_tests.json").write_text(
            json.dumps(sanitize_evidence_value(test_results), indent=2),
            encoding="utf-8",
        )
        (target_dir / "events.json").write_text(
            json.dumps(
                sanitize_evidence_value([event.as_dict() for event in self._events]),
                indent=2,
            ),
            encoding="utf-8",
        )
        visual_evidence = self._capture_visual_evidence(target_dir)
        summary = [
            "# Evidencia Centro de Control TFG",
            "",
            f"- Fecha UTC: {utc_now()}",
            f"- Modo: {state.get('mode')}",
            f"- Estado: {state.get('status')}",
            f"- Run ID: {state.get('run_id')}",
            f"- Gateway voz: {state.get('gateway_url')}",
            f"- Tests seleccionados: {len(test_results)}",
            f"- Contratos HRI: {'incluidos' if include_diagnostics else 'omitidos'}",
            f"- Evidencia visual: {visual_evidence.get('status')}",
            "",
            "Archivos clave:",
            "",
            "- `control_state.json`: modo, escenario, gateway y runtime.",
            "- `readiness_gates.json`: gate offline HRI y readiness Go2 estatico.",
            "- `events.json`: eventos recientes del supervisor.",
            "- `selected_tests.json`: smokes/doctors ejecutados desde el paquete.",
            "- `visual_capture.json`: snapshot de UI y resultado de captura grafica.",
            "- `screenshots/`: capturas PNG si la sesion grafica permite captura.",
            "",
            "La evidencia de ventanas nativas se obtiene por logs, rosbag y "
            "capturas locales; GNOME/Wayland puede bloquear capturas por SSH.",
        ]
        (target_dir / "SUMMARY.md").write_text(
            "\n".join(summary) + "\n", encoding="utf-8"
        )
        for source in [
            self.repo_root / "var" / "voice_nav2_demo" / "latest",
            self.repo_root / "var" / "go2_lab_safe" / "latest_path.txt",
        ]:
            self._copy_evidence_pointer(source, target_dir)
        zip_path = target_dir.with_suffix(".zip")
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
            for file_path in target_dir.rglob("*"):
                if file_path.is_file():
                    bundle.write(file_path, file_path.relative_to(target_dir))
        self.emit("pass", "Paquete de evidencia generado.", {"zip": str(zip_path)})
        return {
            "directory": str(target_dir),
            "zip": str(zip_path),
            "visual_evidence": {
                "status": visual_evidence.get("status"),
                "screenshots": visual_evidence.get("screenshots", []),
            },
        }

    def _capture_visual_evidence(self, target_dir: Path) -> dict[str, Any]:
        screenshots_dir = target_dir / "screenshots"
        screenshots_dir.mkdir(parents=True, exist_ok=True)
        static_dir = Path(__file__).resolve().parent / "static"
        ui_static_dir = target_dir / "ui_static"
        copied_static: list[str] = []
        if static_dir.is_dir():
            ui_static_dir.mkdir(parents=True, exist_ok=True)
            for name in ("control.html", "control.css", "control.js", "favicon.svg"):
                source = static_dir / name
                if source.is_file():
                    shutil.copy2(source, ui_static_dir / name)
                    copied_static.append(name)

        snapshot = {
            "time": utc_now(),
            "control_url": "http://127.0.0.1:8010/control",
            "display": self.display_status(),
            "state": self.state(),
            "static_files": copied_static,
            "screenshots": [],
            "attempts": [],
            "status": "static_snapshot_only",
        }

        display_available = bool(
            os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
        )
        if not display_available:
            snapshot["status"] = "no_graphical_session"
            (target_dir / "visual_capture.json").write_text(
                json.dumps(snapshot, indent=2, sort_keys=True),
                encoding="utf-8",
            )
            return snapshot

        for tool, builder in VISUAL_EVIDENCE_COMMANDS.items():
            if not command_exists(tool):
                snapshot["attempts"].append(
                    {"tool": tool, "available": False, "status": "missing"}
                )
                continue
            output = screenshots_dir / f"desktop-{tool}.png"
            command = builder(output)
            attempt: dict[str, Any] = {
                "tool": tool,
                "available": True,
                "command": command,
                "output": str(output),
            }
            try:
                result = self._runner(
                    command,
                    cwd=self.repo_root,
                    env=self._runtime_env(),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    timeout=8,
                    check=False,
                )
                attempt["return_code"] = result.returncode
                attempt["stdout"] = (result.stdout or "")[-2000:]
            except subprocess.TimeoutExpired:
                attempt["return_code"] = 124
                attempt["stdout"] = "TIMEOUT 8s"
            except OSError as exc:
                attempt["return_code"] = None
                attempt["stdout"] = str(exc)

            if (
                output.exists()
                and output.stat().st_size > 0
                and attempt.get("return_code") == 0
            ):
                attempt["status"] = "captured"
                snapshot["screenshots"].append(str(output))
                snapshot["status"] = "captured"
                snapshot["attempts"].append(attempt)
                break
            attempt["status"] = "failed"
            snapshot["attempts"].append(attempt)

        (target_dir / "visual_capture.json").write_text(
            json.dumps(snapshot, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        return snapshot

    def _capture_command(self, command: list[str], timeout: int = 4) -> dict[str, Any]:
        if command and not command_exists(command[0]):
            return {
                "available": False,
                "command": command,
                "return_code": None,
                "output": "",
            }
        try:
            result = self._runner(
                command,
                cwd=self.repo_root,
                env=self._runtime_env(),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                timeout=timeout,
                check=False,
            )
            return {
                "available": True,
                "command": command,
                "return_code": result.returncode,
                "output": (result.stdout or "")[-6000:],
            }
        except subprocess.TimeoutExpired:
            return {
                "available": True,
                "command": command,
                "return_code": 124,
                "output": f"TIMEOUT {timeout}s",
            }

    def diagnostics_snapshot(self) -> dict[str, Any]:
        env_keys = [
            "ROS_DOMAIN_ID",
            "RMW_IMPLEMENTATION",
            "ROS_LOCALHOST_ONLY",
            "CYCLONEDDS_URI",
            "TFG_TARGET_MODE",
            "DISPLAY",
            "WAYLAND_DISPLAY",
        ]
        return {
            "time": utc_now(),
            "state": self._read_state(),
            "runtime_config": self._read_runtime_config(),
            "environment": {key: os.environ.get(key) for key in env_keys},
            "git": {
                "status": self._capture_command(
                    ["git", "status", "--short", "--branch"], timeout=3
                ),
                "head": self._capture_command(
                    ["git", "log", "-1", "--oneline"], timeout=3
                ),
            },
            "docker": {
                "version": self._capture_command(["docker", "--version"], timeout=3),
                "ps": self._capture_command(
                    ["docker", "ps", "--format", "{{.Names}}\t{{.Status}}\t{{.Ports}}"],
                    timeout=5,
                ),
            },
            "ros": {
                "topics": self._capture_command(
                    [
                        "bash",
                        "-lc",
                        "source scripts/source_ros_env.sh && timeout 4 ros2 topic list",
                    ],
                    timeout=6,
                ),
                "nodes": self._capture_command(
                    [
                        "bash",
                        "-lc",
                        "source scripts/source_ros_env.sh && timeout 4 ros2 node list",
                    ],
                    timeout=6,
                ),
                "daemon": self._capture_command(
                    [
                        "bash",
                        "-lc",
                        "source scripts/source_ros_env.sh && timeout 4 ros2 daemon status",
                    ],
                    timeout=6,
                ),
            },
        }

    def _fetch_gateway_json(self, path: str, timeout: float = 1.0) -> dict[str, Any]:
        if path not in GATEWAY_READ_ENDPOINTS:
            raise ValueError(f"Endpoint gateway no permitido: {path}")
        url = f"http://127.0.0.1:8000{path}"
        if not self._network_probes_enabled:
            return {"available": False, "url": url, "error": "network probes disabled"}
        try:
            with urllib.request.urlopen(url, timeout=timeout) as response:
                body = response.read().decode("utf-8")
            return {"available": True, "url": url, "data": json.loads(body)}
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            return {"available": False, "url": url, "error": str(exc)}

    def _post_gateway_emergency_stop(self) -> dict[str, Any]:
        """Use the gateway's narrow, ROS-aware hard-stop route for hardware."""
        url = f"http://127.0.0.1:8000{GATEWAY_EMERGENCY_STOP_ENDPOINT}"
        if not self._network_probes_enabled:
            return {"available": False, "url": url, "error": "network probes disabled"}
        request = urllib.request.Request(url, data=b"", method="POST")
        try:
            with urllib.request.urlopen(request, timeout=3.0) as response:
                body = response.read().decode("utf-8")
            return {"available": True, "url": url, "data": json.loads(body)}
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            return {"available": False, "url": url, "error": str(exc)}

    def contract_snapshot(self) -> dict[str, Any]:
        contracts = {
            key: self._fetch_gateway_json(path)
            for key, path in GATEWAY_CONTRACT_ENDPOINTS.items()
        }
        action_data = (
            contracts["action_contract"].get("data")
            if contracts["action_contract"].get("available")
            else {}
        )
        audit_data = (
            contracts["hri_contract_audit"].get("data")
            if contracts["hri_contract_audit"].get("available")
            else {}
        )
        actions = (
            action_data.get("actions", []) if isinstance(action_data, dict) else []
        )
        profiles = (
            action_data.get("profiles", {}) if isinstance(action_data, dict) else {}
        )
        return {
            "time": utc_now(),
            "gateway": self.gateway_health(),
            "endpoints": GATEWAY_CONTRACT_ENDPOINTS,
            "summary": {
                "actions": len(actions) if isinstance(actions, list) else 0,
                "profiles": list(profiles) if isinstance(profiles, dict) else [],
                "action_version": (
                    action_data.get("version")
                    if isinstance(action_data, dict)
                    else None
                ),
                "audit_version": (
                    audit_data.get("version") if isinstance(audit_data, dict) else None
                ),
                "audit_status": (
                    audit_data.get("status") if isinstance(audit_data, dict) else None
                ),
            },
            "contracts": contracts,
        }

    def _copy_evidence_pointer(self, source: Path, target_dir: Path) -> None:
        try:
            if source.is_symlink():
                resolved = source.resolve()
                if resolved.is_dir():
                    dest = target_dir / source.name
                    shutil.copytree(resolved, dest, dirs_exist_ok=True)
            elif source.is_file() and source.name == "latest_path.txt":
                path_text = source.read_text(encoding="utf-8").strip()
                if path_text:
                    resolved = Path(path_text)
                    if resolved.is_dir():
                        shutil.copytree(
                            resolved, target_dir / resolved.name, dirs_exist_ok=True
                        )
        except OSError as exc:
            self.emit(
                "warn",
                "No se pudo copiar evidencia auxiliar.",
                {"source": str(source), "error": str(exc)},
            )

    def _run_fixed_command(
        self,
        command: list[str],
        name: str,
        timeout: int,
        *,
        sanitized_environment: bool = False,
    ) -> list[str]:
        run_id = f"{name}-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
        run_dir = self.runs_dir / run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        log_file = run_dir / f"{name}.log"
        with log_file.open("w", encoding="utf-8") as handle:
            try:
                result = self._runner(
                    command,
                    cwd=self.repo_root,
                    env=(
                        self._shutdown_env()
                        if sanitized_environment
                        else self._runtime_env()
                    ),
                    stdout=handle,
                    stderr=subprocess.STDOUT,
                    text=True,
                    timeout=timeout,
                    check=False,
                )
            except subprocess.TimeoutExpired:
                handle.write(f"\n[TIMEOUT] {command} supero {timeout}s\n")
                self.emit("warn", f"{name} supero timeout.", {"log": str(log_file)})
                return [f"{name}: timeout"]
        if result.returncode != 0:
            self.emit(
                "warn",
                f"{name} termino con error.",
                {"return_code": result.returncode, "log": str(log_file)},
            )
            return [f"{name}: rc={result.returncode}"]
        self.emit("pass", f"{name} completado.", {"log": str(log_file)})
        return []

    def _cleanup_simulation_residuals(
        self, reason: str, *, sanitized_environment: bool = False
    ) -> list[str]:
        # The canonical stop validates recorded PIDs, signals their process groups,
        # excludes its ancestors and verifies exit. Reusing it is safer than a
        # substring-based pkill that could terminate the Control Center itself.
        return self._run_fixed_command(
            ["bash", "scripts/stop_voice_nav2_demo.sh"],
            f"{reason}_cleanup_sim_residuals",
            45,
            sanitized_environment=sanitized_environment,
        )

    @staticmethod
    def _process_parent(pid: int) -> int | None:
        try:
            suffix = (
                Path(f"/proc/{pid}/stat").read_text(encoding="utf-8").rsplit(")", 1)[1]
            )
            fields = suffix.split()
            return int(fields[1])
        except (IndexError, OSError, ValueError):
            return None

    @classmethod
    def _protected_process_ids(cls) -> set[int]:
        protected: set[int] = set()
        pid = os.getpid()
        while pid > 1 and pid not in protected:
            protected.add(pid)
            parent = cls._process_parent(pid)
            if parent is None:
                break
            pid = parent
        return protected

    @classmethod
    def _simulation_residual_process_ids(cls) -> list[int]:
        pattern = re.compile(SIMULATION_RESIDUAL_PATTERN)
        protected = cls._protected_process_ids()
        owner_uid = os.getuid()
        matches: list[int] = []
        for proc_dir in Path("/proc").iterdir():
            if not proc_dir.name.isdigit():
                continue
            pid = int(proc_dir.name)
            if pid <= 1 or pid in protected:
                continue
            try:
                if proc_dir.stat().st_uid != owner_uid:
                    continue
                cmdline = (proc_dir / "cmdline").read_bytes().replace(b"\0", b" ")
                environ = (proc_dir / "environ").read_bytes().split(b"\0")
            except OSError:
                continue
            tagged_simulation = any(
                item == b"TFG_TARGET_MODE=SIMULATION"
                or item.startswith(b"TFG_SIM_SCENARIO=")
                for item in environ
            )
            if tagged_simulation and pattern.search(
                cmdline.decode("utf-8", errors="replace")
            ):
                matches.append(pid)
        return sorted(matches)

    def _simulation_residuals_alive(self) -> bool:
        return bool(self._simulation_residual_process_ids())

    def _sim_runtime_clean_after_teardown(self) -> bool:
        return not self._simulation_residuals_alive() and not self.gateway_health().get(
            "available"
        )

    def _teardown_active_runtime(
        self,
        state: dict[str, Any],
        reason: str,
        *,
        preserve_errors: bool = False,
        sanitized_environment: bool = False,
    ) -> list[str]:
        mode = str(state.get("mode") or "IDLE")
        if mode == "IDLE":
            self.emit("info", "No habia runtime activo.", {"reason": reason})
            return []
        self.emit(
            "warn",
            "Teardown transaccional iniciado.",
            {"reason": reason, "previous_mode": mode},
        )
        errors: list[str] = self._terminate_start_wrapper(state, reason)
        if mode == "SIMULATION":
            errors.extend(
                self._run_fixed_command(
                    ["bash", "scripts/emergency_stop_sim.sh"],
                    f"{reason}_emergency_stop",
                    30,
                    sanitized_environment=sanitized_environment,
                )
            )
            errors.extend(
                self._run_fixed_command(
                    ["bash", "scripts/stop_voice_nav2_demo.sh"],
                    f"{reason}_stop_simulation",
                    45,
                    sanitized_environment=sanitized_environment,
                )
            )
            errors.extend(
                self._cleanup_simulation_residuals(
                    reason, sanitized_environment=sanitized_environment
                )
            )
            self.close_tools()
            if (
                not preserve_errors
                and errors
                and self._sim_runtime_clean_after_teardown()
            ):
                self.emit(
                    "warn",
                    "Teardown de simulacion recuperado tras errores parciales.",
                    {"reason": reason, "errors": errors},
                )
                errors = []
        elif mode.startswith("HARDWARE"):
            errors.extend(
                self._run_fixed_command(
                    ["bash", "scripts/stop_go2_lab_safe_voice.sh"],
                    f"{reason}_stop_go2_safe",
                    60,
                    sanitized_environment=sanitized_environment,
                )
            )
            errors.extend(
                self._run_fixed_command(
                    ["bash", "scripts/stop_voice_nav2_demo.sh"],
                    f"{reason}_stop_sim_residual",
                    45,
                    sanitized_environment=sanitized_environment,
                )
            )
            errors.extend(
                self._cleanup_simulation_residuals(
                    reason, sanitized_environment=sanitized_environment
                )
            )
            self.close_tools()
            if (
                not preserve_errors
                and errors
                and self._sim_runtime_clean_after_teardown()
            ):
                self.emit(
                    "warn",
                    "Residuos de simulacion limpiados tras errores parciales.",
                    {"reason": reason, "errors": errors},
                )
                errors = []
        else:
            errors.extend(
                self._run_fixed_command(
                    ["bash", "scripts/stop_voice_nav2_demo.sh"],
                    f"{reason}_stop_unknown_sim",
                    45,
                    sanitized_environment=sanitized_environment,
                )
            )
            errors.extend(
                self._run_fixed_command(
                    ["bash", "scripts/stop_go2_lab_safe_voice.sh"],
                    f"{reason}_stop_unknown_go2",
                    60,
                    sanitized_environment=sanitized_environment,
                )
            )
            errors.extend(
                self._cleanup_simulation_residuals(
                    reason, sanitized_environment=sanitized_environment
                )
            )
            self.close_tools()
            if (
                not preserve_errors
                and errors
                and self._sim_runtime_clean_after_teardown()
            ):
                self.emit(
                    "warn",
                    "Runtime desconocido recuperado tras limpieza de simulacion.",
                    {"reason": reason, "errors": errors},
                )
                errors = []
        if command_exists("docker"):
            errors.extend(
                self._run_fixed_command(
                    ["docker", "compose", "-f", "compose/compose.yaml", "down"],
                    f"{reason}_docker_down",
                    45,
                    sanitized_environment=sanitized_environment,
                )
            )
        if command_exists("ros2"):
            self._run_fixed_command(
                [
                    "bash",
                    "-lc",
                    "source scripts/source_ros_env.sh && "
                    "source scripts/lib/ros2_cli_daemon.sh && "
                    "tfg_stop_ros2_cli_daemon",
                ],
                f"{reason}_ros_daemon_stop",
                30,
                sanitized_environment=sanitized_environment,
            )
        if not errors:
            self._write_state(self._default_state())
            self.emit("pass", "Teardown transaccional completado.", {"reason": reason})
        return errors

    def display_status(self) -> dict[str, Any]:
        env = {
            "DISPLAY": os.environ.get("DISPLAY"),
            "WAYLAND_DISPLAY": os.environ.get("WAYLAND_DISPLAY"),
            "XDG_CURRENT_DESKTOP": os.environ.get("XDG_CURRENT_DESKTOP"),
            "XDG_SESSION_TYPE": os.environ.get("XDG_SESSION_TYPE"),
        }
        available = bool(env["DISPLAY"] or env["WAYLAND_DISPLAY"])
        return {
            "available": available,
            "env": env,
            "message": (
                "Sesion grafica detectada."
                if available
                else "Sin DISPLAY/WAYLAND_DISPLAY; abre desde escritorio Ubuntu local."
            ),
        }

    def gateway_health(self) -> dict[str, Any]:
        now = time.monotonic()
        if self._gateway_health_cache is not None:
            cached_at, cached_payload = self._gateway_health_cache
            if now - cached_at <= self._gateway_health_ttl_s:
                return dict(cached_payload)
        url = "http://127.0.0.1:8000/api/health"
        if not self._network_probes_enabled:
            payload = {
                "available": False,
                "url": url,
                "error": "network probes disabled",
            }
            self._gateway_health_cache = (now, payload)
            return dict(payload)
        try:
            with urllib.request.urlopen(url, timeout=0.35) as response:
                body = response.read().decode("utf-8")
            payload = {"available": True, "url": url, "body": json.loads(body)}
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            payload = {"available": False, "url": url, "error": str(exc)}
        self._gateway_health_cache = (now, payload)
        return dict(payload)

    def gateway_runtime_action_state(self) -> dict[str, Any]:
        url = "http://127.0.0.1:8000/api/runtime/action-state"
        if not self._network_probes_enabled:
            return {
                "available": False,
                "url": url,
                "error": "network probes disabled",
                "state": {},
            }
        try:
            with urllib.request.urlopen(url, timeout=0.45) as response:
                body = response.read().decode("utf-8")
            payload = json.loads(body)
            state = payload.get("state") if isinstance(payload, dict) else {}
            return {
                "available": True,
                "url": url,
                "body": payload,
                "state": state or {},
            }
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            return {"available": False, "url": url, "error": str(exc), "state": {}}

    def go2_command_set_snapshot(self, mode: str | None = None) -> dict[str, Any]:
        path = self.repo_root / "config" / "go2" / "action_allowlist.yaml"
        approval_path_raw = os.environ.get(
            "TFG_GO2_COMMAND_SET_APPROVAL_PATH", ""
        ).strip()
        approval_required = mode in GO2_APPROVAL_PROFILE_BY_MODE
        approval: dict[str, Any] = {
            "configured": bool(approval_path_raw),
            "required_for_mode": approval_required,
            "valid": False,
            "read_only": True,
            "activation_effect": "none",
            "status": "missing" if not approval_path_raw else "invalid",
        }
        try:
            import yaml

            payload = yaml.safe_load(path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001 - malformed policy must fail closed
            return {
                "schema": "tfg.control_center.go2_command_set.v2",
                "available": False,
                "verified_on_robot": False,
                "verify_on_robot": True,
                "approval": approval,
                "error": f"allowlist_invalid:{type(exc).__name__}",
            }
        command_set = payload.get("command_set") if isinstance(payload, dict) else None
        command_set = command_set if isinstance(command_set, dict) else {}
        api_ids = command_set.get("api_ids")
        api_ids = api_ids if isinstance(api_ids, dict) else {}
        command_set_id = str(command_set.get("id") or "")
        expected_api_ids: dict[str, int] = {}
        try:
            expected_api_ids = {
                "StopMove": int(api_ids["StopMove"]),
                "Move": int(api_ids["Move"]),
            }
        except (KeyError, TypeError, ValueError):
            approval["status"] = "allowlist_invalid"

        if approval_path_raw and command_set_id and expected_api_ids:
            try:
                projection = _go2_command_set_approval_validator()(
                    Path(approval_path_raw),
                    allowlist_path=path,
                    expected_command_set=command_set_id,
                    expected_api_ids=expected_api_ids,
                    expected_profile=GO2_APPROVAL_PROFILE_BY_MODE.get(str(mode or "")),
                    repo_root=self.repo_root,
                )
                approval.update(
                    {
                        "valid": True,
                        "status": "valid",
                        "approval_id": projection.get("approval_id"),
                        "approved_at": projection.get("approved_at"),
                        "expires_at": projection.get("expires_at"),
                        "profiles": projection.get("profiles", []),
                        "command_set": projection.get("command_set"),
                    }
                )
            except Exception as exc:  # noqa: BLE001 - approval failures stay private
                approval["status"] = "invalid_or_expired"
                approval["error_code"] = type(exc).__name__
        return {
            "schema": "tfg.control_center.go2_command_set.v2",
            "available": bool(command_set),
            "id": command_set_id or None,
            "verified_on_robot": approval.get("valid") is True,
            "verify_on_robot": command_set.get("verify_on_robot") is True,
            "path": str(path.relative_to(self.repo_root)),
            "approval": approval,
        }

    @staticmethod
    def real_operational_truth(state: dict[str, Any]) -> dict[str, Any]:
        """Report only observed permission; a configured phase never permits motion."""
        mode = str(state.get("mode") or "IDLE")
        policy = state.get("real_mode_policy")
        if not isinstance(policy, dict):
            policy = REAL_MODE_POLICIES["HARDWARE_SAFE_LAB"]
        launched_profile = str(state.get("launched_profile") or "IDLE")
        runtime_contract = state.get("gateway_runtime_contract")
        runtime_contract = (
            runtime_contract if isinstance(runtime_contract, dict) else {}
        )
        runtime_contract_payload = runtime_contract.get("data")
        runtime_contract_payload = (
            runtime_contract_payload
            if isinstance(runtime_contract_payload, dict)
            else {}
        )
        observed_profile = str(
            runtime_contract_payload.get("deployment_profile") or ""
        ).upper()
        observed_target_mode = str(
            runtime_contract_payload.get("target_mode") or ""
        ).upper()
        runtime_action = state.get("runtime_action")
        runtime_action = runtime_action if isinstance(runtime_action, dict) else {}
        action_state = runtime_action.get("state")
        action_state = action_state if isinstance(action_state, dict) else {}
        readiness = state.get("go2_readiness")
        readiness = readiness if isinstance(readiness, dict) else {}
        motion_safety = state.get("motion_safety")
        motion_safety = motion_safety if isinstance(motion_safety, dict) else {}
        motion_payload = motion_safety.get("data")
        motion_payload = motion_payload if isinstance(motion_payload, dict) else {}
        live_state = motion_payload.get("state")
        live_state = live_state if isinstance(live_state, dict) else {}
        command_set = state.get("go2_command_set")
        command_set = command_set if isinstance(command_set, dict) else {}
        approval = command_set.get("approval")
        approval = approval if isinstance(approval, dict) else {}
        release_gate = state.get("release_gate")
        release_gate = release_gate if isinstance(release_gate, dict) else {}
        bridge = state.get("go2_bridge")
        bridge = bridge if isinstance(bridge, dict) else {}
        bridge_payload = bridge.get("data")
        bridge_payload = bridge_payload if isinstance(bridge_payload, dict) else {}
        bridge_state = bridge_payload.get("state")
        bridge_state = bridge_state if isinstance(bridge_state, dict) else {}
        bridge_last_command = bridge_payload.get("last_command")
        bridge_last_command = (
            bridge_last_command if isinstance(bridge_last_command, dict) else {}
        )

        is_hardware = mode.startswith("HARDWARE")
        configured = bool(state.get("real_mode_configured"))
        movement_profile = str(policy.get("movement") or "blocked")
        blocking_gates: list[dict[str, str]] = []
        if not is_hardware:
            blocking_gates.append(
                {
                    "gate": "runtime_hardware",
                    "reason": "El robot real no esta en ejecucion.",
                }
            )
        elif movement_profile == "blocked":
            blocking_gates.append(
                {
                    "gate": "perfil_real",
                    "reason": "La fase segura bloquea movimiento real.",
                }
            )
        elif not configured:
            blocking_gates.append(
                {
                    "gate": "configuracion_fase",
                    "reason": "La fase de movimiento no esta configurada.",
                }
            )
        if is_hardware and launched_profile != mode:
            blocking_gates.append(
                {
                    "gate": "perfil_lanzado",
                    "reason": (
                        f"La fase mostrada ({mode}) no coincide con el proceso "
                        f"lanzado ({launched_profile})."
                    ),
                }
            )
        if is_hardware and (
            runtime_contract.get("available") is not True
            or observed_target_mode != "HARDWARE"
            or not observed_profile
        ):
            blocking_gates.append(
                {
                    "gate": "contrato_runtime_gateway",
                    "reason": (
                        "El gateway no expone un contrato vivo del perfil hardware."
                    ),
                }
            )
        elif is_hardware and observed_profile != launched_profile:
            blocking_gates.append(
                {
                    "gate": "perfil_gateway",
                    "reason": (
                        f"El gateway declara {observed_profile}, pero el Centro "
                        f"registro {launched_profile} como perfil lanzado."
                    ),
                }
            )
        if not bool(runtime_action.get("available")):
            blocking_gates.append(
                {
                    "gate": "accion_ros",
                    "reason": "No hay estado de accion ROS confirmado por el gateway.",
                }
            )
        if readiness.get("status") == "FAIL" or int(readiness.get("fail") or 0) > 0:
            blocking_gates.append(
                {"gate": "readiness_go2", "reason": "El readiness Go2 contiene fallos."}
            )
        if release_gate.get("eligible") is not True:
            blocking_gates.append(
                {
                    "gate": "release_evidence_hri_v2",
                    "reason": (
                        "Falta release evidence HRI v2 completa, integra y fresca."
                    ),
                }
            )
        if (
            not bool(command_set.get("verified_on_robot"))
            or approval.get("valid") is not True
        ):
            blocking_gates.append(
                {
                    "gate": "command_set_approval",
                    "reason": (
                        "Falta aprobacion privada vigente del command-set para la fase real."
                    ),
                }
            )
        if movement_profile != "blocked":
            bridge_ready = bool(
                bridge.get("available")
                and bridge_payload.get("available")
                and bridge_payload.get("fresh")
                and bridge_state.get("backend") == "sdk2"
                and bridge_state.get("armed") is True
            )
            if not bridge_ready:
                blocking_gates.append(
                    {
                        "gate": "go2_command_bridge",
                        "reason": (
                            "El bridge SDK2 armado no publica estado vivo y fresco."
                        ),
                    }
                )
        motion_state_available = bool(
            motion_safety.get("available")
            and motion_payload.get("available")
            and motion_payload.get("fresh")
            and live_state.get("target_mode") == mode
        )
        permission_key = (
            "navigation_allowed"
            if movement_profile in {"mapped", "full"}
            else "movement_allowed"
        )
        if not motion_state_available:
            blocking_gates.append(
                {
                    "gate": "telemetria_motion_gate",
                    "reason": "No hay una instantanea ROS fresca de todos los gates.",
                }
            )
        elif live_state.get(permission_key) is not True:
            reasons = live_state.get(
                "navigation_blocking_reasons"
                if permission_key == "navigation_allowed"
                else "blocking_reasons"
            )
            blocking_gates.append(
                {
                    "gate": "motion_safety_gate",
                    "reason": "Bloqueos vivos: " + ", ".join(map(str, reasons or [])),
                }
            )
        motion_permitted = not blocking_gates
        return {
            "schema": "tfg.control_center.real_operational_truth.v1",
            "configured_phase": {
                "mode": mode,
                "label": str(policy.get("label") or mode),
                "movement_profile": movement_profile,
                "configured": configured,
            },
            "runtime_profile": {
                "launched_profile": launched_profile,
                "gateway_available": runtime_contract.get("available") is True,
                "gateway_deployment_profile": observed_profile or None,
                "gateway_target_mode": observed_target_mode or None,
                "matches_configured_phase": bool(
                    is_hardware
                    and launched_profile == mode
                    and observed_profile == mode
                    and observed_target_mode == "HARDWARE"
                ),
            },
            "ros_action": {
                "available": bool(runtime_action.get("available")),
                "source": runtime_action.get("url"),
                "phase": str(action_state.get("phase") or "unknown"),
                "action": str(action_state.get("action") or "none"),
                "action_id": action_state.get("action_id"),
                "command_id": action_state.get("command_id"),
                "updated_at": action_state.get("updated_at"),
            },
            "telemetry": {
                "motion_gate_available": motion_state_available,
                "status": "ready" if motion_state_available else "missing_or_stale",
                "reason": motion_payload.get("reason"),
                "age_seconds": motion_payload.get("age_seconds"),
                "state": live_state,
                "bridge_available": bool(
                    bridge.get("available")
                    and bridge_payload.get("available")
                    and bridge_payload.get("fresh")
                ),
                "bridge_age_seconds": bridge_payload.get("age_seconds"),
                "bridge_state": bridge_state,
                "bridge_last_command": bridge_last_command,
                "command_set_id": command_set.get("id"),
                "command_set_verified": bool(command_set.get("verified_on_robot")),
                "command_set_approval": {
                    "configured": bool(approval.get("configured")),
                    "valid": approval.get("valid") is True,
                    "status": approval.get("status"),
                    "approval_id": approval.get("approval_id"),
                    "expires_at": approval.get("expires_at"),
                    "read_only": True,
                },
                "release_gate_eligible": release_gate.get("eligible") is True,
            },
            "motion_permitted": motion_permitted,
            "motion_permission": "allowed" if motion_permitted else "blocked",
            "blocking_gates": blocking_gates,
        }

    def process_snapshot(self) -> dict[str, Any]:
        pids: list[dict[str, Any]] = []
        pid_files = [
            (
                "simulation",
                self.repo_root / "var" / "voice_nav2_demo" / "latest" / "pids.env",
            ),
            ("go2_safe", self._resolve_latest_go2_pid_file()),
        ]
        for source, latest_pid_file in pid_files:
            if not latest_pid_file or not latest_pid_file.exists():
                continue
            for line in latest_pid_file.read_text(
                encoding="utf-8", errors="ignore"
            ).splitlines():
                if "=" not in line:
                    continue
                name, raw_pid = line.split("=", 1)
                try:
                    pid = int(raw_pid)
                except ValueError:
                    continue
                alive = pid_is_alive(pid)
                if alive:
                    pids.append(
                        {"source": source, "name": name, "pid": pid, "alive": True}
                    )
        tools = []
        for entry in self._read_tool_registry():
            pid = int(entry.get("pid") or 0)
            alive = pid_is_alive(pid)
            if alive:
                tools.append({**entry, "alive": True})
        return {"tracked": pids, "tools": tools}

    def resources_snapshot(self) -> dict[str, Any]:
        return collect_resource_snapshot(runner=self._runner)

    def hri_offline_release_snapshot(self) -> dict[str, Any]:
        latest_json = self.repo_root / "var" / "hri_offline_release" / "latest.json"
        base: dict[str, Any] = {
            "schema": "tfg.control_center.hri_offline_release.v2",
            "evidence_version": HRI_OFFLINE_RELEASE_VERSION,
            "available": False,
            "status": "missing",
            "reported_status": None,
            "complete": False,
            "integrity_valid": False,
            "fresh": False,
            "eligible": False,
            "age_seconds": None,
            "max_age_seconds": HRI_OFFLINE_RELEASE_MAX_AGE_S,
            "validation_errors": ["evidence_missing"],
            "summary_path": "var/hri_offline_release/latest.json",
            "message": "Ejecuta ./scripts/validate_hri_offline_release.sh antes de la demo.",
        }
        try:
            payload = json.loads(latest_json.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return base
        except (OSError, json.JSONDecodeError) as exc:
            return {
                **base,
                "status": "invalid",
                "validation_errors": ["evidence_unreadable"],
                "message": f"No se pudo leer el ultimo gate offline: {exc}",
            }

        errors: list[str] = []
        expected_fields = {
            "schema",
            "version",
            "timestamp",
            "recorded_at",
            "started_at",
            "status",
            "complete",
            "scope",
            "pytest_scope",
            "git",
            "freshness",
            "termination_signal",
            "required_checks",
            "required_results",
            "checks",
            "integrity",
        }
        if not isinstance(payload, dict):
            payload = {}
            errors.append("root_not_object")
        elif set(payload) != expected_fields:
            errors.append("top_level_fields_invalid")

        if payload.get("schema") != HRI_OFFLINE_RELEASE_SCHEMA:
            errors.append("schema_not_v2")
        if payload.get("version") != HRI_OFFLINE_RELEASE_VERSION:
            errors.append("version_not_v2")
        if payload.get("scope") != "offline_hri_no_robot_no_ros_gui":
            errors.append("scope_invalid")
        if payload.get("status") != "PASS":
            errors.append("status_not_pass")
        if payload.get("complete") is not True:
            errors.append("execution_incomplete")
        if payload.get("termination_signal") is not None:
            errors.append("termination_signal_present")

        timestamp = payload.get("timestamp")
        try:
            datetime.strptime(str(timestamp), "%Y%m%d-%H%M%S")
        except ValueError:
            errors.append("timestamp_invalid")

        for field_name in ("started_at", "recorded_at"):
            try:
                datetime.strptime(str(payload.get(field_name)), "%Y-%m-%dT%H:%M:%SZ")
            except ValueError:
                errors.append(f"{field_name}_invalid")

        git_evidence = payload.get("git")
        if (
            not isinstance(git_evidence, dict)
            or set(git_evidence) != {"branch", "commit"}
            or not isinstance(git_evidence.get("branch"), str)
            or not re.fullmatch(r"[0-9a-f]{40}", str(git_evidence.get("commit") or ""))
        ):
            errors.append("git_evidence_invalid")

        freshness_evidence = payload.get("freshness")
        if (
            not isinstance(freshness_evidence, dict)
            or set(freshness_evidence) != {"age_seconds", "max_age_seconds", "is_fresh"}
            or isinstance(freshness_evidence.get("age_seconds"), bool)
            or not isinstance(freshness_evidence.get("age_seconds"), int)
            or int(freshness_evidence.get("age_seconds", -1)) < 0
            or isinstance(freshness_evidence.get("max_age_seconds"), bool)
            or not isinstance(freshness_evidence.get("max_age_seconds"), int)
            or int(freshness_evidence.get("max_age_seconds", 0)) <= 0
            or freshness_evidence.get("is_fresh") is not True
        ):
            errors.append("freshness_evidence_invalid")

        required = payload.get("required_checks")
        required = required if isinstance(required, list) else []
        if (
            not required
            or any(not isinstance(item, str) or not item for item in required)
            or len(required) != len(set(required))
        ):
            errors.append("required_checks_invalid")

        checks = payload.get("checks")
        check_list = checks if isinstance(checks, list) else []
        check_names: list[str] = []
        check_statuses: list[str] = []
        checks_shape_valid = True
        for item in check_list:
            if not isinstance(item, dict) or set(item) != {
                "name",
                "status",
                "duration_s",
                "log",
            }:
                checks_shape_valid = False
                continue
            if (
                not isinstance(item.get("name"), str)
                or not isinstance(item.get("status"), str)
                or isinstance(item.get("duration_s"), bool)
                or not isinstance(item.get("duration_s"), int)
                or int(item["duration_s"]) < 0
                or not isinstance(item.get("log"), str)
            ):
                checks_shape_valid = False
                continue
            check_names.append(item["name"])
            check_statuses.append(item["status"])
        if not checks_shape_valid or check_names != required:
            errors.append("checks_do_not_match_required_order")
        if any(status != "PASS" for status in check_statuses):
            errors.append("non_pass_checks")

        required_results = payload.get("required_results")
        result_list = required_results if isinstance(required_results, list) else []
        normalized_results: list[tuple[str, str]] = []
        results_shape_valid = True
        for item in result_list:
            if (
                not isinstance(item, dict)
                or set(item) != {"name", "status"}
                or not isinstance(item.get("name"), str)
                or not isinstance(item.get("status"), str)
            ):
                results_shape_valid = False
                continue
            normalized_results.append((item["name"], item["status"]))
        expected_results = [(name, "PASS") for name in required]
        if not results_shape_valid or normalized_results != expected_results:
            errors.append("required_results_invalid")

        integrity = payload.get("integrity")
        integrity_valid = bool(
            isinstance(integrity, dict)
            and set(integrity)
            == {
                "required_order_valid",
                "missing_checks",
                "duplicate_checks",
                "unexpected_checks",
                "non_pass_checks",
                "git_commit_present",
                "timestamps_fresh",
            }
            and integrity.get("required_order_valid") is True
            and integrity.get("missing_checks") == []
            and integrity.get("duplicate_checks") == []
            and integrity.get("unexpected_checks") == []
            and integrity.get("non_pass_checks") == []
            and integrity.get("git_commit_present") is True
            and integrity.get("timestamps_fresh") is True
        )
        if not integrity_valid:
            errors.append("integrity_invalid")

        try:
            age_seconds = time.time() - latest_json.stat().st_mtime
        except OSError:
            age_seconds = float("inf")
        fresh = (
            -HRI_OFFLINE_RELEASE_FUTURE_SKEW_S
            <= age_seconds
            <= HRI_OFFLINE_RELEASE_MAX_AGE_S
        )
        if not fresh:
            errors.append(
                "evidence_from_future"
                if age_seconds < -HRI_OFFLINE_RELEASE_FUTURE_SKEW_S
                else "evidence_stale"
            )

        eligible = not errors
        failed_checks = [
            name
            for name, status in zip(check_names, check_statuses)
            if status != "PASS"
        ]
        return {
            **base,
            "available": True,
            "status": "PASS" if eligible else ("stale" if not fresh else "invalid"),
            "reported_status": payload.get("status"),
            "timestamp": timestamp,
            "scope": payload.get("scope"),
            "complete": payload.get("complete") is True,
            "integrity_valid": integrity_valid,
            "fresh": fresh,
            "eligible": eligible,
            "age_seconds": (
                round(max(0.0, age_seconds), 1) if age_seconds != float("inf") else None
            ),
            "validation_errors": errors,
            "check_count": len(check_list),
            "passed_count": sum(status == "PASS" for status in check_statuses),
            "failed_count": len(failed_checks),
            "failed_checks": failed_checks,
            "message": (
                "Release evidence HRI v2 completa, integra y fresca."
                if eligible
                else "Release evidence HRI bloqueada: " + ", ".join(errors)
            ),
        }

    def go2_static_readiness_snapshot(self) -> dict[str, Any]:
        base: dict[str, Any] = {
            "schema": "tfg.control_center.go2_static_readiness.v1",
            "available": False,
            "status": "missing",
            "summary_path": "var/go2_lab_safe/static_readiness_latest.txt",
            "message": "Ejecuta el readiness Go2 estatico antes de preparar robot real.",
        }
        pointer = (
            self.repo_root / "var" / "go2_lab_safe" / "static_readiness_latest.txt"
        )
        try:
            raw_target = pointer.read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            return base
        except OSError as exc:
            return {
                **base,
                "status": "invalid",
                "message": f"No se pudo leer el puntero de readiness Go2: {exc}",
            }
        if not raw_target:
            return base
        candidate = Path(raw_target)
        if not candidate.is_absolute():
            candidate = self.repo_root / candidate
        allowed_root = (self.repo_root / "var" / "go2_lab_safe").resolve(strict=False)
        resolved = candidate.resolve(strict=False)
        try:
            relative_dir = resolved.relative_to(allowed_root)
        except ValueError:
            return {
                **base,
                "status": "invalid",
                "message": "El puntero de readiness Go2 apunta fuera de var/go2_lab_safe.",
            }
        if not resolved.name.startswith("static_readiness_"):
            return {
                **base,
                "status": "invalid",
                "message": "El puntero de readiness Go2 no apunta a static_readiness_*.",
            }
        summary_file = resolved / "summary.txt"
        try:
            summary_lines = summary_file.read_text(encoding="utf-8").splitlines()
        except OSError as exc:
            return {
                **base,
                "status": "invalid",
                "message": f"No se pudo leer summary.txt de readiness Go2: {exc}",
            }
        summary: dict[str, Any] = {}
        for line in summary_lines:
            if "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip()
            if key in {"pass", "warn", "fail"} and value.isdigit():
                summary[key] = int(value)
            else:
                summary[key] = value
        status = str(summary.get("status") or "unknown")
        fail_count = int(summary.get("fail") or 0)
        warn_count = int(summary.get("warn") or 0)
        return {
            **base,
            "available": True,
            "status": status,
            "summary_path": str(
                Path("var") / "go2_lab_safe" / relative_dir / "summary.txt"
            ),
            "interface": summary.get("interface"),
            "ros_domain_id": summary.get("ros_domain_id"),
            "rmw": summary.get("rmw"),
            "ros_localhost_only": summary.get("ros_localhost_only"),
            "pass": int(summary.get("pass") or 0),
            "warn": warn_count,
            "fail": fail_count,
            "message": (
                "Go2 static readiness sin fallos."
                if status == "PASS" and fail_count == 0
                else (
                    "Go2 readiness con advertencias; revisar antes de robot real."
                    if fail_count == 0
                    else "Go2 readiness tiene fallos; no preparar robot real."
                )
            ),
        }

    def _resolve_latest_go2_pid_file(self) -> Path | None:
        latest_path = self.repo_root / "var" / "go2_lab_safe" / "latest_path.txt"
        try:
            target = Path(latest_path.read_text(encoding="utf-8").strip())
        except OSError:
            return None
        candidate = target / "pids.env"
        return candidate if candidate.exists() else None

    def state(self) -> dict[str, Any]:
        data = self.reconcile_stale_state()
        data["runtime_config"] = self._read_runtime_config()
        data["display"] = self.display_status()
        data["gateway"] = self.gateway_health()
        data["gateway_runtime_contract"] = self._fetch_gateway_json(
            "/api/runtime-contract"
        )
        data["semantic_interpreter"] = self.semantic_interpreter_status()
        data["runtime_action"] = self.gateway_runtime_action_state()
        data["motion_safety"] = self._fetch_gateway_json("/api/runtime/motion-safety")
        data["go2_bridge"] = self._fetch_gateway_json("/api/runtime/go2-bridge")
        data["processes"] = self.process_snapshot()
        data["resources"] = self.resources_snapshot()
        data["release_gate"] = self.hri_offline_release_snapshot()
        data["go2_readiness"] = self.go2_static_readiness_snapshot()
        data["go2_command_set"] = self.go2_command_set_snapshot(
            mode=str(data.get("mode") or "IDLE")
        )
        data["real_operational_truth"] = self.real_operational_truth(data)
        data["commands"] = {
            "scenarios": SIMULATION_SCENARIOS,
            "voice_backends": sorted(VOICE_BACKENDS),
            "modes": sorted(PRODUCT_MODES),
            "rmw_implementations": sorted(RMW_IMPLEMENTATIONS),
            "rosbag_presets": {
                key: list(value) for key, value in ROSBAG_PRESETS.items()
            },
            "real_mode_policies": REAL_MODE_POLICIES,
            "tools": {
                key: {
                    "label": value["label"],
                    "requires_display": bool(value.get("requires_display")),
                }
                for key, value in OPEN_TOOLS.items()
            },
            "tests": {
                key: {"label": value["label"], "timeout": value["timeout"]}
                for key, value in TECHNICAL_TESTS.items()
            },
        }
        data["host"] = {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "commands": {
                "bash": command_exists("bash"),
                "docker": command_exists("docker"),
                "ros2": command_exists("ros2"),
                "rviz2": command_exists("rviz2"),
                "gzclient": command_exists("gzclient"),
                "xdg-open": command_exists("xdg-open"),
            },
        }
        data["ui_locks"] = self.ui_locks(data)
        return data

    @staticmethod
    def _guide_prompt(
        label: str,
        command: str,
        *,
        intent: str,
        priority: bool = False,
        mode: str = "preview",
    ) -> dict[str, Any]:
        return {
            "label": label,
            "command": command,
            "intent": intent,
            "priority": priority,
            "mode": "priority" if priority else mode,
        }

    @staticmethod
    def _guide_check(
        label: str,
        status: str,
        detail: str,
    ) -> dict[str, str]:
        return {"label": label, "status": status, "detail": detail}

    @staticmethod
    def _guide_object_phrase(item: dict[str, Any]) -> str:
        object_class = str(item.get("object_class") or "").strip().lower()
        color = str(item.get("color") or "").strip().lower()
        article, noun = GUIDE_OBJECT_LABELS_ES.get(object_class, ("el", "objeto"))
        parts = [article, noun]
        if color and color != "unknown":
            parts.append(GUIDE_COLOR_LABELS_ES.get(color, color.replace("_", " ")))
        phrase = " ".join(parts).strip()
        if phrase != "el objeto":
            return phrase
        fallback = str(
            item.get("label") or item.get("object_id") or "el objeto mas cercano"
        ).strip()
        return fallback.replace("_", " ")

    def _perception_inventory_probe(self) -> dict[str, Any]:
        probe = self._fetch_gateway_json("/api/perception/inventory", timeout=0.45)
        data = probe.get("data", {})
        if not isinstance(data, dict):
            return {}
        inventory = data.get("inventory", {})
        if isinstance(inventory, dict):
            return {
                **inventory,
                "scan_gate": data.get("scan_gate", {}),
                "health": data.get("health", {}),
            }
        return {}

    def _lab_voice_cheatsheet_probe(self) -> dict[str, Any]:
        probe = self._fetch_gateway_json("/api/lab-voice-cheatsheet", timeout=0.45)
        data = probe.get("data", {})
        if not isinstance(data, dict):
            return {"available": False, "source_endpoint": "/api/lab-voice-cheatsheet"}
        return {
            **data,
            "available": bool(probe.get("available")),
            "source_endpoint": "/api/lab-voice-cheatsheet",
        }

    @staticmethod
    def _guide_prompt_label_from_phrase(phrase: str) -> str:
        clean = phrase.strip()
        lowered = clean.lower()
        if lowered == "robot para":
            return "Parar"
        if lowered.startswith("robot,"):
            clean = clean.split(",", 1)[1].strip()
        return clean[:1].upper() + clean[1:]

    def _guide_prompts_from_cheatsheet(
        self, cheatsheet: dict[str, Any], *, mode: str
    ) -> list[dict[str, Any]]:
        if not cheatsheet.get("available"):
            return []
        if mode.startswith("HARDWARE"):
            entries = cheatsheet.get("hardware_safe_now", [])
        elif mode == "SIMULATION":
            entries = [
                *(cheatsheet.get("simulation_only", []) or []),
                *(cheatsheet.get("object_dialogue", []) or []),
            ]
        else:
            entries = []
        if not isinstance(entries, list):
            return []
        prompts: list[dict[str, Any]] = []
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            phrase = str(entry.get("phrase") or "").strip()
            if not phrase:
                continue
            intent = str(entry.get("intent") or entry.get("expected") or "cheatsheet")
            priority = intent in {"report_status", "stop"} or phrase == "robot para"
            prompt = self._guide_prompt(
                self._guide_prompt_label_from_phrase(phrase),
                phrase,
                intent=intent,
                priority=priority,
                mode="priority" if priority else "preview",
            )
            prompt["source"] = "lab_voice_cheatsheet"
            prompt["detail"] = str(
                entry.get("effect") or entry.get("reason") or ""
            ).strip()
            prompts.append(prompt)
        return prompts

    def _blocked_guide_prompts_from_cheatsheet(
        self, cheatsheet: dict[str, Any], *, mode: str
    ) -> list[dict[str, Any]]:
        if not cheatsheet.get("available") or not mode.startswith("HARDWARE"):
            return []
        entries = cheatsheet.get("hardware_recognized_but_blocked", [])
        if not isinstance(entries, list):
            return []

        prompts: list[dict[str, Any]] = []
        seen: set[str] = set()
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            phrase = str(entry.get("phrase") or "").strip()
            if not phrase or phrase in seen:
                continue
            seen.add(phrase)
            intent = str(entry.get("intent") or entry.get("expected") or "blocked")
            reason = str(
                entry.get("reason")
                or entry.get("effect")
                or "bloqueado por modo seguro"
            ).strip()
            prompt = self._guide_prompt(
                self._guide_prompt_label_from_phrase(phrase),
                phrase,
                intent=intent,
                mode="blocked",
            )
            prompt["source"] = "lab_voice_cheatsheet"
            prompt["blocked"] = True
            prompt["detail"] = reason
            prompt["reason"] = reason
            prompts.append(prompt)
        return prompts

    def _voice_help_sections_from_cheatsheet(
        self, cheatsheet: dict[str, Any], *, mode: str
    ) -> list[dict[str, Any]]:
        if not cheatsheet.get("available"):
            return []
        if mode.startswith("HARDWARE"):
            section_specs = [
                ("hardware_safe_now", "Disponibles sin movimiento", "available"),
                (
                    "hardware_recognized_but_blocked",
                    "Reconocidas pero bloqueadas",
                    "blocked",
                ),
            ]
        elif mode == "SIMULATION":
            section_specs = [
                ("simulation_only", "Simulacion", "available"),
                ("object_dialogue", "Dialogo con objetos", "available"),
            ]
        else:
            return []

        sections: list[dict[str, Any]] = []
        for key, title, status in section_specs:
            entries = cheatsheet.get(key, [])
            if not isinstance(entries, list):
                continue
            items: list[dict[str, Any]] = []
            seen: set[str] = set()
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                phrase = str(entry.get("phrase") or "").strip()
                if not phrase or phrase in seen:
                    continue
                seen.add(phrase)
                detail = str(entry.get("effect") or entry.get("reason") or "").strip()
                items.append(
                    {
                        "label": self._guide_prompt_label_from_phrase(phrase),
                        "phrase": phrase,
                        "intent": str(
                            entry.get("intent") or entry.get("expected") or key
                        ),
                        "status": status,
                        "detail": detail,
                    }
                )
            if items:
                sections.append(
                    {
                        "key": key,
                        "title": title,
                        "status": status,
                        "items": items[:6],
                    }
                )
        return sections

    @staticmethod
    def _select_guide_prompts(
        prompts: list[dict[str, Any]], *, limit: int = 6
    ) -> list[dict[str, Any]]:
        unique: list[dict[str, Any]] = []
        seen: set[str] = set()
        for prompt in prompts:
            command = str(prompt.get("command") or "").strip()
            key = command or str(prompt.get("label") or "").strip()
            if not key or key in seen:
                continue
            seen.add(key)
            unique.append(prompt)
        if len(unique) <= limit:
            return unique

        selected = unique[:limit]
        selected_keys = {
            str(item.get("command") or item.get("label") or "").strip()
            for item in selected
        }
        priority_prompts = [
            item
            for item in unique[limit:]
            if bool(item.get("priority")) or item.get("mode") == "priority"
        ]
        for priority in priority_prompts:
            key = str(priority.get("command") or priority.get("label") or "").strip()
            if not key or key in selected_keys:
                continue
            for index in range(len(selected) - 1, -1, -1):
                candidate = selected[index]
                if not (
                    bool(candidate.get("priority"))
                    or candidate.get("mode") == "priority"
                ):
                    removed_key = str(
                        candidate.get("command") or candidate.get("label") or ""
                    ).strip()
                    selected[index] = priority
                    selected_keys.discard(removed_key)
                    selected_keys.add(key)
                    break
        return selected

    def semantic_interpreter_status(self) -> dict[str, Any]:
        probe = self._fetch_gateway_json(
            "/api/semantic-interpreter-candidate-schema",
            timeout=0.45,
        )
        payload = {
            "available": bool(probe.get("available")),
            "url": probe.get("url"),
            "runtime_status": "unavailable",
            "configured_backend": "unavailable",
            "active_backend": "unavailable",
            "supported_backends": [],
            "default_backend": "unavailable",
            "release_tier": "unpromoted",
            "strict_promotion": False,
            "optional_model_enabled": False,
            "may_publish_ros": False,
            "may_call_task_manager": False,
            "backend_contract": {},
            "fallback": probe.get("error"),
            "local_model": {
                "provider": "local_http",
                "configured": False,
                "endpoint_configured": False,
                "endpoint_is_loopback": False,
                "model": None,
                "format": None,
                "keep_alive": None,
                "attempted": False,
                "first_before_cloud": True,
                "timeout_seconds": None,
            },
            "cloud": {
                "provider": "gemini",
                "configured": False,
                "api_key_configured": False,
                "model": None,
                "models": [],
                "timeout_seconds": None,
                "attempted": False,
                "request_in_flight": False,
                "backoff_active": False,
                "backoff_remaining_seconds": 0.0,
                "backoff_reason": "",
                "backoff_models": {},
                "min_interval_seconds": 0.0,
                "cooldown_active": False,
                "cooldown_remaining_seconds": 0.0,
                "cooldown_models": {},
                "per_utterance_budget": {
                    "source": "semantic_interpreter_per_utterance",
                    "max_requests": 0,
                    "total_timeout_seconds": 0.0,
                    "requests_used": 0,
                    "remaining_requests": 0,
                    "elapsed_seconds": 0.0,
                    "exhausted": False,
                    "exhausted_reason": None,
                },
            },
        }
        data = probe.get("data", {})
        if not isinstance(data, dict):
            return payload
        provider = data.get("provider", {})
        if not isinstance(provider, dict):
            provider = {}
        backend_contract = provider.get("backend_contract")
        if not isinstance(backend_contract, dict):
            backend_contract = data.get("backend_contract", {})
        if not isinstance(backend_contract, dict):
            backend_contract = {}
        cloud = provider.get("cloud")
        if not isinstance(cloud, dict):
            cloud = payload["cloud"]
        local_model = provider.get("local_model")
        if not isinstance(local_model, dict):
            local_model = payload["local_model"]
        payload.update(
            {
                "runtime_status": data.get("runtime_status", "unknown"),
                "configured_backend": provider.get("configured_backend", "unknown"),
                "active_backend": provider.get("active_backend", "unknown"),
                "supported_backends": provider.get(
                    "supported_backends",
                    backend_contract.get("supported_backends", []),
                ),
                "default_backend": provider.get(
                    "default_backend",
                    backend_contract.get("default_backend", "unknown"),
                ),
                "release_tier": provider.get("release_tier", "unpromoted"),
                "strict_promotion": bool(provider.get("strict_promotion")),
                "optional_model_enabled": bool(provider.get("optional_model_enabled")),
                "may_publish_ros": bool(provider.get("may_publish_ros")),
                "may_call_task_manager": bool(provider.get("may_call_task_manager")),
                "backend_contract": backend_contract,
                "fallback": provider.get("fallback"),
                "local_model": {
                    "provider": str(local_model.get("provider") or "local_http"),
                    "configured": bool(local_model.get("configured")),
                    "endpoint_configured": bool(local_model.get("endpoint_configured")),
                    "endpoint_is_loopback": bool(
                        local_model.get("endpoint_is_loopback")
                    ),
                    "model": local_model.get("model"),
                    "format": local_model.get("format"),
                    "keep_alive": local_model.get("keep_alive"),
                    "attempted": bool(local_model.get("attempted")),
                    "first_before_cloud": bool(
                        local_model.get("first_before_cloud", True)
                    ),
                    "timeout_seconds": local_model.get("timeout_seconds"),
                },
                "cloud": {
                    "provider": str(cloud.get("provider") or "gemini"),
                    "configured": bool(cloud.get("configured")),
                    "api_key_configured": bool(cloud.get("api_key_configured")),
                    "model": cloud.get("model"),
                    "models": (
                        cloud.get("models")
                        if isinstance(cloud.get("models"), list)
                        else []
                    ),
                    "timeout_seconds": cloud.get("timeout_seconds"),
                    "attempted": bool(cloud.get("attempted")),
                    "request_in_flight": bool(cloud.get("request_in_flight")),
                    "backoff_active": bool(cloud.get("backoff_active")),
                    "backoff_remaining_seconds": cloud.get(
                        "backoff_remaining_seconds", 0.0
                    ),
                    "backoff_reason": str(cloud.get("backoff_reason") or ""),
                    "backoff_models": (
                        cloud.get("backoff_models")
                        if isinstance(cloud.get("backoff_models"), dict)
                        else {}
                    ),
                    "min_interval_seconds": cloud.get("min_interval_seconds", 0.0),
                    "cooldown_active": bool(cloud.get("cooldown_active")),
                    "cooldown_remaining_seconds": cloud.get(
                        "cooldown_remaining_seconds", 0.0
                    ),
                    "cooldown_models": (
                        cloud.get("cooldown_models")
                        if isinstance(cloud.get("cooldown_models"), dict)
                        else {}
                    ),
                    "per_utterance_budget": (
                        cloud.get("per_utterance_budget")
                        if isinstance(cloud.get("per_utterance_budget"), dict)
                        else payload["cloud"]["per_utterance_budget"]
                    ),
                },
            }
        )
        return payload

    def operational_guide(self) -> dict[str, Any]:
        state = self.state()
        mode = str(state.get("mode") or "IDLE")
        operation = str(state.get("operation") or "idle")
        scenario = str(
            state.get("scenario")
            or state.get("runtime_config", {}).get("default_scenario")
            or DEFAULT_PRODUCT_SCENARIO
        )
        gateway_available = bool(state.get("gateway", {}).get("available"))
        semantic_interpreter = (
            state.get("semantic_interpreter", {})
            if isinstance(state.get("semantic_interpreter"), dict)
            else {}
        )
        release_gate = (
            state.get("release_gate", {})
            if isinstance(state.get("release_gate"), dict)
            else {}
        )
        go2_readiness = (
            state.get("go2_readiness", {})
            if isinstance(state.get("go2_readiness"), dict)
            else {}
        )
        runtime_state = state.get("runtime_action", {}).get("state", {})
        if not isinstance(runtime_state, dict):
            runtime_state = {}
        phase = str(runtime_state.get("phase") or "idle")
        inventory = self._perception_inventory_probe() if gateway_available else {}
        inventory_available = bool(inventory.get("available"))
        detection_count = int(inventory.get("detection_count") or 0)
        summary = inventory.get("summary") if isinstance(inventory, dict) else {}
        motion_ready_count = (
            int(summary.get("motion_ready_count") or 0)
            if isinstance(summary, dict)
            else 0
        )
        voice_cheatsheet = (
            self._lab_voice_cheatsheet_probe() if gateway_available else {}
        )

        prompts = [
            self._guide_prompt(
                "Estado",
                "robot, estado",
                intent="report_status",
                priority=True,
            ),
            self._guide_prompt(
                "Parar",
                "robot para",
                intent="stop",
                priority=True,
            ),
        ]
        checklist = [
            self._guide_check(
                "Centro",
                "ok" if state.get("status") == "ready" else "warn",
                str(state.get("status") or "unknown"),
            ),
            self._guide_check(
                "Gateway HRI",
                "ok" if gateway_available else "warn",
                "activo" if gateway_available else "parado",
            ),
            self._guide_check(
                "Comprension",
                (
                    "ok"
                    if semantic_interpreter.get("active_backend")
                    in {
                        "rules",
                        "rules_fallback",
                        "local_model",
                        "cloud_gemini",
                        "api_model",
                    }
                    else "warn"
                ),
                str(semantic_interpreter.get("active_backend") or "unavailable"),
            ),
            self._guide_check(
                "Accion ROS",
                "warn" if phase in BUSY_ACTION_PHASES else "ok",
                phase,
            ),
        ]
        release_status = str(release_gate.get("status") or "missing")
        release_failed = int(release_gate.get("failed_count") or 0)
        release_checks = int(release_gate.get("check_count") or 0)
        release_ok = (
            bool(release_gate.get("available"))
            and release_status == "PASS"
            and release_failed == 0
        )
        release_blocked = bool(release_gate.get("available")) and (
            release_failed > 0 or release_status == "invalid"
        )
        checklist.append(
            self._guide_check(
                "Release offline",
                "ok" if release_ok else "block" if release_blocked else "warn",
                f"PASS ({release_checks} checks)" if release_ok else release_status,
            )
        )
        go2_status = str(go2_readiness.get("status") or "missing")
        go2_fail = int(go2_readiness.get("fail") or 0)
        go2_warn = int(go2_readiness.get("warn") or 0)
        go2_ok = (
            bool(go2_readiness.get("available"))
            and go2_status == "PASS"
            and go2_fail == 0
        )
        go2_blocked = bool(go2_readiness.get("available")) and (
            go2_fail > 0 or go2_status == "invalid"
        )
        checklist.append(
            self._guide_check(
                "Go2 estatico",
                "ok" if go2_ok else "block" if go2_blocked else "warn",
                (
                    f"{go2_status}: {go2_warn} avisos, {go2_fail} fallos"
                    if go2_readiness.get("available")
                    else go2_status
                ),
            )
        )
        primary_action: dict[str, Any] | None = None
        stage = "runtime_ready"
        title = "Runtime estable"
        message = "Puedes pedir una tarea o elegir una accion guiada."
        guardrails = [
            (
                "En simulacion, las acciones seguras se ejecutan directamente y muestran "
                "su progreso."
                if mode == "SIMULATION"
                else "En el robot real, el movimiento conserva autorizacion y comprobaciones."
            ),
            "Parar, consultar estado e interrumpir siguen disponibles durante cada tarea.",
        ]

        if operation in TRANSITION_OPERATIONS:
            stage = "transitioning"
            title = "Cambio en curso"
            message = (
                "Espera a que termine el arranque o parada antes de enviar tareas."
            )
            prompts = prompts[:2]
            checklist.append(
                self._guide_check("Cambio de modo", "warn", "operacion en curso")
            )
        elif phase in BUSY_ACTION_PHASES:
            stage = "runtime_busy"
            title = "Accion en curso"
            current = runtime_state.get("action") or "accion"
            message = (
                f"Estoy ejecutando {current}. Ahora solo conviene consultar estado, "
                "parar o interrumpir."
            )
            prompts = [
                prompts[0],
                prompts[1],
                self._guide_prompt(
                    "Interrumpir",
                    "cancela",
                    intent="interrupt",
                    priority=True,
                ),
            ]
            primary_action = {
                "type": "voice_command",
                "label": "Consultar estado",
                "command": "robot, estado",
                "mode": "priority",
            }
        elif phase == "emergency_stopped":
            stage = "emergency"
            title = "Parada extrema activa"
            message = (
                "No envio tareas normales hasta revisar estado y preparar de nuevo."
            )
            primary_action = {
                "type": "control",
                "label": "Parar runtime",
                "action": "stop_runtime",
            }
            checklist.append(self._guide_check("Parada", "block", "emergency_stopped"))
        elif mode == "IDLE":
            stage = "idle"
            title = "Listo para arrancar"
            message = (
                "El camino recomendado es simulacion de descubrimiento con voz local."
            )
            primary_action = {
                "type": "start_simulation",
                "label": "Lanzar descubrimiento",
                "scenario": "lab_discovery",
                "backend": "whisper",
            }
            prompts = [
                self._guide_prompt(
                    "Tras arrancar: actualizar vista",
                    "robot, explora el laboratorio",
                    intent="explore_environment",
                    mode="load",
                ),
                self._guide_prompt(
                    "Tras arrancar: estado",
                    "robot, estado",
                    intent="report_status",
                    mode="load",
                ),
                self._guide_prompt(
                    "Tras arrancar: ayuda",
                    "ayuda",
                    intent="capability_query",
                    mode="dialogue",
                ),
                self._guide_prompt(
                    "Tras arrancar: demo guiada",
                    "haz la demo guiada de capacidades",
                    intent="guided_demo_route",
                    mode="load",
                ),
            ]
            checklist.append(self._guide_check("Runtime", "warn", "sin arrancar"))
        elif not gateway_available:
            stage = "gateway_unavailable"
            title = "Runtime sin voz"
            message = "El Centro esta vivo, pero el gateway HRI no responde."
            primary_action = {
                "type": "control",
                "label": "Parar y relanzar",
                "action": "stop_runtime",
            }
            checklist.append(self._guide_check("Voz", "block", "gateway parado"))
        elif mode == "SIMULATION" and scenario == "lab_discovery":
            if not inventory_available or detection_count <= 0:
                stage = "scan_required"
                title = "Actualizar la vista del laboratorio"
                message = (
                    "Espero una imagen reciente de la camara orbital para reconocer "
                    "objetos. El robot permanece quieto."
                )
                primary_action = {
                    "type": "voice_command",
                    "label": "Actualizar vista",
                    "command": "robot, explora el laboratorio",
                    "mode": "priority",
                }
                prompts = [
                    self._guide_prompt(
                        "Actualizar vista",
                        "robot, explora el laboratorio",
                        intent="explore_environment",
                        priority=True,
                    ),
                    self._guide_prompt(
                        "Mirar alrededor",
                        "mira alrededor",
                        intent="inventory_query",
                        mode="dialogue",
                    ),
                    *prompts,
                ]
                checklist.append(
                    self._guide_check("Inventario", "warn", "esperando vista orbital")
                )
            else:
                stage = "inventory_ready"
                title = "Inventario listo"
                message = (
                    f"He reconocido {detection_count} objetos. Puedes elegir por "
                    "clase, color u ordinal si hay ambiguedad."
                )
                detections = inventory.get("detections", [])
                first_object = (
                    detections[0] if isinstance(detections, list) and detections else {}
                )
                object_phrase = self._guide_object_phrase(
                    first_object if isinstance(first_object, dict) else {}
                )
                prompts = [
                    self._guide_prompt(
                        "Que hago ahora",
                        "que puedo hacer ahora",
                        intent="capability_query",
                        mode="dialogue",
                    ),
                    self._guide_prompt(
                        "Inventario",
                        "mira alrededor",
                        intent="inventory_query",
                        mode="dialogue",
                    ),
                    self._guide_prompt(
                        "Ponte cerca",
                        f"ponte cerca de {object_phrase}",
                        intent="approach_object",
                    ),
                    self._guide_prompt(
                        "Mirar objeto",
                        f"mirame {object_phrase}",
                        intent="take_snapshot",
                    ),
                    self._guide_prompt(
                        "Demo guiada",
                        "haz la demo guiada de capacidades",
                        intent="guided_demo_route",
                    ),
                    *prompts,
                ]
                primary_action = {
                    "type": "voice_command",
                    "label": "Que puedo hacer",
                    "command": "que puedo hacer ahora",
                    "mode": "dialogue",
                }
                checklist.append(
                    self._guide_check(
                        "Inventario",
                        "ok",
                        f"{detection_count} objetos, {motion_ready_count} motion-ready",
                    )
                )
        elif mode.startswith("HARDWARE"):
            stage = "real_safe"
            title = "Robot real en modo seguro"
            message = (
                "Prioriza observabilidad, rosbag, camara, health y parada antes de "
                "activar fases con movimiento."
            )
            primary_action = {
                "type": "voice_command",
                "label": "Consultar estado",
                "command": "robot, estado",
                "mode": "priority",
            }
            prompts = [
                prompts[0],
                self._guide_prompt(
                    "Mirar alrededor",
                    "mira alrededor",
                    intent="inventory_query",
                    mode="dialogue",
                ),
                prompts[1],
            ]
            checklist.append(
                self._guide_check("Movimiento real", "block", "bloqueado por defecto")
            )
        else:
            prompts = [
                self._guide_prompt(
                    "Ruta guiada",
                    "inicia la ruta guiada de objetos",
                    intent="guided_demo_route",
                ),
                self._guide_prompt(
                    "Demo guiada",
                    "haz la demo guiada de capacidades",
                    intent="guided_demo_route",
                ),
                self._guide_prompt(
                    "Ayuda",
                    "ayuda",
                    intent="capability_query",
                    mode="dialogue",
                ),
                self._guide_prompt(
                    "Estado",
                    "robot, estado",
                    intent="report_status",
                    priority=True,
                ),
                self._guide_prompt(
                    "Parar",
                    "robot para",
                    intent="stop",
                    priority=True,
                ),
            ]
            primary_action = {
                "type": "voice_command",
                "label": "Ruta guiada",
                "command": "inicia la ruta guiada de objetos",
                "mode": "preview",
            }

        return {
            "schema": "tfg.control_center.operational_guide.v1",
            "stage": stage,
            "title": title,
            "message": message,
            "mode": mode,
            "scenario": scenario,
            "runtime_phase": phase,
            "primary_action": primary_action,
            "voice_prompts": self._select_guide_prompts(
                [
                    *prompts,
                    *self._guide_prompts_from_cheatsheet(voice_cheatsheet, mode=mode),
                ]
            ),
            "blocked_voice_prompts": self._select_guide_prompts(
                self._blocked_guide_prompts_from_cheatsheet(
                    voice_cheatsheet,
                    mode=mode,
                )
            ),
            "checklist": checklist,
            "guardrails": guardrails,
            "voice_cheatsheet": {
                "available": bool(voice_cheatsheet.get("available")),
                "version": voice_cheatsheet.get("version"),
                "source_endpoint": voice_cheatsheet.get("source_endpoint"),
            },
            "voice_help_sections": self._voice_help_sections_from_cheatsheet(
                voice_cheatsheet,
                mode=mode,
            ),
            "inventory": {
                "available": inventory_available,
                "detection_count": detection_count,
                "motion_ready_count": motion_ready_count,
            },
            "semantic_interpreter": semantic_interpreter,
        }

    def action_context(self) -> dict[str, Any]:
        """Grafo de posibilidades anotado para el modo activo (dual-mode)."""
        state = self.reconcile_stale_state()
        config = self._read_runtime_config()
        live_mode = str(state.get("mode") or "IDLE")
        target_configured = str(config.get("target_mode", "SIMULATION"))
        # Escenario activo (mapa): el que corre, o el configurado por defecto. El grafo
        # expone solo las entidades reales de ese mapa.
        live_scenario = str(state.get("scenario") or "").strip()
        scenario = (
            "lab_discovery"
            if live_mode.startswith("HARDWARE")
            else live_scenario
            or str(config.get("default_scenario", DEFAULT_PRODUCT_SCENARIO)).strip()
        )
        sim_permissive = os.environ.get("TFG_SIM_PERMISSIVE", "").strip().lower() in {
            "1",
            "true",
            "yes",
            "on",
        }
        perception_probe = self._fetch_gateway_json(
            "/api/perception/inventory", timeout=0.45
        )
        perception_data = perception_probe.get("data", {})
        perception_inventory = (
            perception_data.get("inventory", {})
            if isinstance(perception_data, dict)
            else {}
        )
        if isinstance(perception_inventory, dict) and isinstance(perception_data, dict):
            perception_inventory = {
                **perception_inventory,
                "scan_gate": perception_data.get("scan_gate", {}),
                "health": perception_data.get("health", {}),
            }
        context = build_action_context(
            live_mode,
            scenario=scenario,
            real_mode_policies=REAL_MODE_POLICIES,
            sim_permissive=sim_permissive,
            perception_inventory=(
                perception_inventory if isinstance(perception_inventory, dict) else {}
            ),
        )
        context["target_mode_configured"] = target_configured
        return context

    def ui_locks(self, state: dict[str, Any]) -> dict[str, Any]:
        mode = str(state.get("mode") or "IDLE")
        operation = str(state.get("operation") or "idle")
        transitioning = operation in TRANSITION_OPERATIONS
        display_available = bool(state.get("display", {}).get("available"))
        gateway_available = bool(state.get("gateway", {}).get("available"))
        runtime_action = state.get("runtime_action", {}).get("state", {})
        action_phase = str(runtime_action.get("phase") or "idle")
        action_can_accept = bool(runtime_action.get("can_accept_normal_command", True))
        release_gate = state.get("release_gate")
        release_gate = release_gate if isinstance(release_gate, dict) else {}
        command_set = state.get("go2_command_set")
        command_set = command_set if isinstance(command_set, dict) else {}
        approval = command_set.get("approval")
        approval = approval if isinstance(approval, dict) else {}
        operational_truth = state.get("real_operational_truth")
        operational_truth = (
            operational_truth if isinstance(operational_truth, dict) else {}
        )
        runtime_profile = operational_truth.get("runtime_profile")
        runtime_profile = runtime_profile if isinstance(runtime_profile, dict) else {}
        runtime_profile_consistent = bool(
            runtime_profile.get("matches_configured_phase")
        )
        real_motion_gates_ready = bool(
            release_gate.get("eligible") is True
            and approval.get("valid") is True
            and runtime_profile_consistent
        )
        active_runtime = mode != "IDLE"
        if transitioning:
            message = "Operacion en curso. Espera a que termine antes de cambiar escenario o modo."
        elif action_phase in {
            "accepted",
            "dispatching",
            "navigating",
            "dwell",
            "preempting",
        }:
            message = (
                "Accion ROS en curso. Se bloquean ordenes normales; "
                "siguen disponibles estado, stop e interrupciones."
            )
        elif action_phase == "emergency_stopped":
            message = "Parada extrema activa. Revisa estado y prepara de nuevo antes de continuar."
        elif active_runtime:
            message = "Runtime estable. Puedes parar, abrir herramientas o cambiar de modo mediante parada limpia."
        else:
            message = (
                "Centro listo. Puedes lanzar simulacion o preparar robot real seguro."
            )
        return {
            "transitioning": transitioning,
            "active_runtime": active_runtime,
            "can_start_simulation": not transitioning,
            "can_start_real_safe": not transitioning,
            "can_stop": active_runtime and operation != "stopping",
            "can_open_tools": display_available and not transitioning,
            "can_start_rosbag": active_runtime and not transitioning,
            "can_use_hri": gateway_available and not transitioning,
            "can_arm_real_motion": real_motion_gates_ready and not transitioning,
            "release_gate_eligible": release_gate.get("eligible") is True,
            "command_set_approval_valid": approval.get("valid") is True,
            "real_runtime_profile": runtime_profile.get("launched_profile"),
            "real_gateway_profile": runtime_profile.get("gateway_deployment_profile"),
            "real_runtime_profile_consistent": runtime_profile_consistent,
            "action_phase": action_phase,
            "action_can_accept_normal_command": action_can_accept,
            "message": message,
        }
