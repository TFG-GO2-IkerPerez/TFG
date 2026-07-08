from __future__ import annotations

import copy
import json
import re
import unicodedata
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

from intent_parser import RuleIntentParser
from intent_parser.speech_aid import interpret as speech_aid_interpret


VERSION = "2026.07.semantic-interpreter-candidate-v2"
ROUTER = "semantic_interpreter_candidate"
SUPPORTED_BACKENDS = ("rules", "local_model", "api_model", "cloud_gemini")
DEFAULT_BACKEND = "rules"
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash"
DEFAULT_GEMINI_ENDPOINT = (
    "https://generativelanguage.googleapis.com/v1beta/interactions"
)
CLOUD_BACKENDS = {"api_model", "cloud_gemini"}
CRITICAL_ACTIONS = {"stop", "cancel", "emergency_abort_to_safe_zone"}
CRITICAL_TEXT_HINTS = (
    "aborta",
    "abort",
    "alto",
    "cancela",
    "cancel",
    "deten",
    "emergencia",
    "para",
    "parada",
    "stop",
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

OBJECT_CLASS_ALIASES = {
    "asiento": "chair",
    "balon": "ball",
    "ball_orange": "ball",
    "ball_blue": "ball",
    "bola": "ball",
    "bottle_green": "bottle",
    "botones": "button",
    "box_blue": "box",
    "button_red": "button",
    "humano": "person",
    "macuto": "backpack",
    "pulsador": "button",
    "pulsadores": "button",
    "soft_object": "soft_object",
    "usuario": "person",
    "vaso": "cup",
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
    "target": "objetivo",
}

OBJECT_ARTICLES_ES = {
    "button": "el",
    "cone": "el",
    "soft_object": "el",
    "target": "el",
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
    "take_snapshot": "robot, ensename {obj}",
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
        timeout_seconds: float = 0.8,
        gemini_api_key: str = "",
        gemini_model: str = DEFAULT_GEMINI_MODEL,
        gemini_endpoint: str = DEFAULT_GEMINI_ENDPOINT,
    ) -> None:
        self.parser = parser or RuleIntentParser()
        self.configured_backend = normalize_backend(configured_backend)
        self.timeout_seconds = max(0.1, float(timeout_seconds or 0.8))
        self.gemini_api_key = str(gemini_api_key or "").strip()
        self.gemini_model = str(gemini_model or DEFAULT_GEMINI_MODEL).strip()
        self.gemini_endpoint = str(gemini_endpoint or DEFAULT_GEMINI_ENDPOINT).strip()

    def status(
        self,
        *,
        active_backend: str | None = None,
        fallback: str | None = None,
        cloud_attempted: bool = False,
    ) -> dict[str, Any]:
        backend = self.configured_backend
        cloud_ready = backend in CLOUD_BACKENDS and bool(self.gemini_api_key)
        resolved_active_backend = active_backend
        if resolved_active_backend is None:
            if backend == "rules":
                resolved_active_backend = "rules"
            elif cloud_ready:
                resolved_active_backend = "cloud_gemini"
            else:
                resolved_active_backend = "rules_fallback"
        fallback_reason = fallback
        if fallback_reason is None and backend != "rules" and not cloud_ready:
            fallback_reason = (
                "Optional model backend unavailable; using deterministic rules."
            )
        return {
            "configured_backend": backend,
            "active_backend": resolved_active_backend,
            "supported_backends": list(SUPPORTED_BACKENDS),
            "default_backend": DEFAULT_BACKEND,
            "optional_model_enabled": backend in {"local_model", *CLOUD_BACKENDS},
            "may_publish_ros": False,
            "may_call_task_manager": False,
            "backend_contract": BACKEND_CONTRACT,
            "fallback": fallback_reason,
            "cloud": {
                "provider": "gemini",
                "configured": backend in CLOUD_BACKENDS,
                "api_key_configured": bool(self.gemini_api_key),
                "model": self.gemini_model,
                "timeout_seconds": self.timeout_seconds,
                "attempted": cloud_attempted,
            },
        }

    def interpret(
        self,
        text: str,
        *,
        language: str = "es",
        schema: dict[str, Any] | None = None,
    ) -> SemanticInterpretationResult:
        raw_text = str(text or "").strip()
        candidate = self._rules_candidate(raw_text, language=language)
        validation = validate_candidate_contract(candidate, schema or {})
        if self.configured_backend not in CLOUD_BACKENDS:
            return SemanticInterpretationResult(
                candidate=candidate,
                validation=validation,
                provider=self.status(),
            )
        if not self.gemini_api_key:
            return SemanticInterpretationResult(
                candidate=candidate,
                validation=validation,
                provider=self.status(
                    active_backend="rules_fallback",
                    fallback="GEMINI_API_KEY not configured; using deterministic rules.",
                ),
            )
        try:
            cloud_candidate = self._cloud_gemini_candidate(
                raw_text,
                language=language,
                schema=schema or {},
                rules_candidate=candidate,
            )
            cloud_validation = validate_candidate_contract(
                cloud_candidate, schema or {}
            )
            policy_errors = cloud_candidate_policy_errors(
                cloud_candidate,
                rules_candidate=candidate,
                raw_text=raw_text,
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
                ),
            )
        except CloudSemanticInterpreterError as exc:
            return SemanticInterpretationResult(
                candidate=candidate,
                validation=validation,
                provider=self.status(
                    active_backend="rules_fallback",
                    fallback=str(exc),
                    cloud_attempted=True,
                ),
            )

    def _rules_candidate(self, raw_text: str, *, language: str) -> dict[str, Any]:
        command = self.parser.parse(raw_text, source="semantic_interpreter")
        action = str(getattr(command.action, "value", command.action) or "unknown")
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
        if (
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
        return self._candidate_from_action(
            raw_text,
            language=language,
            action=candidate_action,
            parser_action=action,
            parameters=candidate_parameters,
            speech=candidate_speech,
        )

    def _cloud_gemini_candidate(
        self,
        raw_text: str,
        *,
        language: str,
        schema: dict[str, Any],
        rules_candidate: dict[str, Any],
    ) -> dict[str, Any]:
        request_body = {
            "model": self.gemini_model,
            "input": build_cloud_semantic_prompt(
                raw_text,
                language=language,
                rules_candidate=rules_candidate,
            ),
            "response_format": {
                "type": "text",
                "mime_type": "application/json",
                "schema": schema_for_gemini(schema),
            },
        }
        request = urllib.request.Request(
            self.gemini_endpoint,
            data=json.dumps(request_body).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "x-goog-api-key": self.gemini_api_key,
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(
                request, timeout=self.timeout_seconds
            ) as response:
                response_body = response.read().decode("utf-8")
        except (OSError, urllib.error.URLError) as exc:
            raise CloudSemanticInterpreterError(f"cloud_request_failed:{exc}") from exc
        try:
            payload = json.loads(response_body)
            candidate_payload = json.loads(extract_gemini_output_text(payload))
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise CloudSemanticInterpreterError("cloud_response_invalid_json") from exc
        if not isinstance(candidate_payload, dict):
            raise CloudSemanticInterpreterError("cloud_response_not_object")
        return normalize_cloud_candidate(
            candidate_payload,
            raw_text=raw_text,
            language=language,
            rules_candidate=rules_candidate,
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
        ambiguity = "none" if intent != "unknown" else "insufficient_context"
        object_payload = (
            None
            if inventory_report
            or (capability_help and not object_affordance_help)
            or demo_guidance
            else object_payload
        )
        clarification = None
        if intent == "unknown":
            clarification = "No he entendido la intencion. Dime una accion concreta o pregunta que puedo hacer."
        elif (
            requested_action
            in {"approach", "inspect", "take_snapshot", "push", "grasp", "press"}
            and not object_payload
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


def normalize_backend(value: str) -> str:
    backend = str(value or "").strip().lower()
    if backend in {"cloud", "gemini", "cloud_gemini"}:
        return "cloud_gemini"
    if backend in SUPPORTED_BACKENDS:
        return backend
    return "rules"


def build_cloud_semantic_prompt(
    raw_text: str,
    *,
    language: str,
    rules_candidate: dict[str, Any],
) -> str:
    return (
        "Eres un traductor semantico para un robot ROS2 de laboratorio. "
        "Devuelve solo un JSON que cumpla el schema recibido. No ejecutes, "
        "no inventes coordenadas, no generes comandos ROS y no elijas stop, "
        "cancel o emergency_abort_to_safe_zone salvo que el usuario lo pida "
        "explicitamente. Si falta contexto, usa intent unknown, "
        "requested_action none y candidate_status needs_clarification.\n"
        f"Idioma: {normalize_language(language)}\n"
        f"Texto reconocido: {raw_text}\n"
        "Candidato local de referencia, solo como fallback conservador:\n"
        f"{json.dumps(rules_candidate, ensure_ascii=False, sort_keys=True)}"
    )


def schema_for_gemini(schema: dict[str, Any]) -> dict[str, Any]:
    """Return a compact JSON Schema subset for Gemini structured outputs."""

    def scrub(node: Any) -> Any:
        if isinstance(node, dict):
            cleaned: dict[str, Any] = {}
            for key, value in node.items():
                if key in {"$schema", "$id", "additionalProperties"}:
                    continue
                if key == "const":
                    cleaned["enum"] = [value]
                    continue
                cleaned[key] = scrub(value)
            return cleaned
        if isinstance(node, list):
            return [scrub(item) for item in node]
        return copy.deepcopy(node)

    return scrub(schema) if schema else {"type": "object"}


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
    if isinstance(content, dict):
        parts = content.get("parts")
        if isinstance(parts, list):
            for part in parts:
                text = _extract_text_from_nested_payload(part)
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
) -> dict[str, Any]:
    requested_action = str(candidate.get("requested_action") or "none").strip()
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
    object_payload = normalize_cloud_object(candidate.get("object"))
    if (
        requested_action
        in {"approach", "inspect", "take_snapshot", "push", "grasp", "press"}
        and object_payload is None
        and candidate_status == "proposed"
    ):
        candidate_status = "needs_clarification"
        ambiguity = "object_missing"
    intent = normalize_cloud_intent(
        candidate.get("intent"),
        requested_action=requested_action,
        object_payload=object_payload,
    )
    if requested_action == "none":
        candidate_status = "needs_clarification"
        ambiguity = "insufficient_context"
        intent = "unknown"
    clarification = candidate.get("clarification_question")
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
        candidate_action=f"api_model:{requested_action}",
    )
    return {
        "version": VERSION,
        "router": ROUTER,
        "source": "api_model",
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
        "confidence": clamp_confidence(candidate.get("confidence")),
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
        object_class = OBJECT_CLASS_ALIASES.get(
            str(object_class).strip().lower(),
            str(object_class).strip().lower(),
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


def cloud_candidate_policy_errors(
    candidate: dict[str, Any],
    *,
    rules_candidate: dict[str, Any],
    raw_text: str,
) -> list[str]:
    errors: list[str] = []
    requested_action = str(candidate.get("requested_action") or "")
    if requested_action in CRITICAL_ACTIONS:
        rules_action = str(rules_candidate.get("requested_action") or "")
        if rules_action != requested_action and not contains_critical_text(raw_text):
            errors.append("critical_action_requires_local_evidence")
    if (
        requested_action
        in {"approach", "inspect", "take_snapshot", "push", "grasp", "press"}
        and candidate.get("candidate_status") == "proposed"
        and not isinstance(candidate.get("object"), dict)
    ):
        errors.append("object_action_requires_object")
    return errors


def contains_critical_text(raw_text: str) -> bool:
    normalized = normalize_text(raw_text)
    return any(
        re.search(rf"\b{re.escape(hint)}\w*\b", normalized)
        for hint in CRITICAL_TEXT_HINTS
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


def is_inventory_report_text(text: str) -> bool:
    normalized = normalize_text(text)
    return any(
        normalize_text(phrase) in normalized for phrase in INVENTORY_REPORT_PHRASES
    )


def is_scan_command_text(text: str) -> bool:
    normalized = normalize_text(text)
    return any(normalize_text(phrase) in normalized for phrase in SCAN_COMMAND_PHRASES)


def is_capability_help_text(text: str) -> bool:
    normalized = normalize_text(text)
    return any(
        normalize_text(phrase) in normalized for phrase in CAPABILITY_HELP_PHRASES
    )


def is_demo_guidance_text(text: str) -> bool:
    normalized = normalize_text(text)
    return any(normalize_text(phrase) in normalized for phrase in DEMO_GUIDANCE_PHRASES)


def normalize_color(value: Any) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip().lower()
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
) -> dict[str, Any]:
    canonical_text = (
        canonical_text_for_action(requested_action, object_payload)
        if candidate_status == "proposed"
        else None
    )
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
    required = set(schema.get("required") or [])
    top_level = set(candidate)
    missing = sorted(required - top_level)
    unexpected = sorted(top_level - required) if required else []
    errors: list[str] = []
    if missing:
        errors.append(f"missing:{','.join(missing)}")
    if unexpected:
        errors.append(f"unexpected:{','.join(unexpected)}")
    props = schema.get("properties") if isinstance(schema, dict) else {}
    if isinstance(props, dict):
        errors.extend(_check_const(candidate, props, "version"))
        errors.extend(_check_const(candidate, props, "router"))
        errors.extend(_check_enum(candidate, props, "source"))
        errors.extend(_check_enum(candidate, props, "language"))
        errors.extend(_check_enum(candidate, props, "intent"))
        errors.extend(_check_enum(candidate, props, "requested_action"))
        errors.extend(_check_enum(candidate, props, "risk_level"))
        errors.extend(_check_enum(candidate, props, "ambiguity"))
        errors.extend(_check_enum(candidate, props, "candidate_status"))
    safety = candidate.get("safety")
    if safety != {
        "may_publish_ros": False,
        "may_call_task_manager": False,
        "must_pass_graph_validation": True,
        "must_pass_safety_supervisor": True,
    }:
        errors.append("invalid_safety_boundary")
    confidence = candidate.get("confidence")
    if not isinstance(confidence, (int, float)) or not 0 <= float(confidence) <= 1:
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


def _check_const(
    candidate: dict[str, Any], properties: dict[str, Any], field: str
) -> list[str]:
    expected = properties.get(field, {}).get("const")
    if expected is not None and candidate.get(field) != expected:
        return [f"{field}_const"]
    return []


def _check_enum(
    candidate: dict[str, Any], properties: dict[str, Any], field: str
) -> list[str]:
    enum = properties.get(field, {}).get("enum")
    if enum and candidate.get(field) not in enum:
        return [f"{field}_enum"]
    return []
