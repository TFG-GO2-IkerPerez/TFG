"""Frases de voz del robot: variadas, naturales y contextuales. Puro, sin deps.

Objetivo: que el robot no repita siempre la misma frase y suene interactivo en lo
que hace, ve y puede ofrecer. Modulo sin dependencias (solo stdlib) para que lo
puedan consumir tanto la capa de ejecucion (build_outcome_message) como el
DialogueManager del gateway, sin acoplar paquetes pesados.

Seleccion determinista pero variada: `pick(frases, key=...)` elige por un hash
estable de la clave (texto de la orden o contador de turno). Misma clave -> misma
frase (estable para tests); claves distintas -> variedad natural en la sesion.

Estilo: ASCII (sin tildes ni enes), texto plano apto para Piper, sin emojis.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import hashlib

# Acciones cuya confirmacion NO debe anunciar finalizacion: terminan por
# action_state/odometria y solo confirman que la orden entro al runtime. Debe
# reflejar LONG_RUNNING_RUNTIME_ACTIONS del gateway (anti-drift documentado).
LONG_RUNNING_CONFIRMATION_ACTIONS: frozenset[str] = frozenset(
    {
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
)

# Variantes genericas de confirmacion para acciones LARGAS: confirman entrada al
# runtime, nunca llegada/finalizacion. Reutilizables para cualquier accion larga.
LONG_RUNNING_CONFIRMATIONS: tuple[str, ...] = (
    "Orden recibida: me pongo en marcha y te aviso cuando termine.",
    "Recibido. Empiezo ahora y te aviso cuando termine.",
    "En marcha con la orden. Sigo el plan con cuidado y te confirmo al terminar.",
    "Orden aceptada: empiezo ya y te mantengo al tanto hasta el final.",
)

# Variantes para despachos breves. Incluso cuando la operacion suele ser inmediata,
# este mensaje solo confirma recepcion; la finalizacion la anuncia action_state.
IMMEDIATE_CONFIRMATIONS: tuple[str, ...] = (
    "Recibido. Me ocupo ahora y te confirmo el resultado enseguida.",
    "De acuerdo. Empiezo con ello y te aviso cuando este listo.",
    "Entendido. Voy a hacerlo y te cuento el resultado al terminar.",
    "Orden recibida. Me pongo con la tarea y te mantengo informado.",
)

# Small reusable sentence families. Callers provide the factual context; these
# templates only vary how it is expressed.
INTENT_ACKNOWLEDGEMENTS: tuple[str, ...] = (
    "He entendido que quieres {intent}.",
    "De acuerdo: la tarea es {intent}.",
    "Recibido: me pides {intent}.",
)

NEXT_ACTION_OFFERS: tuple[str, ...] = (
    "Puedes {action}.",
    "Cuando quieras, puedes {action}.",
    "Si lo necesitas, puedes {action}.",
)

BLOCKED_RESPONSES: tuple[str, ...] = (
    "No puedo hacerlo ahora. {explanation} {next_action}",
    "Ahora no puedo seguir con esa orden. {explanation} {next_action}",
    "Tengo que dejar esa tarea en pausa. {explanation} {next_action}",
)

COMPLETED_STATE_RESPONSES: tuple[str, ...] = (
    "He completado la tarea de {intent}. {next_action}",
    "He terminado la tarea de {intent}. {next_action}",
    "Ya he acabado de {intent}. {next_action}",
)

_ACTION_INTENTS: dict[str, str] = {
    "move_forward": "avanzar",
    "move_backward": "retroceder",
    "turn_left": "girar a la izquierda",
    "turn_right": "girar a la derecha",
    "approach_marker": "acercarme al marcador",
    "return_home": "volver a la zona segura",
    "find_visual_target": "buscar el objetivo visual",
    "patrol_route": "recorrer la ruta de vigilancia",
    "patrol_hazardous_zones": "revisar las zonas de riesgo",
    "explore_environment": "explorar el entorno",
    "guided_demo_route": "hacer el recorrido guiado",
    "continue_guided_route": "seguir con el recorrido guiado",
    "push_object": "dar un empujon suave al objeto",
    "grasp_object": "coger el objeto con cuidado",
    "press_button": "pulsar el boton",
    "take_snapshot": "hacer una foto",
    "status": "conocer mi situacion actual",
    "report_status": "conocer mi situacion actual",
    "stop": "detenerme",
    "emergency_stop": "aplicar la parada de emergencia",
    "emergency_abort_to_safe_zone": "detener la tarea y volver a la zona segura",
    "arm_ready": "preparar el brazo",
    "arm_stow": "recoger el brazo",
    "gripper_open": "abrir la pinza",
    "gripper_close": "cerrar la pinza",
    "inspect": "inspeccionar el objetivo",
    "inspect_marker": "inspeccionar el marcador",
    "pick_marker_object": "recoger el objeto indicado por el marcador",
}

_TARGETED_ACTIONS = {
    "go_to_pose": "ir hacia {target}",
    "approach_marker": "acercarme hasta {target}",
    "go_to_charging_station": "ir a la zona de carga",
    "inspect_hazard_zone": "inspeccionar {target}",
}

_ENTITY_LABELS = {
    "safe_zone": "la zona segura",
    "charging_station": "la zona de carga",
    "home": "la zona segura",
    "base": "la base del robot",
    "arm": "el brazo",
    "camera": "la camara",
    "system": "el sistema",
}

_ENTITY_WORDS = {
    "aruco": "marcador",
    "goal": "destino",
    "marker": "marcador",
    "point": "punto",
    "pose": "posicion",
    "target": "objetivo",
    "waypoint": "punto",
    "zone": "zona",
}

_NEXT_ACTION_LABELS = {
    "ask_goal": "indicarme un destino",
    "continue_guided_route": "pedirme que siga el recorrido",
    "new_task": "indicarme otra tarea",
    "report_status": "preguntarme como va la tarea",
    "reset_session": "revisar el entorno y reiniciar la sesion",
    "retry_safe": "probar de nuevo cuando sea seguro",
    "return_home": "pedirme que vuelva a la zona segura",
    "safe_alternatives": "pedirme una alternativa segura",
    "stop": "pedirme que pare",
    "take_snapshot": "pedirme una foto",
}

_STATUS_ACTIONS = {"status", "report_status"}
_PHOTO_ACTIONS = {"take_snapshot"}
_INSPECTION_ACTIONS = {"inspect", "inspect_marker", "inspect_hazard_zone"}
_APPROACH_ACTIONS = {
    "approach_marker",
    "find_visual_target",
}
_EXPLORATION_ACTIONS = {"explore_environment"}
_GUIDED_ROUTE_ACTIONS = {"guided_demo_route", "continue_guided_route"}

_GENERIC_PUBLIC_MESSAGES = {
    "accion completada.",
    "accion en curso.",
    "estado actualizado.",
    "tarea completada.",
}

_COMPLETION_CLAIM_MARKERS = (
    "acabado",
    "captura guardada",
    "completad",
    "foto esta lista",
    "foto guardada",
    "he llegado",
    "he alcanzado",
    "imagen guardada",
    "terminad",
    "ya estoy en",
    "ya esta hecha",
    "ya esta listo",
)

_INTERNAL_ENTITY_MARKERS = (
    "/",
    "=",
    "action_id",
    "command_id",
    "goal_frame",
    "nav2",
    "operator_",
    "runtime",
    "slot_",
    "tfg_",
)

_PHASE_PROGRESS = {
    "accepted": "Estoy preparando la tarea y comprobando que puedo continuar.",
    "dispatching": "Estoy poniendo la orden en marcha de forma controlada.",
    "observing": "Estoy revisando el entorno antes de actuar.",
    "navigating": "Estoy avanzando hacia el destino y comprobando el recorrido.",
    "dwell": "Estoy haciendo una pausa breve en el punto actual.",
    "preempting": "Estoy deteniendo la tarea activa de forma controlada.",
    "interacting": "Estoy realizando la interaccion con cuidado.",
    "reaching": "Estoy acercando el brazo al objetivo.",
    "pushing": "Estoy aplicando un empujon suave.",
    "pressing": "Estoy pulsando el boton con suavidad.",
    "releasing_button": "Estoy retirando el brazo del boton.",
    "closing_gripper": "Estoy cerrando la pinza con suavidad.",
    "lifting": "Estoy elevando el objeto despacio.",
    "holding": "Estoy manteniendo el objeto estable.",
    "lowering": "Estoy bajando el objeto despacio.",
    "opening_gripper": "Estoy abriendo la pinza.",
    "retracting": "Estoy recogiendo el brazo.",
}

# --- Familias conversacionales (para el DialogueManager) ---

GREETINGS: tuple[str, ...] = (
    "Hola, ya estoy en marcha. Sistema listo, que te apetece hacer hoy?",
    "Buenas, soy tu asistente de laboratorio. Por donde empezamos?",
    "Encantado de verte. Dime que necesitas y lo preparamos de forma segura.",
    "Hola. Estoy atento; quieres que revise la zona o te explique que se hacer?",
)

SYSTEM_READY: tuple[str, ...] = (
    "Sistema preparado. Que te apetece hacer hoy?",
    "Todo listo por aqui. Dime una tarea o pideme que te cuente mis capacidades.",
    "Preparado y a la espera. Por donde quieres que empecemos?",
    "Listo para colaborar. Te propongo una tarea o eliges tu?",
)

CAPABILITIES: tuple[str, ...] = (
    "Puedo consultar datos confirmados, hacer fotos e inspeccionar sin contacto. "
    "El movimiento y el brazo dependen del perfil activo y de que la zona sea segura.",
    "Puedo decirte que objetos tengo localizados y distinguir entre fotografiarlos, "
    "inspeccionarlos o acercarme sin tocarlos.",
    "Puedo informar, observar y preparar tareas. Antes de moverme o usar el brazo, "
    "compruebo que esa accion este disponible.",
    "Pideme una foto, una inspeccion o los objetos localizados. Si el movimiento esta "
    "habilitado, tambien puedo acercarme a un objetivo concreto.",
)

INFO: tuple[str, ...] = (
    "Puedo resumirte la tarea activa, la posicion confirmada o los objetos "
    "localizados. Dime que dato necesitas.",
    "Puedo consultar la actividad actual sin iniciar ningun movimiento.",
    "Pideme los datos disponibles, los objetos localizados o las tareas habilitadas.",
    "Puedo decirte que esta confirmado ahora y separar observacion de movimiento.",
)

SCAN_FIRST_PROMPTS: tuple[str, ...] = (
    "Dejame mirar alrededor primero; doy una vuelta y te cuento que hay.",
    "Antes de tocar nada hago un barrido: giro despacio y te digo lo que veo.",
    "Primero reconozco la zona con una vuelta completa y luego elegimos por donde ir.",
    "Voy a girar para ver que me rodea; en un momento te digo con que podemos trabajar.",
)

BLOCKED_ALTERNATIVES: tuple[str, ...] = (
    "Ahora no es seguro hacer eso, pero puedo sacarte una foto o inspeccionarlo sin "
    "contacto.",
    "Prefiero no hacerlo ahora; puedo hacer una foto o esperar a que la zona sea "
    "segura.",
    "Eso queda bloqueado por seguridad. Te ofrezco una alternativa de solo lectura.",
    "No puedo con esa accion ahora; dime y la cambio por algo seguro como observar o "
    "informar.",
)

COMPLETIONS: tuple[str, ...] = (
    "Tarea completada. Estoy libre para lo que necesites a continuacion.",
    "Mision cumplida sin problemas. Aqui me tienes para lo que sigue.",
    "Listo, eso ya esta. Dime cual es el siguiente paso.",
    "He terminado y todo salio bien. Que hacemos ahora?",
)

# Plantillas con marcadores: el llamante rellena {label}/{position}/{options}.
OBJECT_DISCOVERED: tuple[str, ...] = (
    "Veo {label} {position}. Puedo hacer una foto, revisar sus detalles o acercarme "
    "sin tocarlo.",
    "He localizado {label} {position}. Dime si quieres una imagen, una inspeccion o "
    "que reduzca la distancia.",
    "Tengo localizado {label} {position}. Puedo observarlo desde aqui o acercarme "
    "con cuidado.",
    "Detecto {label} {position}. Una foto guarda la imagen; una inspeccion describe "
    "lo observado; acercarme implica movimiento.",
)

AMBIGUOUS: tuple[str, ...] = (
    "Veo varias que encajan; cual quieres, {options}?",
    "Hay mas de una opcion. Para no equivocarme, prefieres {options}?",
    "Antes de moverme, confirmame cual: {options}.",
    "Puedo ir a por cualquiera, pero necesito que elijas: {options}.",
)

# Cuando la voz no se entiende bien (ASR/parser): pedir repeticion con tacto.
DID_NOT_UNDERSTAND: tuple[str, ...] = (
    "No te he entendido del todo. Puedes repetirlo de otra forma?",
    "Perdona, no me ha quedado claro. Me lo dices otra vez, mas despacio?",
    "No estoy seguro de lo que necesitas. Puedes reformularlo?",
    "Eso no lo he captado bien. Puedes decirlo con otras palabras?",
    "No me ha llegado bien. Dimelo con una orden corta, por ejemplo 'saca una foto'.",
)

# Plantilla para PEDIR CONFIRMACION de una orden interpretada con dudas. {action}
# es una descripcion en lenguaje natural de lo que el robot cree que le piden.
CONFIRM_REQUEST: tuple[str, ...] = (
    "Creo que quieres que {action}. Lo confirmas? Di si o no.",
    "Entiendo {action}. Procedo? Dime si o no.",
    "Me ha parecido que pides {action}. Es correcto?",
    "Voy a interpretar eso como {action}. Te parece bien?",
)

# Reconocimiento breve mientras prepara/ejecuta (acks naturales).
ACKNOWLEDGEMENTS: tuple[str, ...] = (
    "Voy a ello.",
    "Entendido, lo preparo.",
    "Marchando, un momento.",
    "De acuerdo, me pongo con ello.",
    "Recibido, lo hago.",
)

# Cuando el usuario confirma (di si) una orden interpretada con dudas: arrancar.
CONFIRM_PROCEED: tuple[str, ...] = (
    "Perfecto, procedo entonces.",
    "Genial, lo hago ahora.",
    "De acuerdo, en marcha.",
    "Estupendo, me pongo con ello.",
)

# Cuando el usuario cancela o niega (di no, "deja eso", "no hagas nada"): parar sin
# ejecutar y quedar a la espera. Tono tranquilo, sin reproche.
STAND_DOWN: tuple[str, ...] = (
    "De acuerdo, no hago nada. Me quedo a la espera.",
    "Entendido, lo dejo. Dime que prefieres en su lugar.",
    "Vale, cancelo eso. Sigo aqui cuando me necesites.",
    "Perfecto, no sigo con ello. Quieres que haga otra cosa?",
)

FAREWELL: tuple[str, ...] = (
    "Hasta luego, quedo en espera por si me necesitas.",
    "Listo, me quedo atento. Avisame cuando quieras seguir.",
    "Cuando quieras retomamos. Aqui estare.",
    "Perfecto, descanso en modo espera. Hasta pronto.",
)

# Ofertas contextuales por tipo de objeto: que puede hacer el robot con lo que ve.
# Coherente con las affordances conservadoras (mobiliario/baliza no se manipula).
OBJECT_OFFERS: dict[str, tuple[str, ...]] = {
    "ball": (
        "Es una pelota: puedo empujarla con suavidad, hacerle una foto o inspeccionarla.",
        "Veo una pelota. Quieres que le de un empuje suave, la fotografie o la revise?",
    ),
    "bottle": (
        "Una botella: puedo cogerla con cuidado, fotografiarla o inspeccionarla.",
        "Hay una botella. Te la cojo con la pinza, le hago una foto o la inspecciono?",
    ),
    "box": (
        "Una caja: puedo acercarme, fotografiarla o inspeccionarla sin tocarla.",
        "Veo una caja. La inspecciono o le saco una foto?",
    ),
    "button": (
        "Un boton: puedo pulsarlo con un toque suave, fotografiarlo o inspeccionarlo.",
        "Hay un boton. Quieres que lo pulse, lo fotografie o lo revise?",
    ),
    "cone": (
        "Un cono de baliza: puedo acercarme, fotografiarlo o inspeccionarlo.",
        "Veo un cono. Me acerco, le hago una foto o lo inspecciono?",
    ),
    "backpack": (
        "Una mochila: puedo acercarme, fotografiarla o, si se valida, cogerla.",
        "Hay una mochila. La fotografio, me acerco o la cojo cuando este validado?",
    ),
    "chair": (
        "Una silla: puedo acercarme, fotografiarla o inspeccionarla.",
        "Veo una silla. Me acerco para verla mejor o le saco una foto?",
    ),
    "cup": (
        "Una taza: puedo acercarme, fotografiarla o inspeccionarla.",
        "Hay una taza. La inspecciono de cerca o le hago una foto?",
    ),
    "person": (
        "Hay una persona: puedo saludar o conversar; no me acerco ni la toco sin permiso.",
        "Veo a una persona. Puedo charlar contigo; no invado su espacio sin consentimiento.",
    ),
}
_DEFAULT_OFFER = (
    "Veo el objeto: puedo acercarme, hacerle una foto o inspeccionarlo.",
    "Lo tengo a la vista. Me acerco, lo fotografio o lo inspecciono?",
)


def stable_index(key: object, n: int) -> int:
    """Indice determinista en [0, n) a partir de una clave str o int.

    Usa sha1 (estable entre procesos, a diferencia de hash()). Una clave int se
    usa directamente como contador rotatorio.
    """

    if n <= 0:
        return 0
    if isinstance(key, int):
        return key % n
    digest = hashlib.sha1(str(key).encode("utf-8")).hexdigest()
    return int(digest, 16) % n


def pick(phrasings: tuple[str, ...], *, key: object) -> str:
    if not phrasings:
        return ""
    return phrasings[stable_index(key, len(phrasings))]


def humanize_entity(value: object, *, fallback: str = "el objetivo indicado") -> str:
    """Convert a closed technical label into short public Spanish."""

    text = " ".join(str(value or "").strip().split())
    lowered = text.lower()
    if not text or len(text) > 80:
        return fallback
    if any(marker in lowered for marker in _INTERNAL_ENTITY_MARKERS):
        return fallback
    if lowered in _ENTITY_LABELS:
        return _ENTITY_LABELS[lowered]

    identifier_like = "_" in lowered or "-" in lowered
    if identifier_like:
        words = lowered.replace("-", "_").split("_")
        translated: list[str] = []
        for word in words:
            if word.isdigit():
                translated.append(word)
            elif word in _ENTITY_WORDS:
                translated.append(_ENTITY_WORDS[word])
            else:
                return fallback
        lowered = " ".join(translated)

    articles = {
        "destino": "el",
        "marcador": "el",
        "objetivo": "el",
        "punto": "el",
        "posicion": "la",
        "zona": "la",
    }
    first_word = lowered.split()[0]
    if first_word in {"el", "la", "los", "las", "un", "una"}:
        return lowered
    article = articles.get(first_word)
    return f"{article} {lowered}" if article else lowered


def action_intent(action_value: object, *, target: object = None) -> str:
    """Describe a command intent without exposing enum or runtime identifiers."""

    action = str(action_value or "").strip().lower()
    targeted = _TARGETED_ACTIONS.get(action)
    if targeted:
        target_label = humanize_entity(target, fallback="el destino indicado")
        return targeted.format(target=target_label)
    return _ACTION_INTENTS.get(action, "realizar la tarea solicitada")


def acknowledge_intent(intent: str, progress: str, *, key: object) -> str:
    acknowledgement = pick(INTENT_ACKNOWLEDGEMENTS, key=key).format(intent=intent)
    return f"{acknowledgement} {progress}".strip()


def next_action_offer(
    actions: Sequence[object] | None,
    *,
    key: object,
    default: str,
) -> str:
    action_label = None
    if actions is not None and not isinstance(actions, (str, bytes)):
        for action in actions:
            action_label = _NEXT_ACTION_LABELS.get(str(action or "").strip().lower())
            if action_label:
                break
    return pick(NEXT_ACTION_OFFERS, key=key).format(action=action_label or default)


def blocked_response(
    explanation: str,
    next_action: str,
    *,
    key: object,
) -> str:
    return pick(BLOCKED_RESPONSES, key=key).format(
        explanation=explanation,
        next_action=next_action,
    )


def _public_result_detail(
    payload: Mapping[str, object], *, allow_completion: bool
) -> str | None:
    """Select a short public fact, never raw diagnostics or generic filler."""

    for field in ("public_message", "message"):
        text = " ".join(str(payload.get(field) or "").strip().split())
        lowered = text.lower()
        if (
            not text
            or len(text) > 480
            or lowered in _GENERIC_PUBLIC_MESSAGES
            or any(marker in lowered for marker in _INTERNAL_ENTITY_MARKERS)
            or (
                not allow_completion
                and any(marker in lowered for marker in _COMPLETION_CLAIM_MARKERS)
            )
        ):
            continue
        return text if text.endswith((".", "?", "!")) else f"{text}."
    return None


def _default_next_action(phase: str, action: str) -> str:
    if phase == "completed":
        if action in _PHOTO_ACTIONS:
            return "pedirme que inspeccione el mismo objetivo"
        if action in _INSPECTION_ACTIONS:
            return "pedirme una foto del objetivo"
        if action in _APPROACH_ACTIONS:
            return "pedirme una foto desde la nueva posicion"
        return "indicarme otra tarea"
    if phase == "failed":
        if action in _STATUS_ACTIONS:
            return "volver a preguntarme dentro de unos segundos"
        if action in _PHOTO_ACTIONS:
            return "pedirme que repita la foto"
        if action in _INSPECTION_ACTIONS:
            return "indicarme otro objetivo para revisar"
        if action in _APPROACH_ACTIONS:
            return "indicarme otro objetivo o pedirme que mire alrededor"
        return "indicarme una alternativa concreta"
    return {
        "blocked": "pedirme una alternativa segura",
        "canceled": "indicarme otra tarea",
        "awaiting_choice": "indicarme como quieres continuar",
        "idle": "indicarme una tarea",
    }.get(phase, "preguntarme como va la tarea")


def _completed_response(
    *,
    action: str,
    intent: str,
    detail: str | None,
    next_action: str,
    key: object,
) -> str:
    if action in _STATUS_ACTIONS:
        result = detail or (
            "La consulta ha terminado, pero no hay datos confirmados que describir."
        )
    elif action in _PHOTO_ACTIONS:
        result = detail or "La foto esta lista."
        if detail and not any(
            token in detail.lower() for token in ("foto", "imagen", "captura")
        ):
            result = f"La foto esta lista. {detail}"
    elif action in _INSPECTION_ACTIONS:
        result = detail or f"He terminado de {intent}."
        if detail and not any(
            token in detail.lower()
            for token in ("inspeccion", "inspeccionado", "revis")
        ):
            result = f"La inspeccion ha terminado. {detail}"
    elif action in _APPROACH_ACTIONS:
        result = detail or f"He terminado de {intent}."
    elif action in _EXPLORATION_ACTIONS:
        result = detail or "He terminado de recorrer el entorno."
    elif action in _GUIDED_ROUTE_ACTIONS:
        result = detail or "El recorrido guiado ha terminado."
    elif action == "stop":
        result = "La parada esta confirmada."
    elif action == "emergency_abort_to_safe_zone":
        result = "La tarea anterior esta detenida y he llegado a la zona segura."
    else:
        return pick(COMPLETED_STATE_RESPONSES, key=key).format(
            intent=intent,
            next_action=next_action,
        )
    return f"{result} {next_action}".strip()


def _action_progress(action: str, phase: str) -> str | None:
    if action in _STATUS_ACTIONS:
        return "Estoy consultando los datos disponibles."
    if action in _PHOTO_ACTIONS:
        return "Estoy preparando la camara y la captura."
    if action in _INSPECTION_ACTIONS:
        return "Estoy observando el objetivo sin tocarlo."
    if action in _APPROACH_ACTIONS and phase == "navigating":
        return "Estoy acercandome al objetivo sin tocarlo."
    if action in _EXPLORATION_ACTIONS:
        if phase == "dwell":
            return "Estoy observando esta zona antes de continuar el recorrido."
        return "Estoy recorriendo el entorno y comprobando lo que encuentro."
    if action in _GUIDED_ROUTE_ACTIONS:
        return "Estoy recorriendo el siguiente tramo de la demostracion."
    if action == "stop":
        return "Estoy aplicando la parada y esperando su confirmacion."
    if action == "emergency_abort_to_safe_zone":
        if phase == "navigating":
            return "Estoy volviendo a la zona segura."
        return "Estoy deteniendo la tarea activa antes de volver a la zona segura."
    return _PHASE_PROGRESS.get(phase)


def action_state_response(
    state: Mapping[str, object] | None,
    *,
    key: object | None = None,
    blocked_explanation: str | None = None,
    blocked_next_action: str | None = None,
) -> str:
    """Describe action progress truthfully from the public action-state contract."""

    payload = state if isinstance(state, Mapping) else {}
    phase = str(payload.get("phase") or "idle").strip().lower()
    action = str(payload.get("action") or "none").strip().lower()
    goal = payload.get("goal_label")
    if goal is None and action in _TARGETED_ACTIONS:
        candidate = str(payload.get("target") or "").strip().lower()
        if candidate not in {"", "arm", "base", "system"}:
            goal = candidate
    intent = action_intent(action, target=goal)
    response_key = (
        key
        if key is not None
        else "|".join(
            (
                str(payload.get("action_id") or "none"),
                action,
                phase,
                str(goal or "none"),
            )
        )
    )
    suggested = payload.get("suggested_next_actions")
    suggested_actions = (
        suggested
        if isinstance(suggested, Sequence) and not isinstance(suggested, (str, bytes))
        else None
    )
    next_action = next_action_offer(
        suggested_actions,
        key=f"{response_key}:next",
        default=_default_next_action(phase, action),
    )
    public_detail = _public_result_detail(
        payload,
        allow_completion=phase == "completed",
    )

    if phase == "completed":
        return _completed_response(
            action=action,
            intent=intent,
            detail=public_detail,
            next_action=next_action,
            key=response_key,
        )

    if phase == "blocked":
        explanation = (
            blocked_explanation
            or "Falta una condicion segura para continuar con esa tarea."
        )
        return blocked_response(
            explanation,
            blocked_next_action or next_action,
            key=response_key,
        )

    if phase == "failed":
        if action == "stop":
            return (
                "La parada no esta confirmada. No des otra orden de movimiento; "
                "comprueba que el robot este quieto."
            )
        if action == "emergency_abort_to_safe_zone":
            return (
                "No puedo confirmar que el robot haya llegado a la zona segura. "
                "No des otra orden de movimiento; comprueba que el robot este quieto."
            )
        if public_detail:
            return f"{public_detail} {next_action}".strip()
        return f"No he podido seguir con la tarea de {intent}. " f"{next_action}"

    if phase == "canceled":
        if action == "stop":
            return public_detail or (
                "Me he detenido y la tarea anterior queda cancelada. "
                "Puedes indicarme otra tarea."
            )
        if action == "emergency_abort_to_safe_zone":
            return (
                "La vuelta a la zona segura se ha cancelado. "
                "No puedo confirmar que el robot haya llegado."
            )
        if action in _GUIDED_ROUTE_ACTIONS:
            return (
                "He cancelado el recorrido guiado. No avanzare al siguiente punto. "
                f"{next_action}"
            )
        return (
            f"He cancelado la tarea de {intent}. No voy a continuar con ella. "
            f"{next_action}"
        )

    if phase == "emergency_stopped":
        return (
            "La tarea se ha detenido por una parada de emergencia. "
            "Revisa el entorno antes de dar otra orden."
        )

    if phase == "awaiting_choice":
        if action in _GUIDED_ROUTE_ACTIONS:
            return (
                "El recorrido esta en pausa. Di 'siguiente' para continuar o "
                "'cancela la demostracion' para terminarlo."
            )
        return f"Necesito que elijas el siguiente paso antes de seguir. {next_action}"

    if phase == "idle":
        return f"No tengo ninguna tarea activa. {next_action}"

    progress = _action_progress(action, phase)
    if progress is None:
        return "No puedo confirmar el progreso actual. Preguntame como va la tarea."
    acknowledgement = pick(INTENT_ACKNOWLEDGEMENTS, key=response_key).format(
        intent=intent
    )
    return f"{acknowledgement} {progress} {next_action}"


def execution_confirmation(
    action_value: str,
    *,
    key: object,
    canonical: str | None = None,
    long_running: bool | None = None,
) -> str:
    """Confirmacion variada de ejecucion, preservando el estilo de la accion.

    Si `canonical` (la frase especifica de la accion) se aporta, entra como una
    variante mas: a veces el robot dice la frase concreta y a veces una generica
    del mismo estilo. Para acciones largas, todas las variantes confirman entrada
    al runtime y NUNCA anuncian finalizacion.
    """

    if long_running is None:
        long_running = action_value in LONG_RUNNING_CONFIRMATION_ACTIONS
    base = LONG_RUNNING_CONFIRMATIONS if long_running else IMMEDIATE_CONFIRMATIONS
    variants = (canonical, *base) if canonical else base
    return pick(variants, key=key)


def greeting(*, key: object) -> str:
    return pick(GREETINGS, key=key)


def system_ready(*, key: object) -> str:
    return pick(SYSTEM_READY, key=key)


def capabilities(*, key: object) -> str:
    return pick(CAPABILITIES, key=key)


def info(*, key: object) -> str:
    return pick(INFO, key=key)


def scan_first_prompt(*, key: object) -> str:
    return pick(SCAN_FIRST_PROMPTS, key=key)


def blocked_alternative(*, key: object) -> str:
    return pick(BLOCKED_ALTERNATIVES, key=key)


def completion(*, key: object) -> str:
    return pick(COMPLETIONS, key=key)


def object_discovered(label: str, position: str, *, key: object) -> str:
    return pick(OBJECT_DISCOVERED, key=key).format(label=label, position=position)


def ambiguous(options: str, *, key: object) -> str:
    return pick(AMBIGUOUS, key=key).format(options=options)


def did_not_understand(*, key: object) -> str:
    return pick(DID_NOT_UNDERSTAND, key=key)


def confirm_request(action: str, *, key: object) -> str:
    return pick(CONFIRM_REQUEST, key=key).format(action=action)


def acknowledge(*, key: object) -> str:
    return pick(ACKNOWLEDGEMENTS, key=key)


def confirm_proceed(*, key: object) -> str:
    """Respuesta tras un 'si' del usuario a una confirmacion: arrancar la orden."""

    return pick(CONFIRM_PROCEED, key=key)


def stand_down(*, key: object) -> str:
    """Respuesta tras un 'no'/cancelacion: no ejecutar y quedar a la espera."""

    return pick(STAND_DOWN, key=key)


def farewell(*, key: object) -> str:
    return pick(FAREWELL, key=key)


def object_offer(object_class: str, *, key: object) -> str:
    """Oferta contextual de acciones para el objeto visto (que puede hacer)."""

    return pick(OBJECT_OFFERS.get(object_class, _DEFAULT_OFFER), key=key)
