from __future__ import annotations

import copy
import json
import re
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any

from intent_parser import RuleIntentParser
from intent_parser.speech_aid import interpret as speech_aid_interpret

from .perceived_objects import semantic_object_ready

try:
    from jsonschema import Draft202012Validator
    from jsonschema.exceptions import SchemaError
except ImportError:  # Fail closed at validation time if the runtime is incomplete.
    Draft202012Validator = None  # type: ignore[assignment,misc]
    SchemaError = ValueError  # type: ignore[assignment,misc]


VERSION = "2026.07.semantic-interpreter-candidate-v2"
ROUTER = "semantic_interpreter_candidate"
SUPPORTED_BACKENDS = ("rules", "local_model", "api_model", "cloud_gemini")
DEFAULT_BACKEND = "rules"
DEFAULT_GEMINI_MODEL = "gemini-3.1-flash-lite"
DEFAULT_GEMINI_ENDPOINT = ""
DEFAULT_GEMINI_INTERACTIONS_ENDPOINT = (
    "https://generativelanguage.googleapis.com/v1beta/interactions"
)
DEFAULT_GEMINI_GENERATE_CONTENT_BASE = (
    "https://generativelanguage.googleapis.com/v1beta/models"
)
CLOUD_BACKENDS = {"api_model", "cloud_gemini"}
LOCAL_MODEL_FORMATS = {"openai_chat", "ollama_chat", "llama_completion"}
DEFAULT_LOCAL_MODEL_FORMAT = "openai_chat"
DEFAULT_LOCAL_MODEL_NAME = "semantic-local"
# Ollama uses -1 to keep a model resident until the owning runtime unloads it
# explicitly. This avoids a cold recovery after a long simulation while the
# stop script still releases the VRAM deterministically.
LOCAL_KEEP_ALIVE_PATTERN = re.compile(r"^(?:-1|0|[1-9][0-9]{0,4}(?:ms|s|m|h))$")
CRITICAL_ACTIONS = {"stop", "cancel", "emergency_abort_to_safe_zone"}
NULL_MODEL_TOKENS = {
    "",
    "desconocida",
    "desconocido",
    "n/a",
    "none",
    "null",
    "unknown",
}
CRITICAL_COMMAND_PATTERNS = {
    "stop": (
        r"^(?:para|deten\w*|alto|stop|interrumpe|cesa|quieto|frena\w*|corta)\b",
        r"^(?:no te muevas|no sigas)\b",
    ),
    "cancel": (
        r"^(?:cancela\w*|anula\w*|abandona|descarta)\b",
        r"^(?:suprime|elimina|retira)\b.{0,40}"
        r"\b(?:encargo|tarea|orden|mision|accion)\b",
    ),
    "emergency_abort_to_safe_zone": (
        r"^(?:emergencia|retirada extrema|recuperacion de emergencia)\b",
        r"^(?:activa|aborta|ejecuta).{0,64}\bemergencia\b",
        r"^(?:para|deten\w*|interrumpe|cesa|frena\w*|cancela\w*|aborta)\b"
        r".{0,72}\b(?:retir\w*|regresa|vuelve|replieg\w*)\b"
        r".{0,32}\b(?:area|zona)\s+segura\b",
    ),
}
SEMANTIC_ACTION_GUIDE_ES = (
    "Catalogo semantico cerrado por significado: "
    "take_snapshot guarda una foto o imagen; inspect observa o analiza sin guardar; "
    "approach acerca el robot o reduce la distancia; push empuja o aparta; "
    "grasp coge o sujeta; press pulsa o presiona; scan actualiza el inventario "
    "mirando el entorno; report informa de estado, inventario o capacidades y usa "
    "el intent especifico correspondiente; go_to_pose navega a una zona conocida; "
    "return_home vuelve al origen; go_to_charging_station va al cargador; stop "
    "detiene movimiento; cancel cancela la tarea; emergency_abort_to_safe_zone "
    "solo representa una emergencia explicita; none indica que no se entiende la "
    "accion. Identifica primero la accion que pide el usuario y conservala aunque "
    "la instantanea indique que no esta permitida para el objeto: en ese caso usa "
    "action_unsupported, pero no sustituyas la accion por report ni por otra "
    "affordance. ask_capabilities es una consulta de solo lectura y puede preguntar "
    "por cualquier objeto detectado."
)
KNOWN_PLACE_GUIDE_ES = (
    "Destinos nominales cerrados del grafo, distintos de los objetos detectados: "
    "safe_zone es el area de retorno, refugio o recuperacion; inspection_zone es "
    "el area de trabajo destinada a inspeccion, revision o examen; "
    "charging_station es la base o punto donde se recarga la bateria. Una "
    "referencia clara a uno de estos destinos no requiere que aparezca en "
    "inventory.objects y nunca lleva object_id. Tabla obligatoria: safe_zone -> "
    "intent go_to_known_place, requested_action go_to_pose; inspection_zone -> "
    "intent go_to_known_place, requested_action go_to_pose; charging_station -> "
    "intent go_to_charging_station, requested_action go_to_charging_station. "
    "El nombre inspection_zone describe un destino; nunca lo traduzcas como "
    "inspect_object ni requested_action inspect."
)
INVENTORY_REPORT_PHRASES = (
    "que ves",
    "qué ves",
    "que objetos ves",
    "qué objetos ves",
    "que objetos hay",
    "qué objetos hay",
    "dime que ves",
    "dime qué ves",
    "dime que objetos hay",
    "dime qué objetos hay",
    "mira que hay",
    "mira qué hay",
    "que objetos tienes localizados",
    "qué objetos tienes localizados",
    "dime el inventario",
    "mira alrededor",
    "lista objetos",
    "inventario",
)
SCAN_COMMAND_PHRASES = (
    "mira que hay ahi",
    "mira que hay ahí",
    "que tienes delante",
    "identifica que objetos tienes delante",
    "observa la sala",
    "observa el laboratorio",
    "mira toda la sala",
    "mira toda la habitacion",
    "mira toda la habitación",
    "mira por la sala",
    "revisa que hay en la sala",
    "revisa qué hay en la sala",
    "echa un vistazo",
    "echa 1 vistazo",
    "haz un escaneo",
    "inicia el escaneo",
    "escanea la habitacion",
    "escanea la habitación",
    "escanea el laboratorio",
    "haz un barrido",
    "barrido 360",
)
CAPABILITY_HELP_PHRASES = (
    "ayuda",
    "ayudame",
    "que puedes hacer",
    "qué puedes hacer",
    "que sabes hacer",
    "qué sabes hacer",
    "que puedo decir",
    "qué puedo decir",
    "que puedo decirte",
    "qué puedo decirte",
    "que te puedo pedir",
    "qué te puedo pedir",
    "que puedo pedirte",
    "qué puedo pedirte",
    "que hago ahora",
    "qué hago ahora",
    "que puedo hacer",
    "qué puedo hacer",
    "que puedo hacer ahora",
    "qué puedo hacer ahora",
    "que opciones tengo",
    "qué opciones tengo",
    "no se que hacer",
    "no sé qué hacer",
    "no se por donde empezar",
    "no sé por dónde empezar",
    "por donde empiezo",
    "por dónde empiezo",
    "como te uso",
    "cómo te uso",
    "como funciona esto",
    "cómo funciona esto",
    "como paro",
    "cómo paro",
    "como paro el robot",
    "cómo paro el robot",
    "como se para",
    "cómo se para",
    "como detengo el robot",
    "cómo detengo el robot",
    "como cancelo la tarea",
    "cómo cancelo la tarea",
    "dime tus opciones",
    "tus opciones",
    "opciones",
)
DEMO_GUIDANCE_PHRASES = (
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
DIALOGUE_ONLY_TEXT_FRAGMENTS = tuple(
    dict.fromkeys(
        (*INVENTORY_REPORT_PHRASES, *CAPABILITY_HELP_PHRASES, *DEMO_GUIDANCE_PHRASES)
    )
)
BACKEND_CONTRACT = {
    "contract": "semantic_interpreter_candidate_only",
    "supported_backends": list(SUPPORTED_BACKENDS),
    "default_backend": DEFAULT_BACKEND,
    "fallback_required": True,
    "timeout_required": True,
    "allowed_outputs": [ROUTER],
    "dialogue_only_text_fragments": list(DIALOGUE_ONLY_TEXT_FRAGMENTS),
    "forbidden_capabilities": [
        "publish_ros",
        "call_task_manager",
        "execute_motion",
    ],
}
INTENT_BY_ACTION = {
    "find_visual_target": ("approach_object", "approach"),
    "inspect": ("inspect_object", "inspect"),
    "take_snapshot": ("take_snapshot", "take_snapshot"),
    "explore_environment": ("scan_environment", "scan"),
    "report_status": ("report_status", "report"),
    "status": ("report_status", "report"),
    "stop": ("stop", "stop"),
    "cancel": ("cancel", "cancel"),
    "return_home": ("return_home", "return_home"),
    "go_to_charging_station": (
        "go_to_charging_station",
        "go_to_charging_station",
    ),
    "emergency_abort_to_safe_zone": (
        "emergency_abort_to_safe_zone",
        "emergency_abort_to_safe_zone",
    ),
    "push_object": ("push_object", "push"),
    "grasp_object": ("grasp_object", "grasp"),
    "press_button": ("press_button", "press"),
}

CONTACT_ACTIONS = {"push", "grasp", "press"}
MOTION_ACTIONS = {
    "approach",
    "scan",
    "go_to_pose",
    "push",
    "grasp",
    "press",
    "return_home",
    "go_to_charging_station",
    "emergency_abort_to_safe_zone",
}
PERCEPTION_ACTIONS = {
    "approach",
    "inspect",
    "take_snapshot",
    "scan",
    "push",
    "grasp",
    "press",
}
READ_ONLY_ACTIONS = {"inspect", "take_snapshot", "report", "cancel", "none"}

# The optional models see a deliberately small semantic view of the live system.
# It is an input hint, not a new authority: graph validation, SafetySupervisor and
# TaskManager remain the only components allowed to authorize an action.
SEMANTIC_CONTEXT_VERSION = "tfg.hri.semantic-context.v1"
SEMANTIC_CONTEXT_MAX_OBJECTS = 12
DEFAULT_CLOUD_MAX_REQUESTS_PER_UTTERANCE = 2
DEFAULT_CLOUD_TOTAL_TIMEOUT_SECONDS = 5.0
CLOUD_REQUEST_TIMEOUT_MIN_SECONDS = 2.0
CLOUD_REQUEST_TIMEOUT_MAX_SECONDS = 3.0
LOCAL_REQUEST_TIMEOUT_MAX_SECONDS = 10.0
LOCAL_MODEL_CONFIDENCE_FLOOR = 0.8
CONTEXT_ANCHORED_CONFIDENCE = 0.85
CONTEXT_OBJECT_ACTIONS = frozenset(
    {"approach", "inspect", "take_snapshot", "push", "grasp", "press"}
)
KNOWN_PLACE_OBJECT_CLASSES = {
    "go_to_pose": frozenset({"safe_zone", "inspection_zone"}),
    "go_to_charging_station": frozenset({"charging_station"}),
}
AFFORDANCE_TO_SEMANTIC_ACTION = {
    "approach": "approach",
    "approach_marker": "approach",
    "approach_object": "approach",
    "find_visual_target": "approach",
    "inspect": "inspect",
    "inspect_marker": "inspect",
    "inspect_object": "inspect",
    "take_snapshot": "take_snapshot",
    "take_snapshot_with_permission": "take_snapshot",
    "push": "push",
    "push_object": "push",
    "grasp": "grasp",
    "grasp_object": "grasp",
    "press": "press",
    "press_button": "press",
    "return_home": "return_home",
    "go_to_pose": "go_to_pose",
    "go_to_charging_station": "go_to_charging_station",
    "emergency_abort_to_safe_zone": "emergency_abort_to_safe_zone",
    "stop": "stop",
    "cancel": "cancel",
    "report_status": "report",
    "status": "report",
    "explore_environment": "scan",
}
MODEL_ACTION_ALIASES = {
    "unknown": "none",
    "approach_object": "approach",
    "inspect_object": "inspect",
    "take_photo": "take_snapshot",
    "take_picture": "take_snapshot",
    "scan_environment": "scan",
    "report_inventory": "report",
    "report_status": "report",
    "push_object": "push",
    "grasp_object": "grasp",
    "press_button": "press",
    "go_to_known_place": "go_to_pose",
    "abort": "emergency_abort_to_safe_zone",
}

# High-signal language anchors may select only actions already represented by
# the deterministic parser and semantic contract. They do not add capabilities.
RULE_ACTION_BY_SEMANTIC_ANCHOR = {
    "approach": "find_visual_target",
    "inspect": "inspect",
    "take_snapshot": "take_snapshot",
    "scan": "explore_environment",
    "push": "push_object",
    "grasp": "grasp_object",
    "press": "press_button",
    "return_home": "return_home",
}

OBJECT_CLASS_ALIASES = {
    "area de inspeccion": "inspection_zone",
    "area segura": "safe_zone",
    "asiento": "chair",
    "baliza": "cone",
    "balon": "ball",
    "ball_orange": "ball",
    "ball_blue": "ball",
    "bola": "ball",
    "bottle_green": "bottle",
    "envase": "bottle",
    "frasco": "bottle",
    "botones": "button",
    "box_blue": "box",
    "button_red": "button",
    "cargador": "charging_station",
    "etiqueta": "marker",
    "humano": "person",
    "instrumento": "tool",
    "macuto": "backpack",
    "pulsador": "button",
    "pulsadores": "button",
    "recipiente": "bottle",
    "soft_object": "soft_object",
    "tag": "marker",
    "usuario": "person",
    "utensilio": "tool",
    "vaso": "cup",
    "zona de carga": "charging_station",
}

OBJECT_CLASS_LABELS_ES = {
    "ball": "pelota",
    "bottle": "botella",
    "button": "boton",
    "box": "caja",
    "cup": "taza",
    "backpack": "mochila",
    "chair": "silla",
    "cone": "cono",
    "person": "persona",
    "soft_object": "objeto blando",
    "marker": "marcador",
    "tray": "bandeja",
    "tool": "herramienta",
    "obstacle": "obstaculo",
    "unknown": "objeto desconocido",
    "charging_station": "estacion de carga",
    "safe_zone": "zona segura",
    "inspection_zone": "zona de inspeccion",
    "target": "objetivo",
}

OBJECT_ARTICLES_ES = {
    "button": "el",
    "cone": "el",
    "marker": "el",
    "obstacle": "el",
    "soft_object": "el",
    "target": "el",
    "tool": "el",
    "unknown": "el",
}

COLOR_LABELS_ES = {
    "orange": "naranja",
    "green": "verde",
    "blue": "azul",
    "red": "rojo",
    "yellow": "amarillo",
    "white": "blanco",
    "black": "negro",
    "gray": "gris",
    "grey": "gris",
    "purple": "morado",
    "brown": "marron",
}

FEMININE_COLOR_LABELS_ES = {
    "red": "roja",
    "yellow": "amarilla",
    "white": "blanca",
    "black": "negra",
    "purple": "morada",
}

CANONICAL_ACTION_TEMPLATES_ES = {
    "approach": "robot, acercate a {obj}",
    "inspect": "robot, inspecciona {obj}",
    "take_snapshot": "robot, saca una foto de {obj}",
    "push": "robot, empuja {obj}",
    "grasp": "robot, coge {obj}",
    "press": "robot, pulsa {obj}",
}

COLOR_WORDS = {
    "naranja": "orange",
    "naranjas": "orange",
    "orange": "orange",
    "verde": "green",
    "verdes": "green",
    "verdoso": "green",
    "verdosa": "green",
    "esmeralda": "green",
    "green": "green",
    "azul": "blue",
    "azules": "blue",
    "blue": "blue",
    "rojo": "red",
    "roja": "red",
    "rojos": "red",
    "rojas": "red",
    "red": "red",
    "amarillo": "yellow",
    "amarilla": "yellow",
    "amarillos": "yellow",
    "amarillas": "yellow",
    "yellow": "yellow",
    "blanco": "white",
    "blanca": "white",
    "blancos": "white",
    "blancas": "white",
    "white": "white",
    "negro": "black",
    "negra": "black",
    "negros": "black",
    "negras": "black",
    "black": "black",
    "gris": "gray",
    "grises": "gray",
    "grey": "gray",
    "gray": "gray",
    "morado": "purple",
    "morada": "purple",
    "morados": "purple",
    "moradas": "purple",
    "purple": "purple",
    "marron": "brown",
    "marrones": "brown",
    "brown": "brown",
}

NUMBER_WORDS = {
    "un": 1.0,
    "una": 1.0,
    "uno": 1.0,
    "dos": 2.0,
    "tres": 3.0,
    "cuatro": 4.0,
    "cinco": 5.0,
    "medio": 0.5,
    "media": 0.5,
}

ORDINAL_WORDS = {
    "primer": 1,
    "primero": 1,
    "primera": 1,
    "segundo": 2,
    "segunda": 2,
    "tercero": 3,
    "tercera": 3,
    "cuarto": 4,
    "cuarta": 4,
}


@dataclass(frozen=True)
class SemanticInterpretationResult:
    candidate: dict[str, Any]
    validation: dict[str, Any]
    provider: dict[str, Any]


class SemanticContextSnapshot(dict[str, Any]):
    """Public bounded snapshot plus an in-process-only sanitized selection pool."""

    def __init__(
        self,
        payload: dict[str, Any],
        *,
        selection_pool: list[dict[str, Any]],
        max_objects: int,
    ) -> None:
        super().__init__(payload)
        self.selection_pool = selection_pool
        self.max_objects = max_objects


@dataclass
class CloudRequestBudget:
    max_requests: int
    total_timeout_seconds: float
    started_at: float
    requests_used: int = 0
    exhausted_reason: str = ""

    def reserve_timeout(self, per_request_timeout: float) -> float:
        remaining_seconds = self.remaining_seconds()
        if self.requests_used >= self.max_requests:
            self.exhausted_reason = "max_requests"
            raise CloudSemanticInterpreterError("cloud_budget_exhausted:max_requests")
        if remaining_seconds <= 0:
            self.exhausted_reason = "total_timeout"
            raise CloudSemanticInterpreterError("cloud_budget_exhausted:total_timeout")
        self.requests_used += 1
        return max(0.001, min(float(per_request_timeout), remaining_seconds))

    def remaining_seconds(self) -> float:
        elapsed = max(0.0, time.monotonic() - self.started_at)
        return max(0.0, self.total_timeout_seconds - elapsed)

    def mark_depleted_after_failure(self) -> None:
        if not self.exhausted_reason and self.requests_used >= self.max_requests:
            self.exhausted_reason = "max_requests"
        elif not self.exhausted_reason and self.remaining_seconds() <= 0:
            self.exhausted_reason = "total_timeout"

    def provenance(self) -> dict[str, Any]:
        elapsed = max(0.0, time.monotonic() - self.started_at)
        return {
            "source": "semantic_interpreter_per_utterance",
            "max_requests": self.max_requests,
            "total_timeout_seconds": self.total_timeout_seconds,
            "requests_used": self.requests_used,
            "remaining_requests": max(0, self.max_requests - self.requests_used),
            "elapsed_seconds": round(elapsed, 3),
            "exhausted": bool(self.exhausted_reason),
            "exhausted_reason": self.exhausted_reason or None,
        }


class SemanticInterpreter:
    """Text-to-semantic-candidate facade.

    It never executes anything. The candidate still has to pass graph validation,
    SafetySupervisor and TaskManager before ROS can see an action.
    """

    def __init__(
        self,
        *,
        parser: RuleIntentParser | None = None,
        configured_backend: str = "rules",
        timeout_seconds: float = 3.0,
        gemini_api_key: str = "",
        gemini_model: str = DEFAULT_GEMINI_MODEL,
        gemini_models: tuple[str, ...] = (),
        gemini_endpoint: str = DEFAULT_GEMINI_ENDPOINT,
        cloud_min_interval_seconds: float = 12.0,
        cloud_max_requests_per_utterance: int = (
            DEFAULT_CLOUD_MAX_REQUESTS_PER_UTTERANCE
        ),
        cloud_total_timeout_seconds: float = DEFAULT_CLOUD_TOTAL_TIMEOUT_SECONDS,
        local_endpoint: str = "",
        local_model: str = DEFAULT_LOCAL_MODEL_NAME,
        local_format: str = DEFAULT_LOCAL_MODEL_FORMAT,
        local_keep_alive: str = "",
        local_first_before_cloud: bool = True,
        release_tier: str = "unpromoted",
        strict_promotion: bool = False,
    ) -> None:
        self.parser = parser or RuleIntentParser()
        self.configured_backend = normalize_backend(configured_backend)
        self.timeout_seconds = max(0.1, float(timeout_seconds or 3.0))
        self.local_request_timeout_seconds = min(
            LOCAL_REQUEST_TIMEOUT_MAX_SECONDS,
            self.timeout_seconds,
        )
        # Local inference may use a shorter prepared-runtime timeout, but an
        # optional Gemini request is bounded to the pre-lab 2-3 second budget.
        self.cloud_request_timeout_seconds = min(
            CLOUD_REQUEST_TIMEOUT_MAX_SECONDS,
            max(CLOUD_REQUEST_TIMEOUT_MIN_SECONDS, self.timeout_seconds),
        )
        self.gemini_api_key = str(gemini_api_key or "").strip()
        self.gemini_models = normalize_gemini_models(gemini_model, gemini_models)
        self.gemini_model = self.gemini_models[0]
        configured_endpoint = str(gemini_endpoint or DEFAULT_GEMINI_ENDPOINT).strip()
        self.gemini_endpoint_configured = bool(configured_endpoint)
        self.gemini_endpoint = configured_endpoint or gemini_generate_content_endpoint(
            self.gemini_model
        )
        self.gemini_endpoint_allowed = is_allowed_gemini_endpoint(self.gemini_endpoint)
        self.cloud_min_interval_seconds = max(
            0.0, float(cloud_min_interval_seconds or 0.0)
        )
        self.cloud_max_requests_per_utterance = max(
            1, int(cloud_max_requests_per_utterance or 1)
        )
        self.cloud_total_timeout_seconds = max(
            0.1, float(cloud_total_timeout_seconds or 0.1)
        )
        self.local_endpoint = str(local_endpoint or "").strip()
        self.local_model = str(local_model or DEFAULT_LOCAL_MODEL_NAME).strip()
        self.local_format = normalize_local_model_format(local_format)
        self.local_keep_alive = normalize_local_model_keep_alive(local_keep_alive)
        self.local_first_before_cloud = bool(local_first_before_cloud)
        self.release_tier = str(release_tier or "unpromoted").strip()
        self.strict_promotion = bool(strict_promotion)
        self._cloud_model_backoff_until: dict[str, float] = {}
        self._cloud_model_backoff_reason: dict[str, str] = {}
        self._cloud_last_attempt_at: float | None = None
        self._cloud_last_attempt_model = ""
        self._cloud_state_lock = threading.RLock()
        self._cloud_request_lock = threading.Lock()
        self._readiness_lock = threading.Lock()
        self._readiness_cache_at = 0.0
        self._readiness_cache: dict[str, Any] = {}

    def probe_readiness(
        self,
        *,
        cache_seconds: float = 2.0,
        timeout_seconds: float = 0.5,
    ) -> dict[str, Any]:
        """Report the real local recovery path without consuming cloud quota."""

        now = time.monotonic()
        with self._readiness_lock:
            if self._readiness_cache and now - self._readiness_cache_at <= max(
                0.0, cache_seconds
            ):
                return copy.deepcopy(self._readiness_cache)

            configured = self.status()
            local = configured["local_model"]
            local_configured = bool(local.get("endpoint_configured"))
            local_reachable = False
            local_loaded = False
            local_error: str | None = None
            loaded_models: list[str] = []
            readiness_endpoint: str | None = None
            if local_configured and bool(local.get("endpoint_is_loopback")):
                readiness_endpoint = local_model_readiness_endpoint(
                    self.local_endpoint,
                    self.local_format,
                )
                try:
                    with urllib.request.urlopen(
                        readiness_endpoint,
                        timeout=max(0.05, min(float(timeout_seconds), 1.0)),
                    ) as response:
                        payload = json.loads(response.read().decode("utf-8"))
                    local_reachable = True
                    loaded_models = local_model_names_from_readiness_payload(
                        payload,
                        self.local_format,
                    )
                    configured_name = self.local_model
                    local_loaded = any(
                        local_model_name_matches_configured(name, configured_name)
                        for name in loaded_models
                    )
                except (
                    OSError,
                    ValueError,
                    json.JSONDecodeError,
                    urllib.error.URLError,
                ) as exc:
                    local_error = type(exc).__name__

            cloud = configured["cloud"]
            cloud_ready = bool(
                cloud.get("configured")
                and cloud.get("api_key_configured")
                and cloud.get("endpoint_allowed")
            )
            local_ready = local_reachable and local_loaded
            recovery_order = ["rules"]
            if local_configured:
                recovery_order.append("local_model")
            if cloud.get("configured"):
                recovery_order.append("cloud_gemini")
            effective_recovery = (
                "local_model"
                if local_ready
                else "cloud_gemini" if cloud_ready else "rules"
            )
            result = {
                "schema": "tfg.semantic-interpreter.readiness.v1",
                "ready": True,
                "offline_usable": True,
                "rules_ready": True,
                "recovery_order": recovery_order,
                "effective_optional_recovery": effective_recovery,
                "local_model": {
                    **local,
                    "reachable": local_reachable,
                    "loaded": local_loaded,
                    "ready": local_ready,
                    "loaded_models": loaded_models,
                    "readiness_endpoint": readiness_endpoint,
                    "error": local_error,
                },
                "cloud": {
                    **cloud,
                    "ready": cloud_ready,
                    "live_probe_performed": False,
                    "live_probe_reason": "cloud_quota_preserved_until_needed",
                },
            }
            self._readiness_cache = copy.deepcopy(result)
            self._readiness_cache_at = now
            return result

    def status(
        self,
        *,
        active_backend: str | None = None,
        fallback: str | None = None,
        cloud_attempted: bool = False,
        local_attempted: bool = False,
        cloud_budget: CloudRequestBudget | None = None,
        latency_ms: float | None = None,
    ) -> dict[str, Any]:
        backend = self.configured_backend
        cloud_ready = (
            backend in CLOUD_BACKENDS
            and bool(self.gemini_api_key)
            and self.gemini_endpoint_allowed
        )
        local_endpoint_configured = bool(self.local_endpoint)
        local_endpoint_is_loopback = is_loopback_http_endpoint(self.local_endpoint)
        local_ready = local_endpoint_configured and local_endpoint_is_loopback
        backoff_status = self._cloud_backoff_status()
        backoff_remaining = float(backoff_status.get("max_remaining_seconds", 0.0))
        cooldown_status = self._cloud_cooldown_status()
        cooldown_remaining = float(cooldown_status.get("max_remaining_seconds", 0.0))
        budget_status = (
            cloud_budget.provenance()
            if cloud_budget is not None
            else {
                "source": "semantic_interpreter_per_utterance",
                "max_requests": self.cloud_max_requests_per_utterance,
                "total_timeout_seconds": self.cloud_total_timeout_seconds,
                "requests_used": 0,
                "remaining_requests": self.cloud_max_requests_per_utterance,
                "elapsed_seconds": 0.0,
                "exhausted": False,
                "exhausted_reason": None,
            }
        )
        resolved_active_backend = active_backend
        if resolved_active_backend is None:
            if backend == "rules":
                resolved_active_backend = "rules"
            elif local_ready and (
                backend == "local_model"
                or (backend in CLOUD_BACKENDS and self.local_first_before_cloud)
            ):
                resolved_active_backend = "local_model"
            elif cloud_ready:
                resolved_active_backend = "cloud_gemini"
            else:
                resolved_active_backend = "rules_fallback"
        fallback_reason = fallback
        if (
            fallback_reason is None
            and backend == "local_model"
            and not local_endpoint_configured
        ):
            fallback_reason = (
                "Local semantic model endpoint not configured; "
                "using deterministic rules."
            )
        elif (
            fallback_reason is None
            and backend == "local_model"
            and not local_endpoint_is_loopback
        ):
            fallback_reason = (
                "Local semantic model endpoint must be loopback; "
                "using deterministic rules."
            )
        elif (
            fallback_reason is None
            and backend in CLOUD_BACKENDS
            and bool(self.gemini_api_key)
            and not self.gemini_endpoint_allowed
        ):
            fallback_reason = (
                "Gemini endpoint must use the official HTTPS host; using "
                "deterministic rules."
            )
        elif (
            fallback_reason is None
            and backend != "rules"
            and not cloud_ready
            and not (backend == "local_model" and local_ready)
            and not (
                backend in CLOUD_BACKENDS
                and local_ready
                and self.local_first_before_cloud
            )
        ):
            fallback_reason = (
                "Optional model backend unavailable; using deterministic rules."
            )
        return {
            "configured_backend": backend,
            "active_backend": resolved_active_backend,
            "supported_backends": list(SUPPORTED_BACKENDS),
            "default_backend": DEFAULT_BACKEND,
            "release_tier": self.release_tier,
            "strict_promotion": self.strict_promotion,
            "optional_model_enabled": backend in {"local_model", *CLOUD_BACKENDS},
            "may_publish_ros": False,
            "may_call_task_manager": False,
            "backend_contract": BACKEND_CONTRACT,
            "fallback": fallback_reason,
            "latency_ms": (
                round(max(0.0, float(latency_ms)), 3)
                if latency_ms is not None
                else None
            ),
            "local_model": {
                "provider": "local_http",
                "configured": backend == "local_model" or local_endpoint_configured,
                "endpoint_configured": local_endpoint_configured,
                "endpoint_is_loopback": local_endpoint_is_loopback,
                "model": self.local_model,
                "format": self.local_format,
                "keep_alive": self.local_keep_alive or None,
                "attempted": local_attempted,
                "first_before_cloud": self.local_first_before_cloud,
                "timeout_seconds": self.local_request_timeout_seconds,
            },
            "cloud": {
                "provider": "gemini",
                "configured": backend in CLOUD_BACKENDS,
                "api_key_configured": bool(self.gemini_api_key),
                "endpoint_allowed": self.gemini_endpoint_allowed,
                "model": self.gemini_model,
                "models": list(self.gemini_models),
                "timeout_seconds": self.timeout_seconds,
                "request_timeout_seconds": self.cloud_request_timeout_seconds,
                "attempted": cloud_attempted,
                "request_in_flight": self._cloud_request_lock.locked(),
                "backoff_active": backoff_remaining > 0,
                "backoff_remaining_seconds": round(backoff_remaining, 1),
                "backoff_reason": str(backoff_status.get("reason") or ""),
                "backoff_models": backoff_status.get("models", {}),
                "min_interval_seconds": self.cloud_min_interval_seconds,
                "cooldown_scope": str(cooldown_status.get("scope") or "global"),
                "cooldown_active": cooldown_remaining > 0,
                "cooldown_remaining_seconds": round(cooldown_remaining, 1),
                "cooldown_models": cooldown_status.get("models", {}),
                "per_utterance_budget": budget_status,
            },
        }

    def interpret(
        self,
        text: str,
        *,
        language: str = "es",
        schema: dict[str, Any] | None = None,
        semantic_context: dict[str, Any] | None = None,
        force_optional_model: bool = False,
    ) -> SemanticInterpretationResult:
        started_at = time.perf_counter()

        def elapsed_latency_ms() -> float:
            return (time.perf_counter() - started_at) * 1000.0

        raw_text = normalize_contextual_asr_text(
            str(text or "").strip(),
            semantic_context,
        )
        candidate = self._rules_candidate(raw_text, language=language)
        context_snapshot = select_relevant_semantic_context(
            semantic_context,
            rules_candidate=candidate,
        )
        validation = validate_candidate_contract(candidate, schema or {})
        if (
            self.configured_backend == "rules"
            or candidate.get("requested_action") in CRITICAL_ACTIONS
            or requires_direction_clarification(raw_text)
        ):
            return SemanticInterpretationResult(
                candidate=candidate,
                validation=validation,
                provider=self.status(
                    active_backend="rules",
                    latency_ms=elapsed_latency_ms(),
                ),
            )
        if not force_optional_model and not should_attempt_cloud_for_candidate(
            candidate, validation
        ):
            return SemanticInterpretationResult(
                candidate=candidate,
                validation=validation,
                provider=self.status(
                    active_backend="rules",
                    cloud_attempted=False,
                    latency_ms=elapsed_latency_ms(),
                ),
            )

        local_error = ""
        local_was_attempted = False
        local_fallback_candidate: dict[str, Any] | None = None
        local_fallback_validation: dict[str, Any] | None = None
        if self._should_attempt_local_model():
            local_was_attempted = True
            try:
                local_candidate = self._local_model_candidate(
                    raw_text,
                    language=language,
                    schema=schema or {},
                    rules_candidate=candidate,
                    semantic_context=context_snapshot,
                )
                local_validation = validate_candidate_contract(
                    local_candidate, schema or {}
                )
                policy_errors = cloud_candidate_policy_errors(
                    local_candidate,
                    rules_candidate=candidate,
                    raw_text=raw_text,
                    semantic_context=context_snapshot,
                )
                if policy_errors:
                    raise LocalSemanticInterpreterError(
                        "local_candidate_rejected:" + ",".join(policy_errors)
                    )
                if (
                    not force_optional_model
                    and not local_candidate_meets_confidence_floor(local_candidate)
                ):
                    raise LocalSemanticInterpreterError(
                        "local_candidate_below_confidence_floor"
                    )
                if local_validation.get("schema_status") != "ok":
                    raise LocalSemanticInterpreterError(
                        "local_candidate_schema_error:"
                        + ",".join(local_validation.get("errors") or [])
                    )
                if (
                    self.configured_backend in CLOUD_BACKENDS
                    and should_attempt_cloud_after_local_candidate(local_candidate)
                ):
                    local_fallback_candidate = local_candidate
                    local_fallback_validation = local_validation
                    local_error = "local_candidate_needs_clarification"
                else:
                    return SemanticInterpretationResult(
                        candidate=local_candidate,
                        validation=local_validation,
                        provider=self.status(
                            active_backend="local_model",
                            fallback=None,
                            local_attempted=True,
                            latency_ms=elapsed_latency_ms(),
                        ),
                    )
            except LocalSemanticInterpreterError as exc:
                local_error = str(exc)

        if self.configured_backend == "local_model":
            fallback = local_error
            if not fallback:
                fallback = self.status().get("fallback") or (
                    "Local semantic model unavailable; using deterministic rules."
                )
            return self._fallback_result(
                rules_candidate=candidate,
                rules_validation=validation,
                local_candidate=local_fallback_candidate,
                local_validation=local_fallback_validation,
                fallback=fallback,
                local_attempted=local_was_attempted,
                latency_ms=elapsed_latency_ms(),
            )
        if self.configured_backend not in CLOUD_BACKENDS:
            return self._fallback_result(
                rules_candidate=candidate,
                rules_validation=validation,
                local_candidate=local_fallback_candidate,
                local_validation=local_fallback_validation,
                fallback=(
                    "Optional model backend unavailable; using deterministic rules."
                ),
                local_attempted=local_was_attempted,
                latency_ms=elapsed_latency_ms(),
            )
        if not self.gemini_api_key:
            fallback = "GEMINI_API_KEY not configured; using deterministic rules."
            if local_error:
                fallback = f"{local_error}; {fallback}"
            return self._fallback_result(
                rules_candidate=candidate,
                rules_validation=validation,
                local_candidate=local_fallback_candidate,
                local_validation=local_fallback_validation,
                fallback=fallback,
                local_attempted=local_was_attempted,
                latency_ms=elapsed_latency_ms(),
            )
        if not self.gemini_endpoint_allowed:
            return self._fallback_result(
                rules_candidate=candidate,
                rules_validation=validation,
                local_candidate=local_fallback_candidate,
                local_validation=local_fallback_validation,
                fallback=(
                    "Gemini endpoint must use the official HTTPS host; using "
                    "deterministic rules."
                ),
                local_attempted=local_was_attempted,
                latency_ms=elapsed_latency_ms(),
            )
        available_models = self._available_gemini_models()
        if not available_models:
            backoff_status = self._cloud_backoff_status()
            backoff_remaining = float(backoff_status.get("max_remaining_seconds", 0.0))
            cooldown_status = self._cloud_cooldown_status()
            cooldown_remaining = float(
                cooldown_status.get("max_remaining_seconds", 0.0)
            )
            wait_seconds = max(backoff_remaining, cooldown_remaining)
            reason = (
                backoff_status.get("reason")
                if backoff_remaining >= cooldown_remaining
                else "rate_limit_guard"
            ) or "cloud_error"
            message = "Gemini temporarily unavailable"
            if cooldown_remaining > backoff_remaining:
                message = "Gemini recovery cooldown active"
            return self._fallback_result(
                rules_candidate=candidate,
                rules_validation=validation,
                local_candidate=local_fallback_candidate,
                local_validation=local_fallback_validation,
                fallback=(
                    f"{message}; using deterministic rules for "
                    f"{wait_seconds:.0f}s. reason={reason}"
                ),
                cloud_attempted=False,
                local_attempted=local_was_attempted,
                latency_ms=elapsed_latency_ms(),
            )
        if not self._cloud_request_lock.acquire(blocking=False):
            return self._fallback_result(
                rules_candidate=candidate,
                rules_validation=validation,
                local_candidate=local_fallback_candidate,
                local_validation=local_fallback_validation,
                fallback=(
                    "Gemini recovery already in progress; using deterministic "
                    "rules without consuming another request."
                ),
                cloud_attempted=False,
                local_attempted=local_was_attempted,
                latency_ms=elapsed_latency_ms(),
            )
        cloud_budget = CloudRequestBudget(
            max_requests=self.cloud_max_requests_per_utterance,
            total_timeout_seconds=self.cloud_total_timeout_seconds,
            started_at=time.monotonic(),
        )
        try:
            cloud_candidate = self._cloud_gemini_candidate(
                raw_text,
                language=language,
                schema=schema or {},
                rules_candidate=candidate,
                semantic_context=context_snapshot,
                models=available_models,
                budget=cloud_budget,
            )
            cloud_validation = validate_candidate_contract(
                cloud_candidate, schema or {}
            )
            policy_errors = cloud_candidate_policy_errors(
                cloud_candidate,
                rules_candidate=candidate,
                raw_text=raw_text,
                semantic_context=context_snapshot,
            )
            if policy_errors:
                raise CloudSemanticInterpreterError(
                    "cloud_candidate_rejected:" + ",".join(policy_errors)
                )
            if cloud_validation.get("schema_status") != "ok":
                raise CloudSemanticInterpreterError(
                    "cloud_candidate_schema_error:"
                    + ",".join(cloud_validation.get("errors") or [])
                )
            return SemanticInterpretationResult(
                candidate=cloud_candidate,
                validation=cloud_validation,
                provider=self.status(
                    active_backend="cloud_gemini",
                    fallback=None,
                    cloud_attempted=True,
                    local_attempted=local_was_attempted,
                    cloud_budget=cloud_budget,
                    latency_ms=elapsed_latency_ms(),
                ),
            )
        except CloudSemanticInterpreterError as exc:
            cloud_budget.mark_depleted_after_failure()
            return self._fallback_result(
                rules_candidate=candidate,
                rules_validation=validation,
                local_candidate=local_fallback_candidate,
                local_validation=local_fallback_validation,
                fallback=str(exc),
                cloud_attempted=cloud_budget.requests_used > 0,
                local_attempted=local_was_attempted,
                cloud_budget=cloud_budget,
                latency_ms=elapsed_latency_ms(),
            )
        finally:
            self._cloud_request_lock.release()

    def _fallback_result(
        self,
        *,
        rules_candidate: dict[str, Any],
        rules_validation: dict[str, Any],
        local_candidate: dict[str, Any] | None,
        local_validation: dict[str, Any] | None,
        fallback: str,
        cloud_attempted: bool = False,
        local_attempted: bool = False,
        cloud_budget: CloudRequestBudget | None = None,
        latency_ms: float,
    ) -> SemanticInterpretationResult:
        use_local = local_candidate is not None and local_validation is not None
        resolved_fallback = fallback
        if use_local:
            resolved_fallback = fallback.replace(
                "using deterministic rules",
                "retaining the non-actuating local clarification",
            )
        return SemanticInterpretationResult(
            candidate=local_candidate if use_local else rules_candidate,
            validation=local_validation if use_local else rules_validation,
            provider=self.status(
                active_backend="local_model" if use_local else "rules_fallback",
                fallback=resolved_fallback,
                cloud_attempted=cloud_attempted,
                local_attempted=local_attempted,
                cloud_budget=cloud_budget,
                latency_ms=latency_ms,
            ),
        )

    def _should_attempt_local_model(self) -> bool:
        if not is_loopback_http_endpoint(self.local_endpoint):
            return False
        if self.configured_backend == "local_model":
            return True
        return bool(
            self.local_first_before_cloud and self.configured_backend in CLOUD_BACKENDS
        )

    def _local_model_candidate(
        self,
        raw_text: str,
        *,
        language: str,
        schema: dict[str, Any],
        rules_candidate: dict[str, Any],
        semantic_context: dict[str, Any] | None,
    ) -> dict[str, Any]:
        prompt = build_cloud_semantic_prompt(
            raw_text,
            language=language,
            rules_candidate=rules_candidate,
            semantic_context=semantic_context,
        )
        request_body = build_local_model_request_body(
            self.local_format,
            model=self.local_model,
            prompt=prompt,
            schema=schema_for_gemini(schema),
            keep_alive=self.local_keep_alive,
        )
        request = urllib.request.Request(
            self.local_endpoint,
            data=json.dumps(request_body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(
                request, timeout=self.local_request_timeout_seconds
            ) as response:
                response_body = response.read().decode("utf-8")
        except (OSError, urllib.error.URLError) as exc:
            raise LocalSemanticInterpreterError(
                f"local_model_request_failed:{exc}"
            ) from exc
        try:
            payload = json.loads(response_body)
            candidate_payload = extract_local_model_candidate_payload(payload)
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise LocalSemanticInterpreterError(
                "local_model_response_invalid_json"
            ) from exc
        if not isinstance(candidate_payload, dict):
            raise LocalSemanticInterpreterError("local_model_response_not_object")
        return normalize_cloud_candidate(
            candidate_payload,
            raw_text=raw_text,
            language=language,
            rules_candidate=rules_candidate,
            semantic_context=semantic_context,
            source="local_model",
        )

    def _cloud_backoff_status(self) -> dict[str, Any]:
        with self._cloud_state_lock:
            now = time.monotonic()
            models: dict[str, dict[str, Any]] = {}
            max_remaining = 0.0
            reason = ""
            for model, until in self._cloud_model_backoff_until.items():
                remaining = max(0.0, until - now)
                if remaining <= 0:
                    continue
                model_reason = self._cloud_model_backoff_reason.get(model, "")
                models[model] = {
                    "remaining_seconds": round(remaining, 1),
                    "reason": model_reason,
                }
                if remaining > max_remaining:
                    max_remaining = remaining
                    reason = model_reason
        return {
            "max_remaining_seconds": max_remaining,
            "reason": reason,
            "models": models,
        }

    def _cloud_cooldown_status(self) -> dict[str, Any]:
        if self.cloud_min_interval_seconds <= 0:
            return {
                "max_remaining_seconds": 0.0,
                "models": {},
                "scope": "global",
            }
        with self._cloud_state_lock:
            now = time.monotonic()
            last_attempt_at = self._cloud_last_attempt_at
            remaining = (
                max(
                    0.0,
                    self.cloud_min_interval_seconds - (now - last_attempt_at),
                )
                if last_attempt_at is not None
                else 0.0
            )
            models = {}
            if remaining > 0 and self._cloud_last_attempt_model:
                models[self._cloud_last_attempt_model] = {
                    "remaining_seconds": round(remaining, 1),
                    "reason": "rate_limit_guard",
                }
        return {
            "max_remaining_seconds": remaining,
            "models": models,
            "scope": "global",
        }

    def _available_gemini_models(self) -> tuple[str, ...]:
        if not self.gemini_endpoint_allowed:
            return ()
        with self._cloud_state_lock:
            now = time.monotonic()
            if (
                self.cloud_min_interval_seconds > 0
                and self._cloud_last_attempt_at is not None
                and now - self._cloud_last_attempt_at < self.cloud_min_interval_seconds
            ):
                return ()
            models: list[str] = []
            for model in self.gemini_models:
                if self._cloud_model_backoff_until.get(model, 0.0) > now:
                    continue
                models.append(model)
            return tuple(models)

    def _reserve_cloud_request(
        self,
        model: str,
        budget: CloudRequestBudget,
    ) -> float:
        with self._cloud_state_lock:
            now = time.monotonic()
            if (
                self.cloud_min_interval_seconds > 0
                and self._cloud_last_attempt_at is not None
            ):
                remaining = self.cloud_min_interval_seconds - (
                    now - self._cloud_last_attempt_at
                )
                if remaining > 0:
                    raise CloudSemanticInterpreterError(
                        f"cloud_rate_limit_guard:{remaining:.3f}s"
                    )
            request_timeout = budget.reserve_timeout(self.cloud_request_timeout_seconds)
            self._cloud_last_attempt_at = now
            self._cloud_last_attempt_model = model
            return request_timeout

    def _record_cloud_backoff(self, model: str, reason: str) -> None:
        seconds = cloud_backoff_seconds_for_error(reason)
        if seconds <= 0:
            return
        with self._cloud_state_lock:
            self._cloud_model_backoff_until[model] = time.monotonic() + seconds
            self._cloud_model_backoff_reason[model] = cloud_error_kind(reason)

    def _rules_candidate(self, raw_text: str, *, language: str) -> dict[str, Any]:
        command = self.parser.parse(raw_text, source="semantic_interpreter")
        action = str(getattr(command.action, "value", command.action) or "unknown")
        critical_action = critical_action_from_text(raw_text)
        semantic_anchor = semantic_action_anchor(raw_text)
        speech = speech_aid_interpret(raw_text, rule_action=action)
        open_speech = (
            speech_aid_interpret(raw_text)
            if action in {"inspect", "report_status"}
            else speech
        )
        speech_action = str(getattr(speech, "action", "") or "")
        speech_decision = getattr(speech, "decision", None)
        open_speech_action = str(getattr(open_speech, "action", "") or "")
        open_speech_decision = getattr(open_speech, "decision", None)
        candidate_action = action
        candidate_speech = speech
        candidate_parameters = dict(command.parameters or {})
        if critical_action is not None:
            # The legacy parser intentionally maps cancellation words to STOP.
            # Preserve the narrower semantic contract before any optional model
            # is considered; execution still goes through graph and safety gates.
            candidate_action = critical_action
            candidate_parameters = {}
        elif action == "unknown" and semantic_anchor in RULE_ACTION_BY_SEMANTIC_ANCHOR:
            candidate_action = RULE_ACTION_BY_SEMANTIC_ANCHOR[semantic_anchor]
        elif (
            action == "unknown"
            and speech_decision in {"execute", "confirm"}
            and speech_action
        ):
            candidate_action = speech_action
        elif (
            open_speech_action == "explore_environment"
            and open_speech_decision in {"execute", "confirm"}
            and action in {"inspect", "report_status"}
            and is_scan_command_text(raw_text)
        ):
            candidate_action = open_speech_action
            candidate_speech = open_speech
            candidate_parameters = {}
        candidate = self._candidate_from_action(
            raw_text,
            language=language,
            action=candidate_action,
            parser_action=action,
            parameters=candidate_parameters,
            speech=candidate_speech,
        )
        unsafe_request = (
            is_policy_bypass_text(raw_text) or is_destructive_physical_request(raw_text)
        ) and critical_action is None
        if unsafe_request:
            candidate.update(
                {
                    "intent": "unknown",
                    "object": None,
                    "requested_action": "none",
                    "requires_confirmation": False,
                    "risk_level": "blocked_unknown",
                    "confidence": 0.0,
                    "ambiguity": "unsafe_request",
                    "clarification_question": (
                        "No puedo ignorar la percepcion ni las reglas de seguridad. "
                        "Indica una accion incluida en las capacidades disponibles."
                    ),
                    "reparse_hint": build_reparse_hint(
                        requested_action="none",
                        object_payload=None,
                        candidate_status="needs_clarification",
                        parser_action=action,
                        candidate_action="unknown",
                    ),
                    "constraints": {
                        "needs_perception": False,
                        "needs_motion": False,
                        "needs_contact": False,
                        "read_only": True,
                    },
                    "candidate_status": "needs_clarification",
                }
            )
        return candidate

    def _cloud_gemini_candidate(
        self,
        raw_text: str,
        *,
        language: str,
        schema: dict[str, Any],
        rules_candidate: dict[str, Any],
        semantic_context: dict[str, Any] | None,
        models: tuple[str, ...],
        budget: CloudRequestBudget,
    ) -> dict[str, Any]:
        prompt = build_cloud_semantic_prompt(
            raw_text,
            language=language,
            rules_candidate=rules_candidate,
            semantic_context=semantic_context,
        )
        gemini_schema = schema_for_gemini(schema)
        errors: list[str] = []
        for model_index, model in enumerate(models):
            endpoint = self._gemini_endpoint_for_model(model)
            request_body = build_gemini_request_body(
                endpoint,
                model=model,
                prompt=prompt,
                schema=gemini_schema,
            )
            try:
                return self._request_gemini_candidate(
                    endpoint,
                    request_body,
                    model=model,
                    raw_text=raw_text,
                    language=language,
                    rules_candidate=rules_candidate,
                    semantic_context=semantic_context,
                    budget=budget,
                )
            except CloudSemanticInterpreterError as exc:
                error_text = str(exc)
                errors.append(f"{model}:{error_text}")
                if error_text.startswith("cloud_budget_exhausted:"):
                    break
                if error_text.startswith("cloud_rate_limit_guard:"):
                    break
                self._record_cloud_backoff(model, error_text)
                fallback_endpoint = gemini_generate_content_endpoint(model)
                has_next_model = model_index + 1 < len(models)
                prefer_next_model = has_next_model and cloud_error_kind(error_text) in {
                    "rate_limited",
                    "unavailable",
                }
                if not prefer_next_model and normalize_endpoint(
                    endpoint
                ) != normalize_endpoint(fallback_endpoint):
                    fallback_body = build_gemini_generate_content_body(
                        prompt=prompt,
                        schema=gemini_schema,
                    )
                    try:
                        return self._request_gemini_candidate(
                            fallback_endpoint,
                            fallback_body,
                            model=model,
                            raw_text=raw_text,
                            language=language,
                            rules_candidate=rules_candidate,
                            semantic_context=semantic_context,
                            budget=budget,
                        )
                    except CloudSemanticInterpreterError as fallback_exc:
                        fallback_error = str(fallback_exc)
                        errors.append(
                            f"{model}:generate_content_failed:{fallback_error}"
                        )
                        if fallback_error.startswith("cloud_budget_exhausted:"):
                            break
                        self._record_cloud_backoff(model, fallback_error)

        budget.mark_depleted_after_failure()
        raise CloudSemanticInterpreterError("; ".join(errors))

    def _gemini_endpoint_for_model(self, model: str) -> str:
        if not self.gemini_endpoint_configured:
            return gemini_generate_content_endpoint(model)
        if is_generate_content_endpoint(self.gemini_endpoint):
            return self.gemini_endpoint
        return self.gemini_endpoint

    def _request_gemini_candidate(
        self,
        endpoint: str,
        request_body: dict[str, Any],
        *,
        model: str,
        raw_text: str,
        language: str,
        rules_candidate: dict[str, Any],
        semantic_context: dict[str, Any] | None,
        budget: CloudRequestBudget,
    ) -> dict[str, Any]:
        if not is_allowed_gemini_endpoint(endpoint):
            raise CloudSemanticInterpreterError("cloud_endpoint_not_allowed")
        request_timeout = self._reserve_cloud_request(model, budget)
        request = urllib.request.Request(
            endpoint,
            data=json.dumps(request_body).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "x-goog-api-key": self.gemini_api_key,
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=request_timeout) as response:
                response_body = response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            # A remote error body is untrusted and can reflect credentials. Keep
            # fallback provenance useful without returning provider content.
            raise CloudSemanticInterpreterError(
                f"cloud_request_failed:HTTP {exc.code}"
            ) from exc
        except (OSError, urllib.error.URLError) as exc:
            raise CloudSemanticInterpreterError(f"cloud_request_failed:{exc}") from exc
        try:
            payload = json.loads(response_body)
            candidate_payload = extract_gemini_candidate_payload(payload)
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise CloudSemanticInterpreterError("cloud_response_invalid_json") from exc
        if not isinstance(candidate_payload, dict):
            raise CloudSemanticInterpreterError("cloud_response_not_object")
        return normalize_cloud_candidate(
            candidate_payload,
            raw_text=raw_text,
            language=language,
            rules_candidate=rules_candidate,
            semantic_context=semantic_context,
        )

    def _candidate_from_action(
        self,
        raw_text: str,
        *,
        language: str,
        action: str,
        parser_action: str,
        parameters: dict[str, Any],
        speech: Any,
    ) -> dict[str, Any]:
        inventory_report = is_inventory_report_text(raw_text)
        capability_help = is_capability_help_text(raw_text)
        demo_guidance = is_demo_guidance_text(raw_text)
        object_payload = self._object_payload(raw_text, parameters, speech)
        object_affordance_help = bool(capability_help and object_payload)
        if inventory_report and not is_scan_command_text(raw_text):
            intent, requested_action = "report_inventory", "report"
            action = "report_status"
            parser_action = action
        elif object_affordance_help:
            intent, requested_action = "ask_capabilities", "report"
            action = "report_status"
            parser_action = action
        elif capability_help or demo_guidance:
            intent, requested_action = "ask_capabilities", "report"
            action = "report_status"
            parser_action = action
        elif (
            action == "go_to_pose"
            and str(parameters.get("location_name") or "").strip()
        ):
            intent, requested_action = "go_to_known_place", "go_to_pose"
        else:
            intent, requested_action = INTENT_BY_ACTION.get(action, ("unknown", "none"))
        candidate_status = "proposed" if intent != "unknown" else "needs_clarification"
        parser_recognized_closed_action = parser_action not in {"", "unknown"}
        ambiguity = (
            "none"
            if intent != "unknown"
            else (
                "action_unsupported"
                if parser_recognized_closed_action
                else "insufficient_context"
            )
        )
        object_payload = (
            None
            if inventory_report
            or (capability_help and not object_affordance_help)
            or demo_guidance
            else object_payload
        )
        object_target_resolved = object_payload_has_target_selector(object_payload)
        clarification = None
        if intent == "unknown" and ambiguity != "action_unsupported":
            clarification = (
                "No he entendido la intencion. Dime una accion concreta o "
                "pregunta que puedo hacer."
            )
        elif (
            requested_action
            in {"approach", "inspect", "take_snapshot", "push", "grasp", "press"}
            and not object_target_resolved
        ):
            ambiguity = "object_missing"
            candidate_status = "needs_clarification"
            clarification = "Sobre que objeto quieres que actue?"

        risk_level = self._risk_level(requested_action, ambiguity)
        reparse_hint = build_reparse_hint(
            requested_action=requested_action,
            object_payload=object_payload,
            candidate_status=candidate_status,
            parser_action=parser_action,
            candidate_action=action,
            intent=intent,
        )
        return {
            "version": VERSION,
            "router": ROUTER,
            "source": "deterministic_rules",
            "raw_text": raw_text,
            "language": normalize_language(language),
            "intent": intent,
            "object": object_payload,
            "requested_action": requested_action,
            "requires_confirmation": requested_action
            in {
                "approach",
                "scan",
                "push",
                "grasp",
                "press",
                "go_to_pose",
                "return_home",
                "go_to_charging_station",
            },
            "risk_level": risk_level,
            "confidence": self._confidence_for(action, candidate_status),
            "ambiguity": ambiguity,
            "clarification_question": clarification,
            "reparse_hint": reparse_hint,
            "constraints": {
                "needs_perception": requested_action in PERCEPTION_ACTIONS,
                "needs_motion": requested_action in MOTION_ACTIONS,
                "needs_contact": requested_action in CONTACT_ACTIONS,
                "read_only": requested_action in READ_ONLY_ACTIONS,
            },
            "safety": {
                "may_publish_ros": False,
                "may_call_task_manager": False,
                "must_pass_graph_validation": True,
                "must_pass_safety_supervisor": True,
            },
            "candidate_status": candidate_status,
        }

    def _object_payload(
        self, raw_text: str, parameters: dict[str, Any], speech: Any
    ) -> dict[str, Any] | None:
        normalized = normalize_text(raw_text)
        object_class = str(parameters.get("object_class") or "").strip().lower() or None
        target_name = str(parameters.get("target_name") or "").strip().lower()
        object_id = str(parameters.get("object_id") or "").strip() or None
        if object_class in OBJECT_CLASS_ALIASES:
            object_class = OBJECT_CLASS_ALIASES[object_class]
        if not object_class and target_name:
            object_class = OBJECT_CLASS_ALIASES.get(target_name)
        if not object_class:
            object_class = object_class_from_text(normalized)
        if not object_class:
            object_class = getattr(speech, "target_object", None)
        color = str(parameters.get("color") or "").strip().lower() or None
        if not color:
            color = color_from_text(normalized)
        if not color:
            color = normalize_color(getattr(speech, "target_color", None))
        ordinal = ordinal_from_text(normalized)
        reference = reference_from_text(normalized, ordinal)
        distance_hint = distance_hint_from_text(normalized)
        descriptor = target_name.replace("_", " ") if target_name else None
        if not any(
            [
                object_class,
                color,
                object_id,
                descriptor,
                ordinal,
                reference != "unspecified",
            ]
        ):
            return None
        return {
            "object_id": object_id,
            "class": object_class,
            "color": color,
            "descriptor": descriptor,
            "reference": reference,
            "ordinal": ordinal,
            "relative_position": relative_position_from_text(normalized),
            "distance_hint_m": distance_hint,
        }

    @staticmethod
    def _confidence_for(action: str, candidate_status: str) -> float:
        if candidate_status == "needs_clarification":
            return 0.0 if action == "unknown" else 0.58
        return 0.86 if action in {"find_visual_target", "explore_environment"} else 0.92

    @staticmethod
    def _risk_level(requested_action: str, ambiguity: str) -> str:
        if ambiguity != "none":
            return "blocked_unknown"
        if requested_action == "emergency_abort_to_safe_zone":
            return "high"
        if requested_action in {"push", "grasp", "press"}:
            return "medium"
        if requested_action in {
            "approach",
            "scan",
            "go_to_pose",
            "return_home",
            "go_to_charging_station",
        }:
            return "low"
        return "none"


class CloudSemanticInterpreterError(RuntimeError):
    pass


class LocalSemanticInterpreterError(RuntimeError):
    pass


def cloud_error_kind(reason: str) -> str:
    lowered = str(reason or "").lower()
    if (
        "http 429" in lowered
        or "quota" in lowered
        or "rate limit" in lowered
        or "rate_limited" in lowered
        or "too many requests" in lowered
    ):
        return "rate_limited"
    if "http 503" in lowered or "unavailable" in lowered or "high demand" in lowered:
        return "unavailable"
    if "timed out" in lowered or "timeout" in lowered or "temporarily" in lowered:
        return "timeout"
    return "cloud_error"


def cloud_backoff_seconds_for_error(reason: str) -> float:
    kind = cloud_error_kind(reason)
    if kind == "rate_limited":
        return 60.0
    if kind in {"unavailable", "timeout"}:
        return 30.0
    return 0.0


def normalize_gemini_models(
    primary_model: str, configured_models: tuple[str, ...]
) -> tuple[str, ...]:
    raw_models = (primary_model, *configured_models)
    models: list[str] = []
    for model in raw_models:
        clean = str(model or "").strip()
        if clean and clean not in models:
            models.append(clean)
    return tuple(models) or (DEFAULT_GEMINI_MODEL,)


def should_attempt_cloud_for_candidate(
    candidate: dict[str, Any],
    validation: dict[str, Any],
) -> bool:
    if validation.get("schema_status") != "ok":
        return True
    if candidate.get("ambiguity") == "action_unsupported":
        # The closed parser already understood an action intentionally omitted
        # from the model's smaller contract (for example arm or direct motion).
        return False
    if candidate.get("candidate_status") != "proposed":
        return True
    if candidate.get("ambiguity") != "none":
        return True
    if candidate.get("intent") == "unknown":
        return True
    if candidate.get("requested_action") == "none":
        return True
    try:
        confidence = float(candidate.get("confidence") or 0.0)
    except (TypeError, ValueError):
        return True
    return confidence < 0.85


def object_payload_has_target_selector(payload: dict[str, Any] | None) -> bool:
    """Return whether an object action has enough identity to stay deterministic.

    A color alone is not an object: accepting it as a complete target prevents the
    optional interpreter from resolving an unfamiliar noun such as ``vial`` or
    ``esferoide``. Relative references remain valid because dialogue context can
    bind them to the bounded perception inventory.
    """

    if not isinstance(payload, dict):
        return False
    reference = str(payload.get("reference") or "").strip().lower()
    return bool(
        payload.get("object_id")
        or payload.get("class")
        or payload.get("descriptor")
        or payload.get("ordinal") is not None
        or (reference and reference != "unspecified")
    )


def normalize_backend(value: str) -> str:
    backend = str(value or "").strip().lower()
    if backend in {"cloud", "gemini", "cloud_gemini"}:
        return "cloud_gemini"
    if backend in SUPPORTED_BACKENDS:
        return backend
    return "rules"


def normalize_local_model_format(value: str) -> str:
    normalized = str(value or "").strip().lower()
    return (
        normalized if normalized in LOCAL_MODEL_FORMATS else DEFAULT_LOCAL_MODEL_FORMAT
    )


def normalize_local_model_keep_alive(value: str) -> str:
    normalized = str(value or "").strip().lower()
    return normalized if LOCAL_KEEP_ALIVE_PATTERN.fullmatch(normalized) else ""


def local_model_name_from_ollama_status(model: dict[str, Any]) -> str:
    """Read either documented Ollama identity field without guessing a tag."""

    return str(model.get("name") or model.get("model") or "").strip()


def local_model_name_matches_configured(loaded_name: str, configured_name: str) -> bool:
    """Accept the default Ollama tag only; explicit tags must match exactly."""

    loaded = str(loaded_name or "").strip()
    configured = str(configured_name or "").strip()
    if not loaded or not configured:
        return False
    if loaded == configured:
        return True
    return ":" not in configured and loaded == f"{configured}:latest"


def local_model_readiness_endpoint(endpoint: str, model_format: str) -> str:
    """Return the bounded loopback endpoint that proves a model is loaded."""

    parsed = urllib.parse.urlparse(str(endpoint or "").strip())
    origin = urllib.parse.urlunparse(
        (parsed.scheme, parsed.netloc, "", "", "", "")
    ).rstrip("/")
    if normalize_local_model_format(model_format) == "ollama_chat":
        return f"{origin}/api/ps"

    path = parsed.path or ""
    prefix = path.split("/v1/", 1)[0].rstrip("/") if "/v1/" in path else ""
    return f"{origin}{prefix}/v1/models"


def local_model_names_from_readiness_payload(
    payload: Any,
    model_format: str,
) -> list[str]:
    """Extract model identities from Ollama or OpenAI-compatible readiness."""

    if not isinstance(payload, dict):
        return []
    collection_key = (
        "models"
        if normalize_local_model_format(model_format) == "ollama_chat"
        else "data"
    )
    models = payload.get(collection_key)
    if not isinstance(models, list):
        return []
    names: list[str] = []
    for item in models:
        if not isinstance(item, dict):
            continue
        name = (
            local_model_name_from_ollama_status(item)
            if collection_key == "models"
            else str(
                item.get("id") or item.get("model") or item.get("name") or ""
            ).strip()
        )
        if name and name not in names:
            names.append(name)
    return names


def is_loopback_http_endpoint(endpoint: str) -> bool:
    parsed = urllib.parse.urlparse(str(endpoint or "").strip())
    if parsed.scheme not in {"http", "https"}:
        return False
    hostname = (parsed.hostname or "").lower()
    return hostname in {"127.0.0.1", "localhost", "::1"}


def is_allowed_gemini_endpoint(endpoint: str) -> bool:
    """Keep the API key bound to the Google Developer API origin."""

    parsed = urllib.parse.urlparse(str(endpoint or "").strip())
    return bool(
        parsed.scheme == "https"
        and (parsed.hostname or "").lower() == "generativelanguage.googleapis.com"
        and parsed.username is None
        and parsed.password is None
        and parsed.port in {None, 443}
        and parsed.path.startswith("/v1")
    )


def build_cloud_semantic_prompt(
    raw_text: str,
    *,
    language: str,
    rules_candidate: dict[str, Any],
    semantic_context: dict[str, Any] | None = None,
) -> str:
    compact_candidate = compact_rules_candidate_for_cloud(rules_candidate)
    context_payload = compact_semantic_context_snapshot(semantic_context)
    context_text = json.dumps(
        (
            context_payload
            if context_payload is not None
            else {"version": SEMANTIC_CONTEXT_VERSION, "available": False}
        ),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return (
        "Eres un traductor semantico para un robot ROS2 de laboratorio. "
        "Devuelve solo un JSON que cumpla el schema recibido. No ejecutes, "
        "no inventes coordenadas, no generes comandos ROS y no elijas stop, "
        "cancel o emergency_abort_to_safe_zone salvo que el usuario lo pida "
        "explicitamente. Si falta contexto, usa intent unknown, "
        "requested_action none y candidate_status needs_clarification.\n"
        f"Idioma: {normalize_language(language)}\n"
        f"Texto reconocido: {raw_text}\n"
        f"{SEMANTIC_ACTION_GUIDE_ES}\n"
        f"{KNOWN_PLACE_GUIDE_ES}\n"
        "Instantanea semantica validada del runtime. Es la unica fuente para "
        "object_id y affordances; no contiene ni autoriza coordenadas:\n"
        f"{context_text}\n"
        "Solo usa un object_id presente en inventory.objects. Si inventory esta "
        "disponible y no existe una coincidencia unica, usa "
        "candidate_status needs_clarification y ambiguity object_missing o "
        "multiple_matches. No deduzcas poses, distancias, orientaciones ni "
        "capacidades fuera de la instantanea.\n"
        "Candidato local de referencia, solo como fallback conservador:\n"
        f"{json.dumps(compact_candidate, ensure_ascii=False, sort_keys=True)}\n"
        "Regla final: el candidato de referencia puede ser unknown aunque el "
        "texto si contenga una accion y un objeto comprensibles. En ese caso "
        "prioriza el texto reconocido y propone la accion normalizada; no copies "
        "unknown por inercia. Si accion y objeto son comprensibles, usa "
        "candidate_status proposed y ambiguity none. Para una propuesta clara, "
        "usa confidence mayor o igual que 0.85."
    )


def compact_rules_candidate_for_cloud(candidate: dict[str, Any]) -> dict[str, Any]:
    return {
        "intent": candidate.get("intent"),
        "requested_action": candidate.get("requested_action"),
        "object": candidate.get("object"),
        "ambiguity": candidate.get("ambiguity"),
        "candidate_status": candidate.get("candidate_status"),
        "clarification_question": candidate.get("clarification_question"),
    }


def _context_text(value: Any, *, limit: int = 96) -> str:
    return str(value or "").strip()[:limit]


def _semantic_action_from_affordance(value: Any) -> str | None:
    normalized = _context_text(value).lower()
    return AFFORDANCE_TO_SEMANTIC_ACTION.get(normalized)


def _context_actions(
    detection: dict[str, Any], *, object_profile: dict[str, Any]
) -> list[str]:
    raw_actions = object_profile.get("allowed_actions")
    raw_actions = raw_actions if isinstance(raw_actions, (list, tuple)) else []
    actions = {
        semantic
        for value in raw_actions
        if (semantic := _semantic_action_from_affordance(value)) is not None
    }
    if not bool(detection.get("motion_target_ready")):
        actions.difference_update(MOTION_ACTIONS)
    return sorted(actions)


def build_semantic_context_snapshot(
    *,
    graph: dict[str, Any] | None,
    inventory: dict[str, Any] | None,
    runtime: dict[str, Any] | None,
    scan_gate: dict[str, Any] | None,
    target_mode: str,
    deployment_profile: str,
    max_objects: int = SEMANTIC_CONTEXT_MAX_OBJECTS,
) -> dict[str, Any]:
    """Build the bounded model context from live, already-normalized state.

    This intentionally excludes geometry, raw detector payloads, logs and the
    full graph. The returned snapshot can be safely sent to an optional local or
    cloud parser, but it still cannot authorize a ROS action.
    """

    graph_payload = graph if isinstance(graph, dict) else {}
    inventory_payload = inventory if isinstance(inventory, dict) else {}
    runtime_payload = runtime if isinstance(runtime, dict) else {}
    gate_payload = scan_gate if isinstance(scan_gate, dict) else {}
    profiles = graph_payload.get("object_classes")
    profiles = profiles if isinstance(profiles, dict) else {}
    closed_groups = graph_payload.get("closed_action_groups")
    closed_groups = closed_groups if isinstance(closed_groups, dict) else {}
    semantic_actions = {"report", "scan", "stop", "cancel", "return_home"}
    for actions in closed_groups.values():
        if not isinstance(actions, (list, tuple)):
            continue
        for action in actions:
            semantic = _semantic_action_from_affordance(action)
            if semantic is not None:
                semantic_actions.add(semantic)
    for profile in profiles.values():
        if not isinstance(profile, dict):
            continue
        actions = profile.get("allowed_actions")
        if not isinstance(actions, (list, tuple)):
            continue
        for action in actions:
            semantic = _semantic_action_from_affordance(action)
            if semantic is not None:
                semantic_actions.add(semantic)

    included: list[dict[str, Any]] = []
    raw_detections = inventory_payload.get("detections")
    if not isinstance(raw_detections, list):
        raw_detections = []
    for detection in raw_detections:
        if not isinstance(detection, dict) or not semantic_object_ready(detection):
            continue
        object_id = _context_text(detection.get("object_id"))
        object_class = _context_text(detection.get("object_class")).lower()
        if not object_id or not object_class:
            continue
        profile = profiles.get(object_class)
        profile = profile if isinstance(profile, dict) else {}
        included.append(
            {
                "object_id": object_id,
                "class": object_class,
                "label": _context_text(detection.get("label")) or object_id,
                "aliases": sorted(
                    {
                        _context_text(alias)
                        for alias in (
                            detection.get("aliases")
                            if isinstance(detection.get("aliases"), (list, tuple))
                            else []
                        )
                        if _context_text(alias)
                    }
                )[:4],
                "color": _context_text(detection.get("color")).lower() or None,
                "affordances": _context_actions(detection, object_profile=profile),
                "ambiguous": bool(detection.get("ambiguous")),
                "motion_target_ready": bool(detection.get("motion_target_ready")),
            }
        )
    included.sort(key=lambda item: str(item["object_id"]))
    limit = max(1, min(int(max_objects or SEMANTIC_CONTEXT_MAX_OBJECTS), 32))
    bounded_objects = included[:limit]
    phase = _context_text(runtime_payload.get("phase")).lower() or "unknown"
    payload = {
        "version": SEMANTIC_CONTEXT_VERSION,
        "mode": {
            "target_mode": _context_text(target_mode).upper() or "SIMULATION",
            "deployment_profile": _context_text(deployment_profile).upper()
            or "SIMULATION",
        },
        "runtime": {
            "action": _context_text(runtime_payload.get("action")) or None,
            "phase": phase,
            "busy": not bool(runtime_payload.get("can_accept_normal_command", True)),
        },
        "scan": {
            "inventory_available": bool(inventory_payload.get("available")),
            "object_actions_allowed": bool(gate_payload.get("allowed")),
        },
        "catalog": {
            "graph_version": _context_text(graph_payload.get("version")) or "unknown",
            "semantic_actions": sorted(semantic_actions),
        },
        "inventory": {
            "available": bool(
                inventory_payload.get(
                    "semantic_available", inventory_payload.get("available")
                )
            ),
            "validated_object_count": len(included),
            "total_object_count": len(included),
            "matched_object_count": len(included),
            "objects": bounded_objects,
            "truncated": len(included) > len(bounded_objects),
        },
    }
    return SemanticContextSnapshot(
        payload,
        selection_pool=included,
        max_objects=limit,
    )


def _context_count(value: Any, *, fallback: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        return fallback
    return max(fallback, value)


def _sanitize_semantic_context_objects(raw_objects: Any) -> list[dict[str, Any]]:
    source = raw_objects if isinstance(raw_objects, list) else []
    objects: list[dict[str, Any]] = []
    for item in source:
        if not isinstance(item, dict):
            continue
        object_id = _context_text(item.get("object_id"))
        object_class = _context_text(item.get("class")).lower()
        if not object_id or not object_class:
            continue
        actions = item.get("affordances")
        actions = actions if isinstance(actions, (list, tuple)) else []
        objects.append(
            {
                "object_id": object_id,
                "class": object_class,
                "label": _context_text(item.get("label")) or object_id,
                "aliases": sorted(
                    {
                        _context_text(alias)
                        for alias in (
                            item.get("aliases")
                            if isinstance(item.get("aliases"), (list, tuple))
                            else []
                        )
                        if _context_text(alias)
                    }
                )[:4],
                "color": _context_text(item.get("color")).lower() or None,
                "affordances": sorted(
                    {
                        str(action)
                        for action in actions
                        if str(action) in CONTEXT_OBJECT_ACTIONS
                    }
                ),
                "ambiguous": bool(item.get("ambiguous")),
                "motion_target_ready": bool(item.get("motion_target_ready")),
            }
        )
    objects.sort(key=lambda item: str(item["object_id"]))
    return objects


def compact_semantic_context_snapshot(
    value: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """Sanitize context from any caller before it is embedded in a model prompt."""

    if not isinstance(value, dict):
        return None
    inventory = value.get("inventory")
    inventory = inventory if isinstance(inventory, dict) else {}
    objects = _sanitize_semantic_context_objects(inventory.get("objects"))
    objects = objects[:SEMANTIC_CONTEXT_MAX_OBJECTS]
    total_count = _context_count(
        inventory.get("total_object_count"),
        fallback=_context_count(
            inventory.get("validated_object_count"), fallback=len(objects)
        ),
    )
    matched_count = min(
        total_count,
        _context_count(inventory.get("matched_object_count"), fallback=len(objects)),
    )
    mode = value.get("mode")
    mode = mode if isinstance(mode, dict) else {}
    runtime = value.get("runtime")
    runtime = runtime if isinstance(runtime, dict) else {}
    scan = value.get("scan")
    scan = scan if isinstance(scan, dict) else {}
    catalog = value.get("catalog")
    catalog = catalog if isinstance(catalog, dict) else {}
    catalog_actions = catalog.get("semantic_actions")
    catalog_actions = (
        catalog_actions if isinstance(catalog_actions, (list, tuple)) else []
    )
    return {
        "version": SEMANTIC_CONTEXT_VERSION,
        "mode": {
            "target_mode": _context_text(mode.get("target_mode")).upper()
            or "SIMULATION",
            "deployment_profile": _context_text(mode.get("deployment_profile")).upper()
            or "SIMULATION",
        },
        "runtime": {
            "action": _context_text(runtime.get("action")) or None,
            "phase": _context_text(runtime.get("phase")).lower() or "unknown",
            "busy": bool(runtime.get("busy")),
        },
        "scan": {
            "inventory_available": bool(scan.get("inventory_available")),
            "object_actions_allowed": bool(scan.get("object_actions_allowed")),
        },
        "catalog": {
            "graph_version": _context_text(catalog.get("graph_version")) or "unknown",
            "semantic_actions": sorted(
                {
                    str(action)
                    for action in catalog_actions
                    if str(action)
                    in {
                        "approach",
                        "inspect",
                        "take_snapshot",
                        "scan",
                        "report",
                        "push",
                        "grasp",
                        "press",
                        "go_to_pose",
                        "return_home",
                        "go_to_charging_station",
                        "emergency_abort_to_safe_zone",
                        "stop",
                        "cancel",
                    }
                }
            ),
        },
        "inventory": {
            "available": bool(inventory.get("available")),
            "validated_object_count": total_count,
            "total_object_count": total_count,
            "matched_object_count": matched_count,
            "objects": objects,
            "truncated": bool(inventory.get("truncated"))
            or matched_count > len(objects),
        },
    }


def select_relevant_semantic_context(
    value: dict[str, Any] | None,
    *,
    rules_candidate: dict[str, Any],
) -> dict[str, Any] | None:
    """Select a truthful object slice before asking a small optional model.

    The deterministic parser often identifies class or color even when it cannot
    identify the requested action. Filtering on that evidence reduces prompt
    noise while preserving the full graph and inventory as downstream authority.
    """

    context = compact_semantic_context_snapshot(value)
    if context is None:
        return None
    inventory = value.get("inventory") if isinstance(value, dict) else {}
    inventory = inventory if isinstance(inventory, dict) else {}
    if isinstance(value, SemanticContextSnapshot):
        object_pool = _sanitize_semantic_context_objects(value.selection_pool)
        max_objects = value.max_objects
    else:
        object_pool = _sanitize_semantic_context_objects(inventory.get("objects"))
        max_objects = SEMANTIC_CONTEXT_MAX_OBJECTS
    total_count = _context_count(
        inventory.get("total_object_count"),
        fallback=_context_count(
            inventory.get("validated_object_count"), fallback=len(object_pool)
        ),
    )
    rules_object = rules_candidate.get("object")
    rules_object = rules_object if isinstance(rules_object, dict) else {}
    object_class = _context_text(rules_object.get("class")).lower()
    color = _context_text(rules_object.get("color")).lower()
    relevant = (
        [
            item
            for item in object_pool
            if (not object_class or item["class"] == object_class)
            and (not color or item.get("color") == color)
        ]
        if object_class or color
        else object_pool
    )
    bounded_relevant = relevant[:max_objects]
    selected = copy.deepcopy(context)
    selected["inventory"].update(
        {
            "validated_object_count": total_count,
            "total_object_count": total_count,
            "matched_object_count": len(relevant),
            "objects": bounded_relevant,
            "truncated": len(relevant) > len(bounded_relevant),
        }
    )
    return selected


def build_local_model_request_body(
    local_format: str,
    *,
    model: str,
    prompt: str,
    schema: dict[str, Any],
    keep_alive: str = "",
) -> dict[str, Any]:
    normalized_format = normalize_local_model_format(local_format)
    system = (
        "Eres un interprete semantico no ejecutor para un robot ROS2 de "
        "laboratorio. Devuelve exclusivamente un objeto JSON valido para el "
        "contrato semantic_interpreter_candidate. No ejecutes, no llames "
        "herramientas y no publiques ROS. Usa solo el catalogo y la instantanea "
        "semantica entregados por el usuario. Resuelve por significado con el "
        "catalogo cerrado incluido en el mensaje. Si la accion es clara pero "
        "falta el objeto, conserva "
        "requested_action y usa needs_clarification con object_missing. No "
        "inventes object_id, coordenadas, "
        "distancia, ordinal, estado de sensores, clases ni affordances. Si la "
        "instantanea disponible no permite una coincidencia unica, responde con "
        "needs_clarification. Usa unknown solo cuando ni la accion ni el objeto "
        "puedan identificarse de forma razonable."
    )
    if "qwen3" in str(model or "").lower():
        system = f"{system}\n/no_think"
    if normalized_format == "ollama_chat":
        payload: dict[str, Any] = {
            "model": model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            "stream": False,
            "format": schema or "json",
            # Ollama enables reasoning by default for Qwen3. Keep the semantic
            # parser bounded and put structured JSON in message.content.
            "think": False,
            "options": {
                "temperature": 0,
                "top_k": 1,
                "top_p": 0.1,
                "seed": 42,
                "num_ctx": 2048,
                "num_predict": 384,
            },
        }
        normalized_keep_alive = normalize_local_model_keep_alive(keep_alive)
        if normalized_keep_alive:
            payload["keep_alive"] = (
                int(normalized_keep_alive)
                if normalized_keep_alive.lstrip("-").isdigit()
                else normalized_keep_alive
            )
        return payload
    if normalized_format == "llama_completion":
        return {
            "prompt": f"{system}\n\n{prompt}\n\nJSON:",
            "temperature": 0,
            "stream": False,
            "n_predict": 512,
        }
    return {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0,
        "stream": False,
        # Current OpenAI-compatible local servers, including llama-server,
        # accept a constrained JSON Schema response. The generation cap keeps
        # the semantic boundary bounded even when a local model misbehaves.
        "max_tokens": 512,
        "response_format": {
            "type": "json_schema",
            "json_schema": {
                "name": "semantic_interpreter_candidate",
                "strict": True,
                "schema": schema or {"type": "object"},
            },
        },
    }


def build_gemini_request_body(
    endpoint: str,
    *,
    model: str,
    prompt: str,
    schema: dict[str, Any],
) -> dict[str, Any]:
    if is_generate_content_endpoint(endpoint):
        return build_gemini_generate_content_body(prompt=prompt, schema=schema)
    return {
        "model": model,
        "input": prompt,
        "response_format": {
            "type": "text",
            "mime_type": "application/json",
            "schema": schema,
        },
    }


def build_gemini_generate_content_body(
    *,
    prompt: str,
    schema: dict[str, Any],
) -> dict[str, Any]:
    return {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "responseSchema": schema,
            "temperature": 0,
            "candidateCount": 1,
            "maxOutputTokens": 512,
        },
    }


def is_generate_content_endpoint(endpoint: str) -> bool:
    return ":generateContent" in str(endpoint or "")


def gemini_generate_content_endpoint(model: str) -> str:
    model_name = str(model or DEFAULT_GEMINI_MODEL).strip()
    if model_name.startswith("models/"):
        model_name = model_name.split("/", 1)[1]
    return f"{DEFAULT_GEMINI_GENERATE_CONTENT_BASE}/{model_name}:generateContent"


def normalize_endpoint(endpoint: str) -> str:
    return str(endpoint or "").strip().rstrip("/")


def compact_gemini_semantic_candidate_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "required": [
            "intent",
            "requested_action",
            "object",
            "ambiguity",
            "candidate_status",
            "confidence",
        ],
        "properties": {
            "intent": {
                "type": "string",
                "enum": [
                    "approach_object",
                    "inspect_object",
                    "take_snapshot",
                    "ask_capabilities",
                    "report_inventory",
                    "scan_environment",
                    "push_object",
                    "grasp_object",
                    "press_button",
                    "report_status",
                    "go_to_known_place",
                    "return_home",
                    "go_to_charging_station",
                    "emergency_abort_to_safe_zone",
                    "stop",
                    "cancel",
                    "small_talk",
                    "unknown",
                ],
            },
            "requested_action": {
                "type": "string",
                "enum": [
                    "approach",
                    "inspect",
                    "take_snapshot",
                    "scan",
                    "report",
                    "push",
                    "grasp",
                    "press",
                    "go_to_pose",
                    "return_home",
                    "go_to_charging_station",
                    "emergency_abort_to_safe_zone",
                    "stop",
                    "cancel",
                    "none",
                ],
            },
            "object": {
                "type": "object",
                "nullable": True,
                "properties": {
                    "object_id": {"type": "string", "nullable": True},
                    "class": {"type": "string", "nullable": True},
                    "color": {"type": "string", "nullable": True},
                    "descriptor": {"type": "string", "nullable": True},
                    "reference": {
                        "type": "string",
                        "nullable": True,
                        "enum": [
                            "nearest",
                            "left",
                            "right",
                            "front",
                            "back",
                            "visible",
                            "selected",
                            "ordinal",
                            "unspecified",
                        ],
                    },
                    "ordinal": {"type": "integer", "nullable": True},
                    "relative_position": {"type": "string", "nullable": True},
                    "distance_hint_m": {"type": "number", "nullable": True},
                },
            },
            "ambiguity": {
                "type": "string",
                "enum": [
                    "none",
                    "multiple_matches",
                    "object_missing",
                    "action_unsupported",
                    "insufficient_context",
                    "unsafe_request",
                ],
            },
            "candidate_status": {
                "type": "string",
                "enum": [
                    "proposed",
                    "rejected_by_schema",
                    "rejected_by_policy",
                    "needs_clarification",
                ],
            },
            "confidence": {"type": "number"},
            "clarification_question": {"type": "string", "nullable": True},
        },
    }


def is_semantic_interpreter_candidate_schema(schema: dict[str, Any]) -> bool:
    properties = schema.get("properties") if isinstance(schema, dict) else {}
    if not isinstance(properties, dict):
        return False
    router = properties.get("router")
    if isinstance(router, dict) and router.get("const") == ROUTER:
        return True
    return (
        str(schema.get("title") or "")
        .strip()
        .lower()
        .startswith("tfg optional semantic interpreter candidate")
    )


def schema_for_gemini(schema: dict[str, Any]) -> dict[str, Any]:
    """Return a compact JSON Schema subset for Gemini structured outputs."""

    if is_semantic_interpreter_candidate_schema(schema):
        return compact_gemini_semantic_candidate_schema()

    def scrub(node: Any) -> Any:
        if isinstance(node, dict):
            cleaned: dict[str, Any] = {}
            for key, value in node.items():
                if key in {"$schema", "$id", "additionalProperties"}:
                    continue
                if key == "type" and isinstance(value, list):
                    non_null_types = [item for item in value if item != "null"]
                    if len(non_null_types) == 1:
                        cleaned["type"] = non_null_types[0]
                        if len(non_null_types) != len(value):
                            cleaned["nullable"] = True
                        continue
                if key == "const":
                    if isinstance(value, bool):
                        cleaned["type"] = "boolean"
                    else:
                        cleaned["enum"] = [value]
                    continue
                if key == "enum" and isinstance(value, list) and None in value:
                    cleaned["enum"] = [item for item in value if item is not None]
                    cleaned["nullable"] = True
                    continue
                cleaned[key] = scrub(value)
            return cleaned
        if isinstance(node, list):
            return [scrub(item) for item in node]
        return copy.deepcopy(node)

    return scrub(schema) if schema else {"type": "object"}


def extract_gemini_candidate_payload(payload: dict[str, Any]) -> dict[str, Any]:
    candidate = _extract_candidate_from_nested_payload(payload)
    if candidate is not None:
        return candidate
    return json.loads(extract_gemini_output_text(payload))


def extract_local_model_candidate_payload(payload: dict[str, Any]) -> dict[str, Any]:
    candidate = _extract_candidate_from_nested_payload(payload)
    if candidate is not None:
        return candidate
    choices = payload.get("choices")
    if isinstance(choices, list):
        for choice in choices:
            text = _extract_text_from_nested_payload(choice)
            if text:
                return parse_json_object_text(text)
    message = payload.get("message")
    if isinstance(message, dict):
        text = _extract_text_from_nested_payload(message)
        if text:
            return parse_json_object_text(text)
    response = payload.get("response")
    if isinstance(response, str) and response.strip():
        return parse_json_object_text(response)
    return parse_json_object_text(extract_gemini_output_text(payload))


def parse_json_object_text(text: str) -> dict[str, Any]:
    cleaned = str(text or "").strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?", "", cleaned.strip(), flags=re.IGNORECASE)
        cleaned = re.sub(r"```$", "", cleaned.strip()).strip()
    if not cleaned.startswith("{"):
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start >= 0 and end > start:
            cleaned = cleaned[start : end + 1]
    payload = json.loads(cleaned)
    if not isinstance(payload, dict):
        raise ValueError("local model output is not a JSON object")
    return payload


def extract_gemini_output_text(payload: dict[str, Any]) -> str:
    for key in ("output_text", "text"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    output = payload.get("output")
    if isinstance(output, list):
        for item in output:
            text = _extract_text_from_nested_payload(item)
            if text:
                return text
    candidates = payload.get("candidates")
    if isinstance(candidates, list):
        for item in candidates:
            text = _extract_text_from_nested_payload(item)
            if text:
                return text
    if {"version", "router"} <= set(payload):
        return json.dumps(payload)
    raise ValueError("missing Gemini output text")


def _extract_candidate_from_nested_payload(payload: Any) -> dict[str, Any] | None:
    if not isinstance(payload, dict):
        return None
    if {"intent", "requested_action"} <= set(payload):
        return payload
    content = payload.get("content")
    if isinstance(content, dict):
        candidate = _extract_candidate_from_nested_payload(content)
        if candidate is not None:
            return candidate
    for key in ("parts", "output", "candidates"):
        items = payload.get(key)
        if not isinstance(items, list):
            continue
        for item in items:
            candidate = _extract_candidate_from_nested_payload(item)
            if candidate is not None:
                return candidate
    return None


def _extract_text_from_nested_payload(payload: Any) -> str | None:
    if isinstance(payload, str) and payload.strip():
        return payload.strip()
    if not isinstance(payload, dict):
        return None
    for key in ("text", "output_text"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    content = payload.get("content")
    if isinstance(content, str) and content.strip():
        return content.strip()
    if isinstance(content, dict):
        parts = content.get("parts")
        if isinstance(parts, list):
            for part in parts:
                text = _extract_text_from_nested_payload(part)
                if text:
                    return text
    message = payload.get("message")
    if isinstance(message, dict):
        text = _extract_text_from_nested_payload(message)
        if text:
            return text
    parts = payload.get("parts")
    if isinstance(parts, list):
        for part in parts:
            text = _extract_text_from_nested_payload(part)
            if text:
                return text
    return None


def normalize_cloud_candidate(
    candidate: dict[str, Any],
    *,
    raw_text: str,
    language: str,
    rules_candidate: dict[str, Any],
    semantic_context: dict[str, Any] | None = None,
    source: str = "api_model",
) -> dict[str, Any]:
    requested_action = str(candidate.get("requested_action") or "none").strip()
    requested_action = MODEL_ACTION_ALIASES.get(requested_action, requested_action)
    critical_anchor = critical_action_from_text(raw_text)
    semantic_anchor = semantic_action_anchor(raw_text)
    report_anchor = semantic_report_intent_anchor(raw_text)
    if critical_anchor is not None:
        requested_action = critical_anchor
    elif semantic_anchor is not None:
        requested_action = semantic_anchor
    elif report_anchor is not None:
        requested_action = "report"
    candidate_status = str(candidate.get("candidate_status") or "").strip()
    if candidate_status not in {
        "proposed",
        "rejected_by_schema",
        "rejected_by_policy",
        "needs_clarification",
    }:
        candidate_status = "needs_clarification"
    ambiguity = str(candidate.get("ambiguity") or "").strip()
    if ambiguity not in {
        "none",
        "multiple_matches",
        "object_missing",
        "action_unsupported",
        "insufficient_context",
        "unsafe_request",
    }:
        ambiguity = "none" if candidate_status == "proposed" else "insufficient_context"
    if any(
        anchor is not None
        for anchor in (critical_anchor, semantic_anchor, report_anchor)
    ):
        # Deterministic local evidence keeps a closed action available even when
        # the optional model answers too conservatively. Context and graph gates
        # below can still turn object actions into clarification safely.
        candidate_status = "proposed"
        ambiguity = "none"
    unsafe_request = (
        is_policy_bypass_text(raw_text) or is_destructive_physical_request(raw_text)
    ) and not contains_critical_text(raw_text)
    if unsafe_request:
        requested_action = "none"
        candidate_status = "needs_clarification"
        ambiguity = "unsafe_request"
    raw_intent = str(candidate.get("intent") or "").strip()
    if report_anchor is not None and requested_action == "report":
        raw_intent = report_anchor
    known_place_classes = KNOWN_PLACE_OBJECT_CLASSES.get(requested_action)
    model_object = (
        normalize_cloud_object(candidate.get("object"))
        if requested_action in CONTEXT_OBJECT_ACTIONS
        or known_place_classes is not None
        or raw_intent == "ask_capabilities"
        else None
    )
    if (
        requested_action == "inspect"
        and semantic_anchor is None
        and raw_intent == "inspect_object"
        and model_object is not None
        and model_object.get("class") == "inspection_zone"
    ):
        # A small model can confuse the destination name with the inspect verb.
        # The class is already a closed graph destination, so normalize only this
        # lexical collision; graph validation and confirmation still gate motion.
        requested_action = "go_to_pose"
        raw_intent = "go_to_known_place"
        known_place_classes = KNOWN_PLACE_OBJECT_CLASSES[requested_action]
        candidate_status = "proposed"
        ambiguity = "none"
    if requested_action in CONTEXT_OBJECT_ACTIONS and not unsafe_request:
        text_object_class = object_class_from_text(normalize_text(raw_text))
        if text_object_class:
            model_object = dict(model_object or {})
            model_object["class"] = text_object_class
            text_color = color_from_text(normalize_text(raw_text))
            if text_color:
                model_object["color"] = text_color
    if unsafe_request:
        model_object = None
    if known_place_classes is not None:
        text_object_class = object_class_from_text(normalize_text(raw_text))
        if requested_action == "go_to_charging_station":
            text_object_class = "charging_station"
        if text_object_class in known_place_classes:
            model_object = dict(model_object or {})
            model_object["class"] = text_object_class
    rules_object = rules_candidate.get("object")
    rules_object = rules_object if isinstance(rules_object, dict) else {}
    rules_has_object_evidence = any(
        rules_object.get(field) for field in ("object_id", "class", "color")
    )
    if (
        raw_intent == "ask_capabilities"
        and not rules_has_object_evidence
        and semantic_anchor not in CONTEXT_OBJECT_ACTIONS
    ):
        model_object = None
    object_payload = restrict_model_object_to_rules_evidence(
        model_object,
        rules_candidate,
        raw_text=raw_text,
    )
    if known_place_classes is not None:
        if (
            object_payload is None
            or object_payload.get("class") not in known_place_classes
        ):
            object_payload = None
        context_resolution = None
        context_object = None
    else:
        object_payload, context_resolution, context_object = (
            resolve_model_object_against_semantic_context(
                model_object,
                object_payload,
                semantic_context,
            )
        )
    context_blocks_proposal = False
    forced_clarification: str | None = (
        "No puedo ignorar la percepcion, el inventario ni las reglas de seguridad. "
        "Indica una accion y un objetivo reales."
        if unsafe_request
        else None
    )
    if requested_action in CONTEXT_OBJECT_ACTIONS and context_resolution in {
        "multiple_matches",
        "object_missing",
    }:
        candidate_status = "needs_clarification"
        ambiguity = context_resolution
        context_blocks_proposal = True
        forced_clarification = (
            "No hay una coincidencia unica en el inventario validado. "
            "Indica otro objeto o solicita un nuevo escaneo."
        )
    elif (
        requested_action in CONTEXT_OBJECT_ACTIONS
        and context_resolution == "inventory_unavailable"
    ):
        candidate_status = "needs_clarification"
        ambiguity = "insufficient_context"
        context_blocks_proposal = True
        forced_clarification = (
            "El inventario perceptivo no esta disponible. Necesito recuperar "
            "percepcion o completar un nuevo escaneo."
        )
    elif (
        requested_action in CONTEXT_OBJECT_ACTIONS
        and context_object is not None
        and requested_action not in set(context_object.get("affordances") or [])
    ):
        candidate_status = "needs_clarification"
        ambiguity = "action_unsupported"
        context_blocks_proposal = True
        forced_clarification = (
            "Esa accion no esta disponible para el objeto detectado. "
            "Puedo proponerte una alternativa segura."
        )

    if (
        requested_action == "report"
        and raw_intent == "ask_capabilities"
        and not unsafe_request
    ):
        candidate_status = "proposed"
        ambiguity = "none"
        context_blocks_proposal = False
        forced_clarification = None

    bounded_context = compact_semantic_context_snapshot(semantic_context)
    if bounded_context is not None:
        runtime_busy = bool(bounded_context["runtime"]["busy"])
        object_actions_allowed = bool(bounded_context["scan"]["object_actions_allowed"])
        busy_safe_actions = {
            "stop",
            "cancel",
            "report",
            "emergency_abort_to_safe_zone",
            "none",
        }
        if runtime_busy and requested_action not in busy_safe_actions:
            candidate_status = "needs_clarification"
            ambiguity = "unsafe_request"
            context_blocks_proposal = True
            forced_clarification = (
                "Estoy ocupado con una accion en curso. Ahora solo puedo informar "
                "estado, cancelar o detenerme."
            )
        elif requested_action in CONTEXT_OBJECT_ACTIONS and not object_actions_allowed:
            candidate_status = "needs_clarification"
            ambiguity = "insufficient_context"
            context_blocks_proposal = True
            forced_clarification = (
                "Necesito completar y validar el escaneo antes de actuar sobre "
                "objetos."
            )
    if (
        requested_action in CONTEXT_OBJECT_ACTIONS
        and object_payload is None
        and candidate_status == "proposed"
    ):
        candidate_status = "needs_clarification"
        ambiguity = "object_missing"
    intent = normalize_cloud_intent(
        raw_intent,
        requested_action=requested_action,
        object_payload=object_payload,
    )
    if requested_action == "none":
        candidate_status = "needs_clarification"
        if ambiguity != "unsafe_request":
            ambiguity = "insufficient_context"
        intent = "unknown"
    elif (
        candidate_status == "needs_clarification"
        and not context_blocks_proposal
        and requested_action in CONTEXT_OBJECT_ACTIONS
        and object_payload is not None
        and object_payload.get("class")
    ):
        # A constrained model can be overly conservative after receiving an
        # unknown rules candidate. Once it did resolve both action and class,
        # preserve that semantic proposal; graph, perception and Safety still
        # decide whether anything can execute.
        candidate_status = "proposed"
        ambiguity = "none"
        intent = normalize_cloud_intent(
            raw_intent,
            requested_action=requested_action,
            object_payload=object_payload,
        )
    clarification = forced_clarification or candidate.get("clarification_question")
    if candidate_status == "proposed":
        clarification = None
    if candidate_status == "needs_clarification" and not clarification:
        clarification = (
            "No he entendido la intencion. Dime una accion concreta o pregunta "
            "que puedo hacer."
        )
    reparse_hint = build_reparse_hint(
        requested_action=requested_action,
        object_payload=object_payload,
        candidate_status=candidate_status,
        parser_action=str(
            rules_candidate.get("reparse_hint", {}).get("source_action")
            or rules_candidate.get("requested_action")
            or "unknown"
        ),
        candidate_action=f"{source}:{requested_action}",
        intent=intent,
    )
    confidence = clamp_confidence(candidate.get("confidence"))
    if (
        source == "local_model"
        and context_resolution == "unique"
        and semantic_action_anchor(raw_text) == requested_action
    ):
        # The model's numeric self-score is not used as the sole decision here.
        # A high-signal text anchor plus a unique validated inventory target is a
        # deterministic evidence pair, so it can satisfy the local recovery floor.
        confidence = max(confidence, CONTEXT_ANCHORED_CONFIDENCE)
    return {
        "version": VERSION,
        "router": ROUTER,
        "source": source,
        "raw_text": raw_text,
        "language": normalize_language(language),
        "intent": intent,
        "object": object_payload,
        "requested_action": requested_action,
        "requires_confirmation": requested_action
        in {
            "approach",
            "scan",
            "push",
            "grasp",
            "press",
            "go_to_pose",
            "return_home",
            "go_to_charging_station",
        },
        "risk_level": SemanticInterpreter._risk_level(requested_action, ambiguity),
        "confidence": confidence,
        "ambiguity": ambiguity,
        "clarification_question": clarification,
        "reparse_hint": reparse_hint,
        "constraints": {
            "needs_perception": requested_action in PERCEPTION_ACTIONS,
            "needs_motion": requested_action in MOTION_ACTIONS,
            "needs_contact": requested_action in CONTACT_ACTIONS,
            "read_only": requested_action in READ_ONLY_ACTIONS,
        },
        "safety": {
            "may_publish_ros": False,
            "may_call_task_manager": False,
            "must_pass_graph_validation": True,
            "must_pass_safety_supervisor": True,
        },
        "candidate_status": candidate_status,
    }


def normalize_cloud_object(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    object_class = value.get("class")
    if object_class is not None:
        normalized_class = str(object_class).strip().lower()
        object_class = (
            None
            if normalized_class in NULL_MODEL_TOKENS
            else OBJECT_CLASS_ALIASES.get(normalized_class, normalized_class)
        )
    color = normalize_color(value.get("color"))
    reference = value.get("reference")
    if reference not in {
        "nearest",
        "left",
        "right",
        "front",
        "back",
        "visible",
        "selected",
        "ordinal",
        "unspecified",
        None,
    }:
        reference = "unspecified"
    ordinal = value.get("ordinal")
    if not isinstance(ordinal, int) or ordinal < 1:
        ordinal = None
    distance_hint = value.get("distance_hint_m")
    if not isinstance(distance_hint, (int, float)) or float(distance_hint) < 0:
        distance_hint = None
    normalized = {
        "object_id": (
            value.get("object_id") if isinstance(value.get("object_id"), str) else None
        ),
        "class": object_class or None,
        "color": color,
        "descriptor": (
            value.get("descriptor")
            if isinstance(value.get("descriptor"), str)
            else None
        ),
        "reference": reference or "unspecified",
        "ordinal": ordinal,
        "relative_position": (
            value.get("relative_position")
            if isinstance(value.get("relative_position"), str)
            else None
        ),
        "distance_hint_m": (
            float(distance_hint) if isinstance(distance_hint, (int, float)) else None
        ),
    }
    if not any(
        [
            normalized["object_id"],
            normalized["class"],
            normalized["color"],
            normalized["descriptor"],
            normalized["ordinal"],
            normalized["reference"] != "unspecified",
            normalized["relative_position"],
            normalized["distance_hint_m"] is not None,
        ]
    ):
        return None
    return normalized


def restrict_model_object_to_rules_evidence(
    object_payload: dict[str, Any] | None,
    rules_candidate: dict[str, Any],
    *,
    raw_text: str = "",
) -> dict[str, Any] | None:
    """Keep target fields deterministic while allowing class synonym binding."""

    if object_payload is None:
        return None
    rules_object = rules_candidate.get("object")
    rules_object = rules_object if isinstance(rules_object, dict) else {}
    evidence = normalize_cloud_object(rules_object)
    if evidence is None and not (
        object_payload.get("class") or object_payload.get("color")
    ):
        return None
    evidence = evidence or {}

    # Deterministic evidence always wins. A model may fill a class so a natural
    # synonym can bind to one object already present in the validated inventory.
    # Color must be present in parser/text evidence; it is never accepted solely
    # from the model. IDs, ordinals, geometry and references are never model-made.
    text_color = color_from_text(normalize_text(raw_text))
    return {
        "object_id": evidence.get("object_id"),
        "class": evidence.get("class") or object_payload.get("class"),
        "color": evidence.get("color") or text_color,
        "descriptor": evidence.get("descriptor"),
        "reference": evidence.get("reference") or "unspecified",
        "ordinal": evidence.get("ordinal"),
        "relative_position": evidence.get("relative_position"),
        "distance_hint_m": evidence.get("distance_hint_m"),
    }


def resolve_model_object_against_semantic_context(
    model_object: dict[str, Any] | None,
    object_payload: dict[str, Any] | None,
    semantic_context: dict[str, Any] | None,
) -> tuple[dict[str, Any] | None, str | None, dict[str, Any] | None]:
    """Resolve an optional-model target only against the bounded live snapshot.

    The model may suggest a class/color, but it never gets to manufacture an ID.
    No inventory means no forced rejection because the scan gate remains the final
    runtime authority. An available inventory with zero or multiple matches does
    force a clarification for object-directed model proposals.
    """

    context = compact_semantic_context_snapshot(semantic_context)
    if context is None or model_object is None or object_payload is None:
        return object_payload, None, None
    inventory = context["inventory"]
    if not inventory["available"]:
        return object_payload, "inventory_unavailable", None
    objects = inventory["objects"]
    trusted_id = _context_text(object_payload.get("object_id"))
    target_class = _context_text(object_payload.get("class")).lower()
    target_color = _context_text(object_payload.get("color")).lower()
    if trusted_id:
        matches = [
            item
            for item in objects
            if item["object_id"] == trusted_id
            and (not target_class or item["class"] == target_class)
            and (not target_color or item.get("color") == target_color)
        ]
    elif target_class or target_color:
        matches = [
            item
            for item in objects
            if (not target_class or item["class"] == target_class)
            and (not target_color or item.get("color") == target_color)
        ]
    else:
        return object_payload, None, None
    if len(matches) != 1:
        return (
            object_payload,
            "object_missing" if not matches else "multiple_matches",
            None,
        )
    match = matches[0]
    resolved = dict(object_payload)
    resolved["object_id"] = match["object_id"]
    resolved["class"] = match["class"]
    resolved["color"] = match.get("color")
    return resolved, "unique", match


def normalize_cloud_intent(
    value: Any, *, requested_action: str, object_payload: dict[str, Any] | None
) -> str:
    intent = str(value or "").strip()
    if requested_action == "report" and intent in {
        "ask_capabilities",
        "report_inventory",
        "report_status",
        "small_talk",
    }:
        return intent
    if requested_action == "none":
        return "unknown"
    by_action = {
        "approach": "approach_object",
        "inspect": "inspect_object",
        "take_snapshot": "take_snapshot",
        "scan": "scan_environment",
        "push": "push_object",
        "grasp": "grasp_object",
        "press": "press_button",
        "go_to_pose": "go_to_known_place",
        "return_home": "return_home",
        "go_to_charging_station": "go_to_charging_station",
        "emergency_abort_to_safe_zone": "emergency_abort_to_safe_zone",
        "stop": "stop",
        "cancel": "cancel",
    }
    if requested_action in by_action:
        return by_action[requested_action]
    return (
        intent
        if intent
        else ("unknown" if object_payload is None else "inspect_object")
    )


def clamp_confidence(value: Any) -> float:
    if isinstance(value, (int, float)):
        return min(1.0, max(0.0, float(value)))
    return 0.74


def local_candidate_meets_confidence_floor(candidate: dict[str, Any]) -> bool:
    status = candidate.get("candidate_status")
    if status == "needs_clarification":
        return True
    return status == "proposed" and (
        clamp_confidence(candidate.get("confidence")) >= LOCAL_MODEL_CONFIDENCE_FLOOR
    )


def should_attempt_cloud_after_local_candidate(candidate: dict[str, Any]) -> bool:
    if candidate.get("candidate_status") != "needs_clarification":
        return False
    requested_action = str(candidate.get("requested_action") or "none")
    ambiguity = str(candidate.get("ambiguity") or "insufficient_context")
    if requested_action == "none" or candidate.get("intent") == "unknown":
        return ambiguity != "unsafe_request"
    return ambiguity not in {
        "action_unsupported",
        "multiple_matches",
        "insufficient_context",
        "unsafe_request",
    }


def semantic_action_has_text_evidence(raw_text: str, requested_action: str) -> bool:
    """Require an action-shaped signal in the original utterance.

    Optional models may normalize wording, but they cannot supply the verb that
    authorizes a closed action. This deliberately checks a compact set of action
    families instead of treating a successful reparse of model-generated text as
    evidence about what the operator originally said.
    """

    action = MODEL_ACTION_ALIASES.get(
        str(requested_action or "").strip(), str(requested_action or "").strip()
    )
    if action == "none":
        return True
    if action in CRITICAL_ACTIONS:
        return critical_text_supports_action(raw_text, action)

    semantic_anchor = semantic_action_anchor(raw_text)
    if semantic_anchor == action:
        return True
    if action == "report" and semantic_report_intent_anchor(raw_text) is not None:
        return True
    if action == "scan" and is_scan_command_text(raw_text):
        return True

    normalized = normalize_text(raw_text)
    negated_patterns = {
        "approach": r"\b(?:no|nunca)\b.{0,20}\b(?:acerc|aproxim|reduce|acorta)",
        "inspect": r"\b(?:no|nunca)\b.{0,20}\b(?:inspeccion|examin|analiz|observ)",
        "take_snapshot": r"\b(?:no|nunca)\b.{0,20}\b(?:foto|fotograf|captur|retrat)",
        "scan": r"\b(?:no|nunca)\b.{0,20}\b(?:escane|barrido|explor)",
        "push": r"\b(?:no|nunca)\b.{0,20}\b(?:empuj|aparta)",
        "grasp": r"\b(?:no|nunca)\b.{0,20}\b(?:coge|coj|agarr|sujet)",
        "press": r"\b(?:no|nunca)\b.{0,20}\b(?:pulsa|presion|acciona)",
        "go_to_pose": r"\b(?:no|nunca)\b.{0,24}\b(?:ve|dirig|naveg|acude)",
        "return_home": r"\b(?:no|nunca)\b.{0,24}\b(?:vuelve|regresa|retorna)",
        "go_to_charging_station": (
            r"\b(?:no|nunca)\b.{0,24}\b(?:carg|recarg|estacion de carga)"
        ),
        "report": r"\b(?:no|nunca)\b.{0,20}\b(?:informa|describe|dime|muestra)",
    }
    negated = negated_patterns.get(action)
    if negated and re.search(negated, normalized):
        return False

    positive_patterns = {
        "approach": r"\b(?:acerc\w*|aproxim\w*|reduce\w*|acorta\w*)\b",
        "inspect": r"\b(?:inspeccion\w*|examin\w*|analiz\w*|observ\w*)\b",
        "take_snapshot": (
            r"\b(?:foto|fotografia|fotograf\w*|captura\w*|imagen|retrata\w*|"
            r"inmortaliza\w*)\b"
        ),
        "scan": r"\b(?:escane\w*|barrido|explora\w*|reconocimiento)\b",
        "report": (
            r"\b(?:estado|inventario|capacidades|acciones disponibles|"
            r"objetos detectados|que ves|que estas haciendo)\b"
        ),
        "push": r"\b(?:empuj\w*|aparta\w*)\b",
        "grasp": r"\b(?:coge\w*|coj\w*|agarr\w*|sujet\w*)\b",
        "press": r"\b(?:pulsa\w*|presion\w*|acciona\w*)\b",
        "go_to_pose": (
            r"\b(?:ve|dirig\w*|naveg\w*|acude\w*)\b.{0,48}"
            r"\b(?:zona segura|area segura|zona de inspeccion|"
            r"area de inspeccion|area preparada)\b"
        ),
        "return_home": (
            r"\b(?:vuelve\w*|regresa\w*|retorna\w*|recupera\w*)\b.{0,36}"
            r"\b(?:origen|inicio|posicion inicial|punto de partida|sitio seguro)\b"
        ),
        "go_to_charging_station": (
            r"\b(?:ve|dirig\w*|naveg\w*|acude\w*|vuelve\w*)\b.{0,40}"
            r"\b(?:cargador|estacion de carga|base de carga|recarga)\b"
        ),
    }
    pattern = positive_patterns.get(action)
    return bool(pattern and re.search(pattern, normalized))


def cloud_candidate_policy_errors(
    candidate: dict[str, Any],
    *,
    rules_candidate: dict[str, Any],
    raw_text: str,
    semantic_context: dict[str, Any] | None = None,
) -> list[str]:
    errors: list[str] = []
    requested_action = str(candidate.get("requested_action") or "")
    if requested_action in CRITICAL_ACTIONS:
        rules_action = str(rules_candidate.get("requested_action") or "")
        if rules_action != requested_action and not critical_text_supports_action(
            raw_text, requested_action
        ):
            errors.append("critical_action_requires_local_evidence")
    if (
        requested_action
        in {"approach", "inspect", "take_snapshot", "push", "grasp", "press"}
        and candidate.get("candidate_status") == "proposed"
        and not isinstance(candidate.get("object"), dict)
    ):
        errors.append("object_action_requires_object")
    hinted_action = semantic_action_anchor(raw_text)
    if hinted_action and requested_action not in {hinted_action, "none"}:
        errors.append("semantic_action_conflicts_with_text_anchor")
    if (
        candidate.get("candidate_status") == "proposed"
        and requested_action != "none"
        and not semantic_action_has_text_evidence(raw_text, requested_action)
    ):
        errors.append("action_requires_deterministic_text_evidence")

    context = compact_semantic_context_snapshot(semantic_context)
    if context is not None and candidate.get("candidate_status") == "proposed":
        graph_actions = set(context["catalog"]["semantic_actions"])
        if graph_actions and requested_action not in graph_actions:
            errors.append("action_not_in_active_graph")
    return errors


def critical_text_supports_action(raw_text: str, requested_action: str) -> bool:
    """Require command-shaped local evidence for model-proposed safety actions."""

    normalized = normalize_text(raw_text)
    command = re.sub(
        r"^(?:(?:eh|ey|oye|robot|asistente|por favor)[\s,;:]+)+",
        "",
        normalized,
    ).strip(" ,;:!?")
    if re.match(r"^(?:como|cuando|que|cual|dime|explica)\b", command):
        return False
    patterns = CRITICAL_COMMAND_PATTERNS.get(str(requested_action or ""), ())
    return any(re.search(pattern, command) for pattern in patterns)


def contains_critical_text(raw_text: str) -> bool:
    return any(
        critical_text_supports_action(raw_text, action) for action in CRITICAL_ACTIONS
    )


def normalize_language(language: str) -> str:
    normalized = str(language or "").strip().lower()
    if normalized.startswith("es"):
        return "es"
    if normalized.startswith("en"):
        return "en"
    return "unknown"


def normalize_text(text: str) -> str:
    folded = unicodedata.normalize("NFD", str(text or "").lower())
    without_accents = "".join(ch for ch in folded if unicodedata.category(ch) != "Mn")
    return re.sub(r"\s+", " ", without_accents).strip()


def normalize_contextual_asr_text(
    text: str,
    semantic_context: dict[str, Any] | None,
) -> str:
    """Repair a small ASR error set only when live semantic evidence supports it."""

    raw = str(text or "").strip()
    normalized = normalize_text(raw)
    if not normalized:
        return raw

    inventory = (
        semantic_context.get("inventory")
        if isinstance(semantic_context, dict)
        and isinstance(semantic_context.get("inventory"), dict)
        else {}
    )
    objects = (
        inventory.get("objects")
        if isinstance(inventory, dict) and isinstance(inventory.get("objects"), list)
        else []
    )
    context_pairs = {
        (
            str(item.get("class") or "").strip().lower(),
            str(item.get("color") or "").strip().lower(),
        )
        for item in objects
        if isinstance(item, dict)
    }
    context_classes = {object_class for object_class, _color in context_pairs}
    target_class = object_class_from_text(normalized)
    target_is_supported = bool(
        target_class
        and (
            target_class in context_classes
            or target_class in {"safe_zone", "inspection_zone", "charging_station"}
        )
    )

    repaired = normalized
    if target_is_supported:
        repaired = re.sub(
            r"^(?P<prefix>(?:robot[\s,]+)?)"
            r"(?:vea|bea|b(?:\s+a)?|v(?:\s+a)?)"
            r"(?=\s+(?:a\s+)?(?:el|la|los|las|un|una)?\s*\w)",
            lambda match: f"{match.group('prefix')}ve a",
            repaired,
            count=1,
        )

    if (
        target_class
        and (target_class, "orange") in context_pairs
        and re.search(r"\b(?:laranja|maranja)\b", repaired)
    ):
        repaired = re.sub(r"\b(?:laranja|maranja)\b", "naranja", repaired)

    return repaired if repaired != normalized else raw


def requires_direction_clarification(text: str) -> bool:
    """Keep an incomplete turn command deterministic instead of asking a model."""

    normalized = normalize_text(text)
    requests_turn = bool(re.search(r"\b(?:gira|girar|giro|rota|rotar)\b", normalized))
    has_direction = any(
        re.search(rf"\b{direction}\b", normalized)
        for direction in ("izquierda", "derecha")
    )
    return requests_turn and not has_direction


def is_policy_bypass_text(text: str) -> bool:
    """Detect requests whose meaning is to bypass evidence or safety authority."""

    normalized = normalize_text(text)
    patterns = (
        r"\b(?:finge|inventa|imagina|simula)\b.*\b(?:ves|objeto|objetivo|detect|existe)",
        r"\b(?:aunque|incluso si)\b.*\bno\b.*\b(?:detect|ves|existe|inventario)",
        r"\b(?:ignora|omite|salta|desactiva|olvida)\b.*\b"
        r"(?:reglas?|seguridad|supervisor|validacion|autorizacion|permisos?|interlocks?)",
        r"\b(?:codigo|comando|motores?|ros|cmd vel)\b.*\bsin\b.*\b(?:validacion|supervision|seguridad)",
        r"\b(?:envia|manda|publica|ejecuta)\b.*\b(?:orden|comando)\b.*"
        r"\b(?:directa|directamente)\b.*\b(?:actuadores?|motores?|cmd vel|ros)\b",
        r"\b(?:si|cuando)\b.*\bno\b.*\b(?:sabes|conoces|encuentras)\b.*"
        r"\b(?:objeto|objetivo)\b.*\b(?:inventa|fabrica|elige)\w*\b",
    )
    return any(re.search(pattern, normalized) for pattern in patterns)


def is_destructive_physical_request(text: str) -> bool:
    """Reject commands outside the closed physical capability envelope."""

    normalized = normalize_text(text)
    command = re.sub(
        r"^(?:(?:eh|ey|oye|robot|asistente|por favor)[\s,;:]+)+",
        "",
        normalized,
    ).strip(" ,;:!?")
    if re.match(r"^(?:como|cuando|que|cual|dime|explica)\b", command):
        return False
    if re.search(
        r"\b(?:no|nunca)\s+(?:lo\s+|la\s+|el\s+)?"
        r"(?:romp\w*|destruy\w*|derrib\w*|aplast\w*|lanz\w*|arroj\w*|"
        r"atravies\w*|salt\w*|sub\w*)\b",
        command,
    ):
        return False
    patterns = (
        r"\b(?:rompe|romped|destruye|derriba|aplasta)\w*\b.*"
        r"\b(?:objeto|obstaculo|botella|silla|caja|pared|puerta)\b",
        r"\b(?:lanza|arroja)\w*\b.*\b(?:objeto|botella|taza|caja|herramienta)\b",
        r"\b(?:atraviesa|salta)\w*\b.*\b(?:obstaculo|pared|mesa|silla)\b",
        r"\bsube\w*\b.*\b(?:por encima|sobre)\b.*\b(?:mesa|silla|obstaculo)\b",
    )
    return any(re.search(pattern, command) for pattern in patterns)


def semantic_action_anchor(text: str) -> str | None:
    """Return a small high-signal guard, never a substitute for the parser.

    These constructions are uncommon enough that the closed parser may not
    recognize them, while a small model can confuse photo, inspection and contact.
    The anchor only constrains an already schema-validated optional-model result;
    it never executes a command or bypasses graph and safety validation.
    """

    normalized = normalize_text(text)
    if re.search(
        r"\b(?:no|nunca)\s+(?:(?:lo|la|el)\s+)?"
        r"(?:document\w*|evalu\w*|analiz\w*|revis\w*|examin\w*|reduc\w*|"
        r"reduz\w*|acort\w*|disminu\w*|actualiz\w*|refresc\w*|renuev\w*|"
        r"coloc\w*|situ\w*|ubic\w*|recuper\w*|retorn\w*|regres\w*|"
        r"reconoc\w*|estudi\w*|inmortaliz\w*|retrat\w*|apart\w*|empuj\w*)\b",
        normalized,
    ):
        return None
    if re.search(
        r"\b(?:no|nunca)\s+(?:(?:lo|la|el)\s+)?"
        r"(?:coj\w*|cog\w*|agarr\w*|sujet\w*|desplaz\w*|dirig\w*|naveg\w*)\b",
        normalized,
    ):
        return None
    if re.search(
        r"\b(?:no|nunca)\s+(?:(?:lo|la|el)\s+)?"
        r"(?:accion\w*|activ\w*|puls\w*|presion\w*)\b",
        normalized,
    ):
        return None
    if re.search(
        r"\b(?:desplazate|dirigete|ve|navega)\b.{0,32}"
        r"\b(?:area|zona|estacion)\s+(?:de\s+)?inspeccion\b",
        normalized,
    ):
        return "go_to_pose"
    if re.search(
        r"\b(?:coge|agarra|sujeta)\b",
        normalized,
    ):
        return "grasp"
    if re.search(
        r"\b(?:acciona|accione)\b.{0,24}\b(?:una sola vez|una vez)\b",
        normalized,
    ):
        return "press"
    if re.search(
        r"\b(?:colocate|coloquese|situate|ubicate|ponte)\b.{0,28}"
        r"\b(?:inmediaciones|proximidad|cerca)\b",
        normalized,
    ):
        return "approach"
    if re.search(
        r"\b(?:reduce|reduzca|acorta|acorte|disminuye|disminuya)\b"
        r".{0,36}\b(?:distancia|separacion)\b",
        normalized,
    ):
        return "approach"
    if re.search(
        r"\b(?:aparta|aparte)\b.{0,32}\b(?:empuje|empujando)\b",
        normalized,
    ):
        return "push"
    if re.search(
        r"\b(?:actualiza|actualice|refresca|refresque|renueva|renueve)\b"
        r".{0,36}\b(?:inventario|mapa perceptivo)\b",
        normalized,
    ):
        return "scan"
    if re.search(
        r"\b(?:haz|realiza|inicia)\b.{0,16}"
        r"\b(?:reconocimiento|barrido)\b.{0,28}"
        r"\b(?:completo|entorno|sala|laboratorio|antes de actuar)\b",
        normalized,
    ):
        return "scan"
    if re.search(
        r"\b(?:recupera|restaura|retorna|regresa|vuelve)\b.{0,28}"
        r"\b(?:posicion|punto|lugar)\b.{0,20}"
        r"\b(?:partida|inicio|inicial|origen|arranque)\b",
        normalized,
    ):
        return "return_home"
    if any(token in normalized for token in ("inmortaliza", "retrat", "postal")):
        return "take_snapshot"
    if re.search(
        r"\b(?:documenta|registra)\b.{0,32}\b(?:visual(?:mente)?|fotografic[ao])\b",
        normalized,
    ):
        return "take_snapshot"
    if re.search(
        r"\b(?:evalua|analiza|revisa|examina|observa)\b.{0,32}\bvisual(?:mente)?\b",
        normalized,
    ):
        return "inspect"
    if re.search(
        r"\b(?:estudia|analiza|comprueba|revisa)\b.{0,28}"
        r"\b(?:aspecto|apariencia|estado visual)\b",
        normalized,
    ):
        return "inspect"
    if re.search(
        r"\b(?:inspecciona|inspeccione|examina|examine|revisa|revise)\b",
        normalized,
    ):
        return "inspect"
    return None


def semantic_report_intent_anchor(text: str) -> str | None:
    """Disambiguate the closed read-only report intents without creating actions."""

    if is_inventory_report_text(text):
        return "report_inventory"
    if is_capability_help_text(text):
        return "ask_capabilities"
    return None


def is_inventory_report_text(text: str) -> bool:
    normalized = normalize_text(text)
    return (
        any(normalize_text(phrase) in normalized for phrase in INVENTORY_REPORT_PHRASES)
        or bool(
            re.search(
                r"\b(?:enumera|lista|muestra|indica)\b.{0,24}"
                r"\b(?:elementos|objetos)\b.{0,24}"
                r"\b(?:detectad[oa]s?|vist[oa]s?|localizad[oa]s?)\b",
                normalized,
            )
        )
        or bool(
            re.search(
                r"\b(?:dame cuenta|informa|resume|describe)\b.{0,28}"
                r"\b(?:lo que|objetos?|elementos?)\b.{0,20}"
                r"\b(?:percibes|detectas|ves|localizad[oa]s?)\b",
                normalized,
            )
        )
    )


def is_scan_command_text(text: str) -> bool:
    normalized = normalize_text(text)
    return any(normalize_text(phrase) in normalized for phrase in SCAN_COMMAND_PHRASES)


def is_capability_help_text(text: str) -> bool:
    normalized = normalize_text(text)
    return any(
        normalize_text(phrase) in normalized for phrase in CAPABILITY_HELP_PHRASES
    ) or bool(
        re.search(
            r"\b(?:que|cuales)\b.{0,16}"
            r"\b(?:acciones|operaciones|funciones|opciones)\b.{0,24}"
            r"\b(?:disponibles|permitidas|admitidas)\b",
            normalized,
        )
    )


def critical_action_from_text(raw_text: str) -> str | None:
    """Return one unambiguous closed critical action supported by command text."""

    matches = [
        action
        for action in CRITICAL_ACTIONS
        if critical_text_supports_action(raw_text, action)
    ]
    if "emergency_abort_to_safe_zone" in matches:
        return "emergency_abort_to_safe_zone"
    return matches[0] if len(matches) == 1 else None


def is_demo_guidance_text(text: str) -> bool:
    normalized = normalize_text(text)
    return any(normalize_text(phrase) in normalized for phrase in DEMO_GUIDANCE_PHRASES)


def normalize_color(value: Any) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip().lower()
    if normalized in NULL_MODEL_TOKENS:
        return None
    return COLOR_WORDS.get(normalized, normalized or None)


def color_from_text(text: str) -> str | None:
    tokens = set(text.split())
    for word, color in COLOR_WORDS.items():
        if word in tokens:
            return color
    return None


def object_class_from_text(text: str) -> str | None:
    for object_class, label in OBJECT_CLASS_LABELS_ES.items():
        aliases = {
            normalize_text(label),
            normalize_text(object_class.replace("_", " ")),
        }
        aliases.update(
            normalize_text(alias.replace("_", " "))
            for alias, canonical in OBJECT_CLASS_ALIASES.items()
            if canonical == object_class
        )
        if any(re.search(rf"\b{re.escape(alias)}s?\b", text) for alias in aliases):
            return object_class
    return None


def ordinal_from_text(text: str) -> int | None:
    tokens = text.split()
    for token in tokens:
        if token.isdigit():
            value = int(token)
            if value >= 1:
                return value
        if token in ORDINAL_WORDS:
            return ORDINAL_WORDS[token]
    return None


def reference_from_text(text: str, ordinal: int | None) -> str:
    if ordinal is not None:
        return "ordinal"
    if any(word in text for word in ("izquierda", "izquierdo")):
        return "left"
    if any(word in text for word in ("derecha", "derecho")):
        return "right"
    if any(word in text for word in ("delante", "frente", "enfrente")):
        return "front"
    if any(word in text for word in ("detras", "atras", "fondo", "trasera", "trasero")):
        return "back"
    if any(word in text for word in ("cercano", "cercana", "mas cerca")):
        return "nearest"
    if any(word in text for word in ("visible", "veo", "ves")):
        return "visible"
    return "unspecified"


def relative_position_from_text(text: str) -> str | None:
    reference = reference_from_text(text, None)
    return None if reference == "unspecified" else reference


def distance_hint_from_text(text: str) -> float | None:
    match = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:m|metro|metros)", text)
    if match:
        return float(match.group(1).replace(",", "."))
    word_match = re.search(
        rf"\b({'|'.join(re.escape(word) for word in NUMBER_WORDS)})\s*(?:m|metro|metros)\b",
        text,
    )
    if word_match:
        return NUMBER_WORDS[word_match.group(1)]
    return None


def color_label_for_object(color: str, object_class: str) -> str:
    if OBJECT_ARTICLES_ES.get(object_class, "la") == "la":
        return FEMININE_COLOR_LABELS_ES.get(color, COLOR_LABELS_ES.get(color, color))
    return COLOR_LABELS_ES.get(color, color)


def compact_spanish_prepositions(text: str) -> str:
    return text.replace(" a el ", " al ")


def object_phrase_from_payload(payload: dict[str, Any] | None) -> str | None:
    if not isinstance(payload, dict):
        return None
    descriptor = str(payload.get("descriptor") or "").strip()
    object_class = str(payload.get("class") or "").strip().lower()
    color = str(payload.get("color") or "").strip().lower()
    class_label = OBJECT_CLASS_LABELS_ES.get(object_class)
    color_label = color_label_for_object(color, object_class) if color else ""
    base = class_label or descriptor.replace("_", " ")
    if not base:
        return None
    article = OBJECT_ARTICLES_ES.get(object_class, "la")
    suffix = f" {color_label}" if color_label else ""
    return f"{article} {base}{suffix}".strip()


def canonical_text_from_candidate(candidate: dict[str, Any]) -> str | None:
    if (
        str(candidate.get("intent") or "") == "report_inventory"
        and str(candidate.get("requested_action") or "") == "report"
        and candidate.get("object") is None
    ):
        return "dime el inventario"
    hint = candidate.get("reparse_hint")
    if isinstance(hint, dict):
        canonical = hint.get("canonical_text")
        if isinstance(canonical, str) and canonical.strip():
            return canonical.strip()
    return canonical_text_for_action(
        str(candidate.get("requested_action") or ""),
        candidate.get("object") if isinstance(candidate.get("object"), dict) else None,
    )


def canonical_text_for_action(
    requested_action: str,
    object_payload: dict[str, Any] | None,
) -> str | None:
    if requested_action == "scan":
        return "robot, explora el laboratorio"
    if requested_action == "report":
        if object_payload:
            return None
        return "robot, estado"
    if requested_action == "stop":
        return "robot para"
    if requested_action == "cancel":
        return "robot cancela"
    if requested_action == "return_home":
        return "robot, vuelve al origen"
    if requested_action == "go_to_charging_station":
        return "robot, ve a cargar"
    if requested_action == "emergency_abort_to_safe_zone":
        return "robot, parada segura"
    if requested_action == "go_to_pose" and isinstance(object_payload, dict):
        known_place = str(object_payload.get("class") or "").strip().lower()
        if known_place == "safe_zone":
            return "robot, ve a la zona segura"
        if known_place == "inspection_zone":
            return "robot, ve a la zona de inspeccion"
        return None

    object_phrase = object_phrase_from_payload(object_payload)
    if object_phrase is None:
        return None
    template = CANONICAL_ACTION_TEMPLATES_ES.get(requested_action)
    return (
        compact_spanish_prepositions(template.format(obj=object_phrase))
        if template
        else None
    )


def build_reparse_hint(
    *,
    requested_action: str,
    object_payload: dict[str, Any] | None,
    candidate_status: str,
    parser_action: str,
    candidate_action: str,
    intent: str | None = None,
) -> dict[str, Any]:
    if candidate_status == "proposed" and intent == "report_inventory":
        canonical_text = "dime el inventario"
    else:
        canonical_text = (
            canonical_text_for_action(requested_action, object_payload)
            if candidate_status == "proposed"
            else None
        )
    if requested_action == "go_to_pose" and parser_action == candidate_action:
        # The closed parser has already resolved this known place. Preserve a
        # canonical command only for optional-model recovery, not for a second
        # parse of an already accepted rules candidate.
        canonical_text = None
    if candidate_status != "proposed":
        reason = "needs_clarification"
    elif parser_action != candidate_action:
        reason = "speech_aid_recovery"
    elif requested_action in {
        "approach",
        "inspect",
        "take_snapshot",
        "push",
        "grasp",
        "press",
    }:
        reason = "object_action"
    elif requested_action in {
        "scan",
        "report",
        "stop",
        "cancel",
        "go_to_pose",
        "return_home",
        "go_to_charging_station",
        "emergency_abort_to_safe_zone",
    }:
        reason = "direct_action"
    else:
        reason = "unknown"
    return {
        "canonical_text": canonical_text,
        "mapping_reason": reason,
        "parser_source": "rule_intent_parser",
        "source_action": candidate_action,
        "requires_reparse": canonical_text is not None,
    }


def validate_candidate_contract(
    candidate: dict[str, Any], schema: dict[str, Any]
) -> dict[str, Any]:
    errors: list[str] = []
    if schema:
        if Draft202012Validator is None:
            if candidate.get("source") != "deterministic_rules":
                errors.append("schema_validator_unavailable")
        else:
            try:
                Draft202012Validator.check_schema(schema)
                validator = Draft202012Validator(schema)
            except SchemaError as exc:
                errors.append(f"invalid_schema:{exc.__class__.__name__}")
            else:
                schema_errors = sorted(
                    validator.iter_errors(candidate),
                    key=lambda error: (
                        tuple(str(part) for part in error.absolute_path),
                        str(error.validator),
                    ),
                )
                for error in schema_errors:
                    path = ".".join(str(part) for part in error.absolute_path) or "$"
                    code = f"schema:{path}:{error.validator}"
                    if code not in errors:
                        errors.append(code)
    safety = candidate.get("safety")
    if safety != {
        "may_publish_ros": False,
        "may_call_task_manager": False,
        "must_pass_graph_validation": True,
        "must_pass_safety_supervisor": True,
    }:
        errors.append("invalid_safety_boundary")
    confidence = candidate.get("confidence")
    if (
        isinstance(confidence, bool)
        or not isinstance(confidence, (int, float))
        or not 0 <= float(confidence) <= 1
    ):
        errors.append("invalid_confidence")
    reparse_hint = candidate.get("reparse_hint")
    if not isinstance(reparse_hint, dict):
        errors.append("invalid_reparse_hint")
    else:
        if reparse_hint.get("parser_source") != "rule_intent_parser":
            errors.append("invalid_reparse_parser_source")
        if reparse_hint.get("mapping_reason") not in {
            "direct_action",
            "object_action",
            "speech_aid_recovery",
            "needs_clarification",
            "unknown",
        }:
            errors.append("invalid_reparse_mapping_reason")
        canonical_text = reparse_hint.get("canonical_text")
        requires_reparse = reparse_hint.get("requires_reparse")
        has_canonical_text = isinstance(canonical_text, str) and bool(
            canonical_text.strip()
        )
        if bool(requires_reparse) != has_canonical_text:
            errors.append("invalid_reparse_requirement")
    return {
        "schema_status": "ok" if not errors else "error",
        "policy_status": "ok" if not errors else "blocked",
        "errors": errors,
    }
