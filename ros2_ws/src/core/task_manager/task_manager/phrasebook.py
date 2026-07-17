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
    "Recibido. Inicio la maniobra con control de seguridad y te aviso al acabar.",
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
    "Puedo recorrer el laboratorio, vigilar la sala y echarte una mano con el brazo.",
    "Se desplazarme a puntos conocidos, sacar fotos, inspeccionar objetos y avisarte "
    "de lo que detecto.",
    "Puedo acercarme a objetos, hacerles una foto, empujar suave o coger con la pinza "
    "cuando es seguro.",
    "Navego, observo con la camara y manipulo objetos ligeros si el entorno esta "
    "despejado y confirmado.",
)

INFO: tuple[str, ...] = (
    "Estoy junto a la zona de trabajo, a la espera de tus indicaciones.",
    "Ahora mismo no tengo tarea activa; dime que hacemos y me pongo a ello.",
    "Te resumo: se donde estoy, que puedo hacer aqui y estoy listo para la siguiente "
    "orden.",
    "En espera y atento. Quieres que te diga que objetos veo o que tareas hay aqui?",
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
    "Prefiero no hacerlo en este estado; puedo darte el estado o esperar a que sea "
    "seguro.",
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
    "Veo {label} {position}. Si quieres, me acerco, le hago una foto o lo inspecciono.",
    "He encontrado {label} {position}. Que prefieres, que lo fotografie o que lo revise?",
    "Localizado: {label} {position}. Cuando digas, voy hacia el con cuidado.",
    "Por aqui hay {label} {position}. Puedo aproximarme despacio y mostrartelo.",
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
