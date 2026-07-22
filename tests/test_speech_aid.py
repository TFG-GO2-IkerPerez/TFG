"""Interpretacion de voz a ordenes: normalizacion, fuzzy, confirmacion. Offline.

La parte central del TFG es hablar con el robot: debe entendernos bien y, si duda,
pedir confirmacion en vez de actuar. Estos tests no usan ASR real ni red.
"""

from __future__ import annotations

from intent_parser import CommandAction, RuleIntentParser
from intent_parser.speech_aid import (
    ACTION_DESCRIPTIONS,
    ASR_BIAS_PROMPT,
    CANONICAL_COMMANDS,
    CONFIRM_THRESHOLD,
    EXECUTE_THRESHOLD,
    INTENT_SYNONYMS,
    extract_target,
    interpret,
    normalize_transcript,
    score_intents,
)


def test_normalize_converts_spanish_number_words() -> None:
    assert normalize_transcript("avanza veinte centimetros") == "avanza 20 centimetros"
    assert normalize_transcript("gira treinta y cinco grados") == "gira 35 grados"
    assert normalize_transcript("retrocede cinco") == "retrocede 5"


def test_normalize_strips_fillers_and_accents() -> None:
    assert normalize_transcript("Eh, pues para!") == "para"
    assert normalize_transcript("Acercate") == "acercate"
    assert "robot" in normalize_transcript("oye robot saca una foto")


def test_normalize_fixes_common_mishears() -> None:
    assert normalize_transcript("aborda a zona segura") == "aborta a zona segura"
    assert normalize_transcript("be a la zona segura") == "ve a la zona segura"
    assert normalize_transcript("acercate a la velota") == "acercate a la pelota"


def test_normalize_corrects_only_leading_go_to_mishears() -> None:
    for phrase, expected in (
        ("vea zona segura", "ve a zona segura"),
        ("bea zona segura", "ve a zona segura"),
        ("v a zona segura", "ve a zona segura"),
        ("b a zona segura", "ve a zona segura"),
        ("b a la zona segura", "ve a la zona segura"),
        ("por favor vea zona segura", "ve a zona segura"),
        ("robot por favor b a zona segura", "robot ve a zona segura"),
    ):
        assert normalize_transcript(phrase) == expected

    assert normalize_transcript("inspecciona vea zona segura") == (
        "inspecciona vea zona segura"
    )


def test_clear_commands_execute() -> None:
    for text, action in (
        ("robot para", "stop"),
        ("saca una foto", "take_snapshot"),
        ("explora el laboratorio", "explore_environment"),
        ("vuelve al origen", "return_home"),
        ("abre la pinza", "gripper_open"),
    ):
        result = interpret(text)
        assert result.decision == "execute", (text, result.decision, result.confidence)
        assert result.action == action, (text, result.action)
        assert result.confidence >= EXECUTE_THRESHOLD


def test_misheard_safety_word_still_resolves() -> None:
    result = interpret("aborda a zona segura")
    assert result.action == "emergency_abort_to_safe_zone"
    assert result.decision == "execute"


def test_slightly_off_command_asks_confirmation() -> None:
    result = interpret("abre pinza")  # falta "la"
    assert result.decision == "confirm"
    assert result.action == "gripper_open"
    assert CONFIRM_THRESHOLD <= result.confidence < EXECUTE_THRESHOLD
    assert result.canonical_command == "robot, abre la pinza"
    assert result.description  # frase para "quieres que ...?"


def test_garbage_is_clarified_not_misexecuted() -> None:
    for text in ("haz algo con eso raro", "ponme un cafe", "asdf qwer"):
        result = interpret(text)
        assert result.decision == "clarify", (text, result.action, result.confidence)
        assert result.action is None
        assert result.canonical_command is None


def test_rule_action_is_trusted_over_fuzzy() -> None:
    # Si el parser cerrado ya entendio, se confia en el (autoridad).
    result = interpret("texto raro", rule_action="take_snapshot")
    assert result.decision == "execute"
    assert result.action == "take_snapshot"
    assert result.confidence == 1.0
    # 'unknown' del parser NO se confia: cae al fuzzy.
    assert interpret("asdf", rule_action="unknown").decision == "clarify"


def test_score_intents_ranks_best_first() -> None:
    ranked = score_intents(normalize_transcript("saca una foto"))
    assert ranked[0][0] == "take_snapshot"
    assert ranked[0][1] >= ranked[1][1]


def test_canonical_commands_parse_back_to_their_action() -> None:
    # Anti-drift + bucle seguro: cada comando canonico que produce el aid DEBE ser
    # parseable por el parser cerrado a la accion correcta.
    parser = RuleIntentParser()
    for action, command in CANONICAL_COMMANDS.items():
        parsed = parser.parse(command, source="speech_aid_test")
        assert parsed.action.value == action, (action, command, parsed.action.value)


def test_vocabulary_keys_are_real_command_actions() -> None:
    real = {action.value for action in CommandAction}
    assert set(INTENT_SYNONYMS) <= real
    assert set(CANONICAL_COMMANDS) <= real
    assert set(ACTION_DESCRIPTIONS) <= real


def test_asr_bias_prompt_is_plain_and_useful() -> None:
    assert ASR_BIAS_PROMPT.isascii()
    assert len(ASR_BIAS_PROMPT) > 100
    for word in (
        "robot",
        "pelota",
        "boton",
        "pinza",
        "aborta",
        "ensename",
        "silla",
        "opciones",
        "que ves",
        "ponte cerca",
        "suelta la botella",
        "deja la botella",
    ):
        assert word in ASR_BIAS_PROMPT


def test_extract_target_reads_object_and_color() -> None:
    assert extract_target("empuja la pelota naranja") == (
        "ball",
        "naranja",
        "la pelota naranja",
    )
    assert extract_target("coge la botella") == ("bottle", None, "la botella")
    assert extract_target("pulsa el voton rojo".replace("voton", "boton")) == (
        "button",
        "rojo",
        "el boton rojo",
    )
    # "bola" es sinonimo de pelota -> nombre canonico "la pelota".
    assert extract_target("empuja la bola") == ("ball", None, "la pelota")
    assert extract_target("muestrame la silla azul") == (
        "chair",
        "azul",
        "la silla azul",
    )
    assert extract_target("busca la silla morada") == (
        "chair",
        "morado",
        "la silla morada",
    )
    # Color femenino se normaliza para el comando canonico.
    assert extract_target("coge la caja roja")[1] == "rojo"
    # Sin objeto reconocible.
    assert extract_target("ve a la zona segura") == (None, None, None)


def test_object_directed_commands_execute_with_parseable_canonical() -> None:
    parser = RuleIntentParser()
    cases = [
        ("empuja la pelota naranja", "push_object", "push_object"),
        ("quiero que cojas la botella verde", "grasp_object", "grasp_object"),
        ("pulsa el boton rojo", "press_button", "press_button"),
        ("busca la pelota", "find_visual_target", "find_visual_target"),
        ("aproximate a la silla azul", "find_visual_target", "find_visual_target"),
        ("muestrame la silla azul", "take_snapshot", "take_snapshot"),
        # Inspecciona+objeto conserva la inspeccion, no una aproximacion.
        ("inspecciona la caja azul", "inspect", "inspect"),
        ("suelta la botella verde", "gripper_open", "gripper_open"),
        ("deja la botella verde", "gripper_open", "gripper_open"),
    ]
    for text, top_action, reparsed_action in cases:
        result = interpret(text)
        assert result.decision == "execute", (text, result.decision)
        assert result.action == top_action, (text, result.action)
        assert result.canonical_command, text
        parsed = parser.parse(result.canonical_command, source="speech_aid_test")
        assert parsed.action.value == reparsed_action, (text, parsed.action.value)
        if top_action == "gripper_open":
            assert parsed.parameters["release_profile"] == "controlled_place"


def test_object_verb_without_object_asks_for_it() -> None:
    result = interpret("empuja")
    assert result.decision == "confirm"
    assert result.action == "push_object"
    assert result.canonical_command is None  # falta el objeto


def test_ambiguous_targetless_asr_forms_do_not_execute() -> None:
    for text in ("vea", "b a", "v a", "acercate", "inspecciona", "suelta", "deja"):
        result = interpret(text)

        assert result.decision in {"confirm", "clarify"}, text
        assert result.canonical_command is None, text


def test_levanta_el_brazo_is_an_exact_arm_ready_intent() -> None:
    result = interpret("levanta el brazo")

    assert result.action == "arm_ready"
    assert result.decision == "execute"
    assert result.canonical_command == "robot, prepara el brazo"


def test_unsupported_object_reparses_unknown_for_gateway_to_clarify() -> None:
    # mochila/cup no estan aun en el vocab de manipulacion del parser cerrado: el
    # aid construye el canonico, pero el RE-PARSEO del gateway lo detecta como
    # unknown y debe degradar a clarify. Esto documenta la red de seguridad.
    parser = RuleIntentParser()
    result = interpret("coge la mochila azul")
    assert result.target_object == "backpack"
    assert result.canonical_command == "robot, coge la mochila azul"
    assert parser.parse(result.canonical_command, source="t").action.value == "unknown"


def test_colloquial_corpus_is_understood_or_confirmed_not_dropped() -> None:
    # "Digamos lo que le digamos, que funcione": frases coloquiales mapean a una
    # accion (execute) o piden confirmacion, nunca se pierden en clarify.
    corpus = [
        ("venga, saca una foto", "take_snapshot"),
        ("oye para", "stop"),
        ("vuelve al origen", "return_home"),
        ("explora el laboratorio", "explore_environment"),
        ("mira que hay ahi", "explore_environment"),
        ("que tienes delante", "explore_environment"),
        ("identifica que objetos tienes delante", "explore_environment"),
        ("observa la sala", "explore_environment"),
        ("mira toda la sala", "explore_environment"),
        ("mira toda la habitacion", "explore_environment"),
        ("revisa que hay en la sala", "explore_environment"),
        ("haz un escaneo", "explore_environment"),
        ("inicia el escaneo", "explore_environment"),
        ("escanea la habitacion", "explore_environment"),
        ("haz un barrido 360", "explore_environment"),
        ("muestrame la silla azul", "take_snapshot"),
        ("toma una foto de la botella verde", "take_snapshot"),
        ("fotografia la taza roja", "take_snapshot"),
        ("retratame la caja azul", "take_snapshot"),
        ("quiero que cojas la botella verde", "grasp_object"),
        ("empuja la bola naranja porfa", "push_object"),
        ("pulsa el voton", "press_button"),
        ("corta la ejecucion", "stop"),
        ("vuelve a un sitio seguro", "return_home"),
        ("aborda a zona segura", "emergency_abort_to_safe_zone"),
        ("dame el estado", "report_status"),
        ("gira a la derecha", "turn_right"),
        ("mira alrededor", "explore_environment"),
        ("echa un vistazo", "explore_environment"),
        ("que puedes hacer ahora", "report_status"),
        ("dime tus opciones", "report_status"),
        ("ayuda", "report_status"),
        ("no se que hacer", "report_status"),
        ("que puedo decirte", "report_status"),
        ("mirame la botella verde", "take_snapshot"),
    ]
    for text, expected in corpus:
        result = interpret(text)
        assert result.decision in {"execute", "confirm"}, (text, result.decision)
        assert result.action == expected, (text, result.action, expected)


def test_colloquial_object_approach_maps_to_visual_target() -> None:
    parser = RuleIntentParser()
    cases = [
        "ponte cerca de la pelota roja",
        "ve junto a la pelota roja",
        "ponte al lado de la botella verde",
        "colocate junto a la taza roja",
        "colocate al lado de la pelota azul",
    ]
    for text in cases:
        result = interpret(text)
        assert result.decision == "execute", (text, result.decision)
        assert result.action == "find_visual_target", (text, result.action)
        assert result.canonical_command, text
        parsed = parser.parse(result.canonical_command, source="speech_aid_test")
        assert parsed.action.value == "find_visual_target", (
            text,
            result.canonical_command,
            parsed.action.value,
        )


def test_clipped_object_approach_from_asr_maps_to_visual_target() -> None:
    result = interpret("Cate a la pelota naranja.", rule_action="unknown")

    assert result.decision == "execute"
    assert result.action == "find_visual_target"
    assert result.target_object == "ball"
    assert result.target_color == "naranja"
    assert result.canonical_command == "robot, busca la pelota naranja"


def test_spatial_query_does_not_move_forward() -> None:
    for text in ("que tienes delante", "identifica que objetos tienes delante"):
        result = interpret(text)
        assert result.action == "explore_environment", (text, result.action)
        assert result.action != "move_forward"
        assert result.canonical_command == "robot, explora el laboratorio"


def test_para_as_preposition_does_not_trigger_stop() -> None:
    # "para" como preposicion NO debe robar la orden real ni disparar parada.
    foto = interpret("saca una foto para el informe")
    assert foto.action == "take_snapshot", foto.action
    nav = interpret("ve a la zona segura para inspeccionar")
    assert nav.action != "stop", nav.action


def test_stop_word_inside_other_word_does_not_trigger_stop() -> None:
    # "para" dentro de "prepara"/"separa" no debe interpretarse como parada.
    arm = interpret("prepara el brazo")
    assert arm.action == "arm_ready", arm.action
    assert arm.decision == "execute"


def test_explicit_stop_and_cancel_phrases_stop_the_robot() -> None:
    for text in ("para", "para ya", "detente", "deja de moverte", "ya no sigas"):
        result = interpret(text)
        assert result.action == "stop", (text, result.action)
        assert result.decision == "execute", (text, result.decision)


def test_no_te_muevas_is_understood_as_stop() -> None:
    result = interpret("no te muevas")
    assert result.action == "stop"
    assert result.decision == "execute"  # parada es accion segura, no se degrada


def test_negated_command_is_never_executed_blindly() -> None:
    # "no saques la foto": no se ejecuta a ciegas; se pide confirmacion.
    result = interpret("no saques la foto")
    assert result.decision != "execute", result.decision
    # "no, para" (parada) si es seguro ejecutarlo.
    assert interpret("no para").action == "stop"


def test_negated_object_command_downgrades_to_confirm() -> None:
    # Verbo que casa exacto (empuja) pero negado: se degrada a confirmacion, no
    # se ejecuta el empuje a ciegas.
    result = interpret("no empuja la pelota")
    assert result.action == "push_object", result.action
    assert result.decision == "confirm", result.decision
