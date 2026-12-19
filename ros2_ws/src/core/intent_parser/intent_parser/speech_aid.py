"""Ayuda de interpretacion de voz a ordenes (Whisper -> contrato de acciones).

La parte central del TFG es hablar con el robot: tiene que entendernos bien y
traducir lo que decimos a una accion del contrato cerrado, y si no esta seguro,
pedir confirmacion en vez de actuar a ciegas.

Este modulo es PURO (solo stdlib) y NO sustituye al parser cerrado
(`RuleIntentParser`), que sigue siendo la autoridad. Lo complementa:

1. `ASR_BIAS_PROMPT`: vocabulario del dominio para sesgar a Whisper
   (initial_prompt) y que transcriba bien las palabras del robot.
2. `normalize_transcript`: limpia la transcripcion (muletillas, tildes, numeros
   en palabras a digitos, errores tipicos de ASR) antes de parsear.
3. `interpret`: si el parser cerrado ya entendio (rule_action != unknown), confia
   en el. Si no, hace una coincidencia difusa contra el vocabulario real y decide
   ejecutar / pedir confirmacion / pedir que se repita. Devuelve un comando
   CANONICO que el parser cerrado SI sabe parsear, para cerrar el bucle seguro:
   voz difusa -> comando canonico -> parser cerrado -> seguridad.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from difflib import SequenceMatcher

# Umbrales de decision sobre la mejor puntuacion difusa [0, 1].
EXECUTE_THRESHOLD = 0.90
CONFIRM_THRESHOLD = 0.58

# Vocabulario del dominio para sesgar a Whisper. Pasar como initial_prompt mejora
# mucho la transcripcion de las palabras propias del robot.
ASR_BIAS_PROMPT = (
    "Ordenes a un robot de laboratorio. Vocabulario: robot, avanza, retrocede, "
    "gira a la izquierda, gira a la derecha, ve a la zona segura, vuelve al origen, "
    "ve a la zona de inspeccion, ve a la estacion de carga, explora el laboratorio, "
    "observa la sala, identifica objetos, que tienes delante, "
    "patrulla, aborta a zona segura, para, detente, estado, saca una foto, "
    "ayuda, no se que hacer, que puedo decirte, que ves, opciones, ensename, "
    "muestrame, fotografia, retrata, inspecciona, acercate, busca, "
    "ponte cerca de la pelota, colocate al lado de la botella, "
    "empuja la pelota, "
    "coge la botella, suelta la botella, deja la botella, pulsa el boton, "
    "recoge la muestra, recarga energetica, vertedero peligroso, hazard dump, "
    "laberinto, labyrinth, punto amarillo, yellow target, abre la pinza, cierra la "
    "pinza, prepara el brazo, levanta el brazo, "
    "repliega el brazo. Objetos: pelota, botella, caja, boton, cono, mochila, taza, "
    "persona, silla, marcador. Colores: naranja, verde, azul, rojo, amarillo, blanco, "
    "negro, gris, morado, marron."
)

# Muletillas que no aportan a la orden.
FILLER_WORDS: frozenset[str] = frozenset(
    {
        "eh",
        "em",
        "este",
        "pues",
        "porfa",
        "porfavor",
        "venga",
        "oye",
        "mira",
        "vale",
        "a-ver",
        "haber",
        "bueno",
        "entonces",
        "entoces",
        "que",
        "porfis",
    }
)
_FILLER_PHRASES: tuple[str, ...] = ("por favor",)

# Correcciones de errores tipicos de Whisper en espanol para el vocabulario del
# robot. Clave normalizada (sin tilde) -> palabra correcta. Conservador.
COMMON_MISHEARS: dict[str, str] = {
    "aborda": "aborta",
    "abordar": "aborta",
    "robo": "robot",
    "robots": "robot",
    "jira": "gira",
    "jirate": "girate",
    "voton": "boton",
    "pelot": "pelota",
    "velota": "pelota",
    "pienza": "pinza",
    "pinsa": "pinza",
    "patruya": "patrulla",
    "patruja": "patrulla",
    "fotografia": "foto",
    "abanza": "avanza",
    "abansa": "avanza",
    "retrosede": "retrocede",
    "esplora": "explora",
    "esplorar": "explora",
}


_LEADING_GO_TO_MISHEAR = re.compile(
    r"^(?P<vocative>robot\s+)?(?:vea|bea|ber\s+a|[vb]e?\s+a)\b"
)


def _correct_leading_go_to_mishear(text: str) -> str:
    """Corrige solo el imperativo inicial que Whisper suele separar o deformar."""

    return _LEADING_GO_TO_MISHEAR.sub(r"\g<vocative>ve a", text, count=1)


# Palabras de parada/cancelacion (coincidencia exacta por token; muy seguras: si
# aparecen, el usuario quiere que el robot deje de hacer lo que hace).
_STOP_TOKENS: frozenset[str] = frozenset(
    {
        "parate",
        "detente",
        "deten",
        "quieto",
        "quieta",
        "quietate",
        "alto",
        "stop",
        "frena",
        "frenate",
        "basta",
        "cancela",
        "cancelalo",
        "anula",
        "anulalo",
        "olvidalo",
        "dejalo",
        "dejala",
    }
)
# Tras un "para"/"deja" sueltos, estas palabras confirman intencion de parada (no
# es preposicion). "para el informe" / "para inspeccionar" -> preposicion (no para).
_STOP_MODIFIERS: frozenset[str] = frozenset(
    {"ya", "ahora", "ahi", "todo", "del", "inmediatamente", "quieto"}
)
# Negaciones al inicio: nunca ejecutamos a ciegas algo negado; pedimos confirmacion
# (salvo acciones de seguridad, que siempre es seguro ejecutar).
_NEGATION_LEADS: frozenset[str] = frozenset({"no", "nada", "tampoco", "nunca", "jamas"})
_SAFETY_ACTIONS: frozenset[str] = frozenset({"stop", "emergency_abort_to_safe_zone"})
_SPATIAL_ACTIONS: frozenset[str] = frozenset(
    {"move_forward", "move_backward", "turn_left", "turn_right"}
)
_EXACT_ONLY_SINGLE_TOKENS: frozenset[str] = frozenset(
    {"adelante", "atras", "izquierda", "derecha"}
)

_UNITS = {
    "cero": 0,
    "un": 1,
    "uno": 1,
    "una": 1,
    "dos": 2,
    "tres": 3,
    "cuatro": 4,
    "cinco": 5,
    "seis": 6,
    "siete": 7,
    "ocho": 8,
    "nueve": 9,
    "diez": 10,
    "once": 11,
    "doce": 12,
    "trece": 13,
    "catorce": 14,
    "quince": 15,
    "dieciseis": 16,
    "diecisiete": 17,
    "dieciocho": 18,
    "diecinueve": 19,
    "veinte": 20,
    "veintiuno": 21,
    "veintidos": 22,
    "veintitres": 23,
    "veinticuatro": 24,
    "veinticinco": 25,
    "veintiseis": 26,
    "veintisiete": 27,
    "veintiocho": 28,
    "veintinueve": 29,
}
_TENS = {
    "treinta": 30,
    "cuarenta": 40,
    "cincuenta": 50,
    "sesenta": 60,
    "setenta": 70,
    "ochenta": 80,
    "noventa": 90,
}
_HUNDRED = {"cien": 100, "ciento": 100}

# Vocabulario por accion (espejo del parser cerrado). action.value -> sinonimos.
INTENT_SYNONYMS: dict[str, tuple[str, ...]] = {
    # "para" NO va aqui: es ambiguo (preposicion "para el informe" / "prepara").
    # La parada se detecta con _stop_command_score, sensible al contexto.
    "stop": (
        "parate",
        "detente",
        "deten",
        "quieto",
        "quieta",
        "alto",
        "stop",
        "frena",
        "frenate",
        "corta la ejecucion",
        "corta ejecucion",
        "corta la tarea",
    ),
    "emergency_abort_to_safe_zone": (
        "aborta a zona segura",
        "aborta",
        "emergencia",
        "abortar",
        "para todo y vuelve",
    ),
    "report_status": (
        "estado",
        "status",
        "como estas",
        "diagnostico",
        "informe",
        "resume",
        "que estas haciendo",
        "donde estas",
        "como vas",
        "que tal vas",
        "que puedes hacer",
        "puedes hacer",
        "ayuda",
        "ayudame",
        "no se que hacer",
        "no se hacer",
        "que puedo decir",
        "puedo decir",
        "que puedo decirte",
        "puedo decirte",
        "que te puedo pedir",
        "te puedo pedir",
        "que puedo pedirte",
        "puedo pedirte",
        "por donde empiezo",
        "como te uso",
        "opciones",
        "tus opciones",
        "dime tus opciones",
    ),
    "take_snapshot": (
        "saca una foto",
        "foto",
        "captura",
        "imagen",
        "fotografia",
        "toma una foto",
        "haz una foto",
        "hazme una foto",
        "hazle una foto",
        "ensename",
        "ensenamelo",
        "muestrame",
        "muestramelo",
        "mirame",
        "quiero verlo",
        "retrata",
        "retratame",
    ),
    "return_home": (
        "vuelve a la zona segura",
        "vuelve a zona segura",
        "vuelve a un sitio seguro",
        "vuelve a sitio seguro",
        "regresa a la zona segura",
        "regresa a un sitio seguro",
        "llevame a un sitio seguro",
        "llevame a la zona segura",
        "vuelve al origen",
        "vuelve a casa",
        "a la base",
        "vuelve a la base",
        "regresa",
    ),
    "go_to_charging_station": (
        "ve a la estacion de carga",
        "a cargar",
        "estacion de carga",
    ),
    "explore_environment": (
        "explora el laboratorio",
        "explora",
        "descubre",
        "mapea",
        "observa la sala",
        "observa el laboratorio",
        "identifica objetos",
        "detecta objetos",
        "mira toda la sala",
        "mira toda la habitacion",
        "mira alrededor",
        "revisa que hay en la sala",
        "revisa hay en la sala",
        "haz un escaneo",
        "inicia el escaneo",
        "escanea la habitacion",
        "escanea el laboratorio",
        "reconoce el entorno",
        "reconoce la sala",
        "reconoce objetos",
        "que tienes delante",
        "que ves delante",
        "que hay enfrente",
        "que tienes enfrente",
        "escanea",
        "haz un barrido",
        "barrido 360",
        "hay ahi",
        "hay delante",
        "alrededor",
        "echa 1 vistazo",
        "date una vuelta",
    ),
    "patrol_route": ("patrulla la ruta", "patrulla", "haz una ronda", "ronda"),
    "patrol_hazardous_zones": (
        "patrulla las zonas peligrosas",
        "ronda de riesgo",
        "zonas peligrosas",
    ),
    "inspect_hazard_zone": (
        "inspecciona la zona de riesgo",
        "inspecciona el vertido",
        "zona peligrosa",
    ),
    "guided_demo_route": (
        "ruta guiada",
        "recorrido guiado",
        "demo interactiva",
        "tour guiado",
    ),
    "continue_guided_route": (
        "continua",
        "siguiente",
        "sigue",
        "continua el recorrido",
    ),
    "go_to_pose": ("ve a", "vete a", "navega a", "dirigete a", "vamos a", "llevame a"),
    "find_visual_target": (
        "busca",
        "encuentra",
        "localiza",
        "encuentrame",
        "buscame",
        "acercate",
        "aproximate",
        "aproxima",
        "colocate al lado",
        "colocate junto",
        "ponte al lado",
        "ve hacia",
        "dirigete a",
    ),
    "approach_marker": (
        "acercate al marcador",
        "ve al marcador",
        "aproximate al marcador",
    ),
    "inspect": ("inspecciona", "revisa", "examina", "mira"),
    "push_object": ("empuja", "empujar", "empujala", "empujalo", "desplaza"),
    "grasp_object": ("coge", "cogela", "cogelo", "cojas", "agarra", "sujeta", "coger"),
    "press_button": (
        "pulsa",
        "pulsala",
        "pulsalo",
        "presiona",
        "toca el boton",
        "aprieta",
    ),
    "pick_marker_object": ("recoge la muestra", "toma muestra", "recoge"),
    "move_forward": ("avanza", "adelante", "hacia delante", "tira palante"),
    "move_backward": ("retrocede", "atras", "hacia atras", "alejate", "echate atras"),
    "turn_left": ("gira a la izquierda", "girate a la izquierda", "izquierda"),
    "turn_right": ("gira a la derecha", "girate a la derecha", "derecha"),
    "arm_ready": (
        "prepara el brazo",
        "despliega el brazo",
        "levanta el brazo",
        "brazo listo",
    ),
    "arm_stow": ("repliega el brazo", "guarda el brazo", "recoge el brazo"),
    "gripper_open": (
        "abre la pinza",
        "abre la garra",
        "suelta",
        "soltar",
        "deja",
        "dejar",
        "posa",
        "posar",
        "deposita",
        "depositar",
    ),
    "gripper_close": ("cierra la pinza", "cierra la garra", "agarra con la pinza"),
}

# Comando canonico por accion (frase limpia que el parser cerrado SI parsea). Solo
# para acciones que no necesitan un objeto concreto; las dirigidas a objeto se
# resuelven pidiendo el objeto (confirm/clarify).
CANONICAL_COMMANDS: dict[str, str] = {
    "stop": "robot para",
    "emergency_abort_to_safe_zone": "robot, aborta a zona segura",
    "report_status": "robot, estado",
    "take_snapshot": "robot, saca una foto",
    "return_home": "robot, vuelve al origen",
    "go_to_charging_station": "robot, ve a la estacion de carga",
    "explore_environment": "robot, explora el laboratorio",
    "patrol_route": "robot, patrulla la ruta de inspeccion",
    "patrol_hazardous_zones": "robot, patrulla las zonas peligrosas",
    "inspect_hazard_zone": "robot, inspecciona el vertido peligroso",
    "continue_guided_route": "continua el recorrido",
    "arm_ready": "robot, prepara el brazo",
    "arm_stow": "robot, repliega el brazo",
    "gripper_open": "robot, abre la pinza",
    "gripper_close": "robot, cierra la pinza",
}

# Descripcion en lenguaje natural para pedir confirmacion ("quieres que ...?").
ACTION_DESCRIPTIONS: dict[str, str] = {
    "stop": "me detenga",
    "emergency_abort_to_safe_zone": "aborte a la zona segura",
    "report_status": "te de mi estado",
    "take_snapshot": "saque una foto",
    "return_home": "vuelva a la zona segura",
    "go_to_charging_station": "vaya a la estacion de carga",
    "explore_environment": "explore el laboratorio",
    "patrol_route": "patrulle la ruta",
    "patrol_hazardous_zones": "patrulle las zonas peligrosas",
    "inspect_hazard_zone": "inspeccione la zona de riesgo",
    "continue_guided_route": "continue el recorrido",
    "go_to_pose": "vaya al punto indicado",
    "find_visual_target": "busque ese objeto",
    "approach_marker": "me acerque al marcador",
    "inspect": "inspeccione ese objeto",
    "push_object": "empuje ese objeto",
    "grasp_object": "coja ese objeto",
    "press_button": "pulse el boton",
    "pick_marker_object": "recoja la muestra",
    "move_forward": "avance",
    "move_backward": "retroceda",
    "turn_left": "gire a la izquierda",
    "turn_right": "gire a la derecha",
    "arm_ready": "prepare el brazo",
    "arm_stow": "repliegue el brazo",
    "gripper_open": "abra la pinza",
    "gripper_close": "cierre la pinza",
}


# Objetos reconocibles y su forma canonica (articulo + nombre) para construir un
# comando que el parser cerrado sepa resolver. Incluye sinonimos coloquiales.
OBJECT_VOCAB: dict[str, tuple[str, ...]] = {
    "ball": ("pelota", "bola", "balon"),
    "bottle": ("botella", "botellin", "bote"),
    "box": ("caja", "cajita", "paquete"),
    "button": ("boton", "pulsador", "interruptor"),
    "chair": ("silla", "asiento"),
    "cone": ("cono", "baliza"),
    "backpack": ("mochila", "bolsa", "macuto"),
    "cup": ("taza", "vaso", "tazon"),
    "person": ("persona", "humano", "gente"),
    "marker": ("marcador", "aruco", "etiqueta"),
}
OBJECT_DISPLAY: dict[str, str] = {
    "ball": "la pelota",
    "bottle": "la botella",
    "box": "la caja",
    "button": "el boton",
    "chair": "la silla",
    "cone": "el cono",
    "backpack": "la mochila",
    "cup": "la taza",
    "person": "la persona",
    "marker": "el marcador",
}
COLOR_VOCAB: tuple[str, ...] = (
    "naranja",
    "verde",
    "azul",
    "rojo",
    "roja",
    "amarillo",
    "amarilla",
    "blanco",
    "blanca",
    "negro",
    "negra",
    "gris",
    "morado",
    "morada",
    "marron",
)
# Verbos dirigidos a un objeto -> plantilla de comando canonico con {obj}. Todas
# las frases las parsea el parser cerrado (verificado en tests). La navegacion a
# zonas/markers la resuelve el parser directamente; aqui solo verbos sobre objeto.
OBJECT_DIRECTED_TEMPLATES: dict[str, str] = {
    "push_object": "robot, empuja {obj}",
    "grasp_object": "robot, coge {obj}",
    "press_button": "robot, pulsa {obj}",
    "find_visual_target": "robot, busca {obj}",
    "inspect": "robot, inspecciona {obj}",
}
OPTIONAL_OBJECT_TEMPLATES: dict[str, str] = {
    "take_snapshot": "robot, ensename {obj}",
    "gripper_open": "robot, suelta {obj}",
}

_OBJECT_RELEASE_WORDS: frozenset[str] = frozenset(
    {"suelta", "soltar", "deja", "dejar", "posa", "posar", "deposita", "depositar"}
)

OBJECT_APPROACH_HINTS: tuple[str, ...] = (
    "cate a",  # Whisper puede recortar la primera silaba de "acercate a".
    "cerca de",
    "junto a",
    "al lado de",
    "ponte cerca",
    "ponte junto",
    "ponte al lado",
    "ve junto",
    "colocate al lado",
    "colocate junto",
)

_CANONICAL_COLOR: dict[str, str] = {
    "roja": "rojo",
    "amarilla": "amarillo",
    "blanca": "blanco",
    "negra": "negro",
    "morada": "morado",
}


def _strip_accents(text: str) -> str:
    return "".join(
        char
        for char in unicodedata.normalize("NFD", text)
        if unicodedata.category(char) != "Mn"
    )


def _replace_number_words(tokens: list[str]) -> list[str]:
    """Sustituye secuencias de numeros en palabras por su digito (espanol)."""

    out: list[str] = []
    i = 0
    while i < len(tokens):
        token = tokens[i]
        value: int | None = None
        consumed = 1
        if token in _HUNDRED:
            value = _HUNDRED[token]
        elif token in _TENS:
            value = _TENS[token]
            # "treinta y cinco" -> 35
            if i + 2 < len(tokens) and tokens[i + 1] == "y" and tokens[i + 2] in _UNITS:
                value += _UNITS[tokens[i + 2]]
                consumed = 3
        elif token in _UNITS:
            value = _UNITS[token]
        if value is not None:
            out.append(str(value))
            i += consumed
        else:
            out.append(token)
            i += 1
    return out


def normalize_transcript(text: str) -> str:
    """Limpia la transcripcion de Whisper para mejorar el parseo posterior."""

    lowered = _strip_accents(str(text).lower())
    lowered = re.sub(r"[^\w\s]", " ", lowered)  # quita puntuacion
    lowered = re.sub(r"\s+", " ", lowered).strip()
    for phrase in _FILLER_PHRASES:
        lowered = re.sub(rf"(?<!\w){re.escape(phrase)}(?!\w)", " ", lowered)
    lowered = re.sub(r"\s+", " ", lowered).strip()
    if not lowered:
        return ""
    tokens = lowered.split()
    tokens = [COMMON_MISHEARS.get(tok, tok) for tok in tokens]
    tokens = [tok for tok in tokens if tok not in FILLER_WORDS]
    tokens = _replace_number_words(tokens)
    text2 = _correct_leading_go_to_mishear(" ".join(tokens))
    # Correcciones multi-palabra no direccionales tras unir tokens.
    for wrong, right in COMMON_MISHEARS.items():
        if " " in wrong:
            text2 = re.sub(rf"(?<!\w){re.escape(wrong)}(?!\w)", right, text2)
    return text2


def _phrase_score(phrase: str, text: str, tokens: list[str]) -> float:
    if not phrase:
        return 0.0
    words = phrase.split()
    if len(words) == 1:
        # Una sola palabra: coincidencia por TOKEN completo, nunca subcadena. Asi
        # "para" no dispara dentro de "prepara"/"separa" ni "foto" dentro de
        # "fotomontaje". Mishear real -> COMMON_MISHEARS (exacto), no este fuzzy.
        if phrase in tokens:
            return 1.0
        if phrase in _EXACT_ONLY_SINGLE_TOKENS:
            return 0.0
        best = max(
            (SequenceMatcher(None, phrase, tok).ratio() for tok in tokens), default=0.0
        )
        # Suelo anti-falsos-positivos alto: "algo"~"alto" o "quiero"~"quieto" NO
        # deben disparar acciones.
        return best if best >= 0.86 else 0.0
    # Multi-palabra: la frase distintiva como subcadena es senal fuerte.
    if phrase in text:
        return 1.0
    present = sum(1 for word in words if word in tokens)
    base = present / len(words)
    # Pequeno empujon difuso para multi-palabra muy parecido al texto completo.
    return max(base, SequenceMatcher(None, phrase, text).ratio() * 0.9)


def _stop_command_score(tokens: list[str]) -> float:
    """Deteccion robusta de parada/cancelacion, sensible al contexto de "para".

    Devuelve 1.0 si la frase es una orden clara de parar o cancelar. Trata "para"
    como parada solo cuando es imperativo (al final o seguido de un modificador de
    parada); cuando es preposicion ("para el informe", "para inspeccionar") no
    cuenta, para no robar la orden real.
    """

    if not tokens:
        return 0.0
    token_set = set(tokens)
    if token_set & _STOP_TOKENS:
        return 1.0
    # "no te muevas" / "no os movais": negacion + moverse -> parar/quedarse quieto.
    if (token_set & {"muevas", "movais", "muevan", "muevete"}) and (
        token_set & _NEGATION_LEADS
    ):
        return 1.0
    for index, token in enumerate(tokens[:-1]):
        nxt = tokens[index + 1]
        # "deja de ...", "para de ...": dejar de hacer algo -> parar.
        if token in {"deja", "para"} and nxt == "de":
            return 1.0
        # "ya no ...": cancelar lo que estaba haciendo -> parar.
        if token == "ya" and nxt == "no":
            return 1.0
    if "para" in token_set:
        index = tokens.index("para")
        nxt = tokens[index + 1] if index + 1 < len(tokens) else None
        if nxt is None or nxt in _STOP_MODIFIERS:
            return 1.0
    return 0.0


def _has_leading_negation(tokens: list[str]) -> bool:
    return bool(tokens) and tokens[0] in _NEGATION_LEADS


def _maybe_demote(decision: str, action: str | None, negated: bool) -> str:
    """Nunca ejecuta a ciegas una orden negada: degrada a confirmacion.

    Las acciones de seguridad (parar/abortar) siempre son seguras de ejecutar, asi
    que no se degradan ("no, para" -> parar de verdad).
    """

    if negated and decision == "execute" and action not in _SAFETY_ACTIONS:
        return "confirm"
    return decision


def _object_approach_hint(normalized: str) -> bool:
    return any(phrase in normalized for phrase in OBJECT_APPROACH_HINTS)


def score_intents(normalized: str) -> list[tuple[str, float]]:
    tokens = normalized.split()
    scored_with_specificity: list[tuple[str, float, int]] = []
    for action, phrases in INTENT_SYNONYMS.items():
        phrase_scores = [
            (_phrase_score(phrase, normalized, tokens), len(phrase.split()))
            for phrase in phrases
        ]
        score, specificity = max(phrase_scores, key=lambda item: (item[0], item[1]))
        scored_with_specificity.append((action, score, specificity))
    stop_score = _stop_command_score(tokens)
    if stop_score > 0.0:
        scored_with_specificity = [
            (
                (action, max(score, stop_score), max(specificity, 1))
                if action == "stop"
                else (action, score, specificity)
            )
            for action, score, specificity in scored_with_specificity
        ]
    scored_with_specificity.sort(
        key=lambda item: (item[1], item[2], item[0]),
        reverse=True,
    )
    return [(action, score) for action, score, _ in scored_with_specificity]


def extract_target(normalized: str) -> tuple[str | None, str | None, str | None]:
    """Extrae (object_class, color, frase_canonica) de la transcripcion.

    La frase canonica es la forma que el parser cerrado entiende, p.ej.
    "la pelota naranja", para construir un comando dirigido a objeto.
    """

    tokens = normalized.split()
    token_set = set(tokens)
    raw_color = next((c for c in COLOR_VOCAB if c in token_set), None)
    color = _CANONICAL_COLOR.get(raw_color, raw_color) if raw_color else None
    object_class = None
    for candidate, synonyms in OBJECT_VOCAB.items():
        if any(syn in token_set for syn in synonyms):
            object_class = candidate
            break
    if object_class is None:
        return None, color, None
    phrase = OBJECT_DISPLAY[object_class]
    if raw_color:
        phrase = f"{phrase} {raw_color}"
    return object_class, color, phrase


@dataclass(frozen=True)
class Interpretation:
    normalized_text: str
    action: str | None
    confidence: float
    decision: str  # "execute" | "confirm" | "clarify"
    canonical_command: str | None = None
    description: str | None = None
    target_object: str | None = None
    target_color: str | None = None
    runners_up: tuple[tuple[str, float], ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, object]:
        return {
            "normalized_text": self.normalized_text,
            "action": self.action,
            "confidence": round(self.confidence, 3),
            "decision": self.decision,
            "canonical_command": self.canonical_command,
            "description": self.description,
            "target_object": self.target_object,
            "target_color": self.target_color,
            "runners_up": [list(item) for item in self.runners_up],
        }


def interpret(text: str, *, rule_action: str | None = None) -> Interpretation:
    """Interpreta una transcripcion en una decision sobre el contrato de acciones.

    Si el parser cerrado ya entendio (`rule_action` valido y != 'unknown'), se
    confia en el (decision=execute). Si no, se usa coincidencia difusa y se decide
    ejecutar/confirmar/aclarar segun la confianza.
    """

    normalized = normalize_transcript(text)
    object_class, color, object_phrase = extract_target(normalized)
    negated = _has_leading_negation(normalized.split())

    if rule_action and rule_action != "unknown":
        return Interpretation(
            normalized_text=normalized,
            action=rule_action,
            confidence=1.0,
            decision="execute",
            canonical_command=CANONICAL_COMMANDS.get(rule_action),
            description=ACTION_DESCRIPTIONS.get(rule_action),
            target_object=object_class,
            target_color=color,
        )

    ranked = score_intents(normalized)
    if not ranked or ranked[0][1] <= 0.0:
        return Interpretation(normalized, None, 0.0, "clarify")
    top_action, top_score = ranked[0]
    runners = tuple(ranked[1:3])

    if object_phrase and _object_approach_hint(normalized):
        action = "find_visual_target"
        decision = _maybe_demote("execute", action, negated)
        canonical = OBJECT_DIRECTED_TEMPLATES[action].format(obj=object_phrase)
        return Interpretation(
            normalized_text=normalized,
            action=action,
            confidence=0.94,
            decision=decision,
            canonical_command=canonical,
            description=ACTION_DESCRIPTIONS.get(action),
            target_object=object_class,
            target_color=color,
            runners_up=runners,
        )

    if object_phrase:
        score_by_action = dict(ranked)
        object_action_order = tuple(OPTIONAL_OBJECT_TEMPLATES) + tuple(
            OBJECT_DIRECTED_TEMPLATES
        )
        object_candidates = [
            (action, score_by_action.get(action, 0.0), index)
            for index, action in enumerate(object_action_order)
            if score_by_action.get(action, 0.0) >= CONFIRM_THRESHOLD
        ]
        if object_candidates:
            object_action, object_score, _ = max(
                object_candidates,
                key=lambda item: (item[1], -item[2]),
            )
            if object_score >= top_score or (
                top_action in _SPATIAL_ACTIONS and object_score >= EXECUTE_THRESHOLD
            ):
                decision = "execute" if object_score >= EXECUTE_THRESHOLD else "confirm"
                decision = _maybe_demote(decision, object_action, negated)
                templates = (
                    OPTIONAL_OBJECT_TEMPLATES
                    if object_action in OPTIONAL_OBJECT_TEMPLATES
                    else OBJECT_DIRECTED_TEMPLATES
                )
                canonical = templates[object_action].format(obj=object_phrase)
                return Interpretation(
                    normalized_text=normalized,
                    action=object_action,
                    confidence=round(object_score, 3),
                    decision=decision,
                    canonical_command=canonical,
                    description=ACTION_DESCRIPTIONS.get(object_action),
                    target_object=object_class,
                    target_color=color,
                    runners_up=runners,
                )

    if top_action in OPTIONAL_OBJECT_TEMPLATES and object_phrase:
        decision = "execute" if top_score >= EXECUTE_THRESHOLD else "confirm"
        decision = _maybe_demote(decision, top_action, negated)
        canonical = OPTIONAL_OBJECT_TEMPLATES[top_action].format(obj=object_phrase)
        return Interpretation(
            normalized_text=normalized,
            action=top_action,
            confidence=round(top_score, 3),
            decision=decision,
            canonical_command=canonical,
            description=ACTION_DESCRIPTIONS.get(top_action),
            target_object=object_class,
            target_color=color,
            runners_up=runners,
        )

    # Verbo dirigido a objeto (empuja/coge/pulsa/busca/inspecciona): construir el
    # comando canonico CON el objeto extraido. Si no hay objeto, pedirlo.
    if top_action in OBJECT_DIRECTED_TEMPLATES:
        if object_phrase:
            decision = "execute" if top_score >= EXECUTE_THRESHOLD else "confirm"
            decision = _maybe_demote(decision, top_action, negated)
            canonical = OBJECT_DIRECTED_TEMPLATES[top_action].format(obj=object_phrase)
            return Interpretation(
                normalized_text=normalized,
                action=top_action,
                confidence=round(top_score, 3),
                decision=decision,
                canonical_command=canonical,
                description=ACTION_DESCRIPTIONS.get(top_action),
                target_object=object_class,
                target_color=color,
                runners_up=runners,
            )
        # Verbo claro pero sin objeto: pedir sobre que objeto actuar.
        if top_score >= CONFIRM_THRESHOLD:
            return Interpretation(
                normalized_text=normalized,
                action=top_action,
                confidence=round(top_score, 3),
                decision="confirm",
                description=ACTION_DESCRIPTIONS.get(top_action),
                runners_up=runners,
            )
        return Interpretation(normalized, None, round(top_score, 3), "clarify")

    # El parser cerrado no acepto un destino. Una raiz de navegacion sola
    # (incluidas las deformaciones ASR normalizadas a "ve a") no es ejecutable.
    if top_action == "go_to_pose":
        return Interpretation(
            normalized,
            None,
            round(top_score, 3),
            "clarify",
            runners_up=runners,
        )

    # "Abre la pinza" es explicito; "suelta/deja" sin objeto necesita aclaracion.
    if top_action == "gripper_open" and _OBJECT_RELEASE_WORDS.intersection(
        normalized.split()
    ):
        return Interpretation(
            normalized_text=normalized,
            action=top_action,
            confidence=round(top_score, 3),
            decision="confirm",
            description=ACTION_DESCRIPTIONS.get(top_action),
            runners_up=runners,
        )

    if top_score >= EXECUTE_THRESHOLD:
        decision = "execute"
    elif top_score >= CONFIRM_THRESHOLD:
        decision = "confirm"
    else:
        decision = "clarify"
    decision = _maybe_demote(decision, top_action, negated)
    return Interpretation(
        normalized_text=normalized,
        action=top_action if decision != "clarify" else None,
        confidence=round(top_score, 3),
        decision=decision,
        canonical_command=(
            CANONICAL_COMMANDS.get(top_action) if decision != "clarify" else None
        ),
        description=(
            ACTION_DESCRIPTIONS.get(top_action) if decision != "clarify" else None
        ),
        target_object=object_class,
        target_color=color,
        runners_up=runners,
    )
