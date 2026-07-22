"""El panel de acciones de la UI es un GRAFO guiado contextual (Brujula de Mision),
no una botonera estatica: el contenedor existe, el frontend lo pinta desde
/api/control/action-context (fuente de verdad) y NO duplica el catalogo estatico.
Tambien se verifica que la previsualizacion usa Piper sin duplicar locuciones.
"""

from __future__ import annotations

import re
from pathlib import Path

from control_center.action_catalog import all_commands, build_action_context
from intent_parser import CommandAction, RuleIntentParser

REPO = Path(__file__).resolve().parents[1]
STATIC = REPO / "ros2_ws/src/apps/control_center/control_center/static"
CONTROL_HTML = STATIC / "control.html"
CONTROL_JS = STATIC / "control.js"
DEMO_JS = REPO / "ros2_ws/src/apps/voice_gateway/voice_gateway/static/demo.js"


def test_action_graph_panel_has_dynamic_containers() -> None:
    html = CONTROL_HTML.read_text(encoding="utf-8")
    for marker in (
        'id="action-graph"',
        'id="action-graph-mode"',
        'id="action-graph-scenario"',
        'id="action-graph-trail"',
        'id="action-graph-here-label"',
        'id="action-graph-hint"',
        'id="action-graph-options"',
        'id="action-graph-blocked"',
        'id="action-graph-safety"',
        'id="action-graph-catalog"',
    ):
        assert marker in html, marker


def test_frontend_renders_graph_from_backend_endpoint() -> None:
    js = CONTROL_JS.read_text(encoding="utf-8")
    # El grafo se pinta desde el endpoint (fuente de verdad), no de datos hardcodeados.
    assert "/api/control/action-context" in js
    for fn in (
        "refreshActionGraph",
        "renderActionGraph",
        "buildActionCard",
        "syncActionGraph",
    ):
        assert fn in js, fn


def test_control_center_exposes_perception_inventory_panel() -> None:
    html = CONTROL_HTML.read_text(encoding="utf-8")
    js = CONTROL_JS.read_text(encoding="utf-8")

    for marker in (
        'id="perception-summary"',
        'id="perception-list"',
        "Ver percepcion e inventario del entorno",
    ):
        assert marker in html, marker
    assert 'gatewayJson("/api/environment")' in js
    assert "renderPerceptionEnvironment" in js
    assert "buildPerceptionObjectModels" in js
    assert "runPerceptionObjectCommand" in js
    assert "model.queryCommand" in js
    assert "model.approachCommand" in js
    assert "Consultar opciones para" in js
    assert "Acercarse a" in js
    assert "motion_target_ready" in js
    assert "spatial_validation" in js
    assert 'motionReady ? "movimiento validado" : "solo observacion"' in js
    assert "motion_ready_count" in js
    assert "perception-chip-reason" in js
    assert "model.validationReason" in js
    assert 'reason.setAttribute("role", "note")' in js
    assert "previewDialogueOnly(clean)" in js
    assert "previewTextCommand(clean)" in js


def test_frontend_persists_trail_and_is_accessible() -> None:
    js = CONTROL_JS.read_text(encoding="utf-8")
    html = CONTROL_HTML.read_text(encoding="utf-8")
    # El breadcrumb sobrevive a un refresco del navegador (sessionStorage).
    assert "sessionStorage" in js
    # Region aria-live que anuncia el cambio de contexto a lectores de pantalla.
    assert 'id="action-graph-live"' in html
    assert 'aria-live="polite"' in html


def test_frontend_does_not_duplicate_static_catalog() -> None:
    html = CONTROL_HTML.read_text(encoding="utf-8")
    static_commands = set(re.findall(r'data-command="([^"]+)"', html))
    catalog = set(all_commands())
    # Solo quedan unas pocas sugerencias rapidas; el catalogo completo (zonas, brazo,
    # marcas, aborto...) lo sirve el backend y lo pinta el grafo, no botones estaticos.
    assert len(static_commands) <= 8, f"demasiados botones estaticos: {static_commands}"
    catalog_only = {
        "robot, ve a la zona de inspeccion",
        "robot, sube el brazo",
        "robot, abre la pinza",
        "robot, aborta a zona segura",
    }
    leaked = catalog_only & static_commands
    assert leaked == set(), f"catalogo duplicado en HTML estatico: {leaked}"
    # Y el grafo (backend) cubre de sobra el catalogo completo que antes era estatico.
    assert len(catalog) > len(static_commands)


def test_remaining_quick_commands_map_to_real_actions() -> None:
    html = CONTROL_HTML.read_text(encoding="utf-8")
    commands = re.findall(r'data-command="([^"]+)"', html)
    dialogue_commands = set(
        re.findall(r'data-command="([^"]+)"[^>]+data-mode="dialogue"', html)
    )
    parser = RuleIntentParser()
    unknown = [
        c
        for c in commands
        if c not in dialogue_commands
        and parser.parse(c).action == CommandAction.UNKNOWN
    ]
    assert unknown == [], f"sugerencias de la UI no entendidas por el parser: {unknown}"
    assert {"ayuda", "mira alrededor", "que puedo hacer ahora"} <= dialogue_commands
    assert "haz la demo guiada de capacidades" in commands


def test_quick_commands_surface_natural_dialogue_without_direct_execution() -> None:
    html = CONTROL_HTML.read_text(encoding="utf-8")
    control_js = CONTROL_JS.read_text(encoding="utf-8")

    assert "ayuda, que puedo hacer ahora o mira alrededor" in html
    assert 'data-command="ayuda" data-mode="dialogue"' in html
    assert 'data-command="mira alrededor" data-mode="dialogue"' in html
    assert 'data-command="que puedo hacer ahora" data-mode="dialogue"' in html
    assert (
        'const defaultMode = isDialogueOnlyText(command) ? "dialogue" : "preview";'
        in control_js
    )
    assert "const mode = String(button.dataset.mode || defaultMode);" in control_js
    assert 'if (mode === "dialogue")' in control_js
    assert "previewDialogueOnly(command);" in control_js
    assert "previewTextCommand(command);" in control_js


def test_frontend_summarizes_hri_utterance_test_artifacts() -> None:
    control_js = CONTROL_JS.read_text(encoding="utf-8")
    css = (STATIC / "control.css").read_text(encoding="utf-8")

    assert "function renderHriUtteranceArtifactSummary(artifacts)" in control_js
    assert 'artifacts.kind !== "hri_utterance_eval"' in control_js
    assert "summary.expectation_summary" in control_js
    assert "semantic_interpreter" in control_js
    assert "SemanticInterpreter:" in control_js
    assert (
        "formatArtifactRatio(summary.passed_scenarios, summary.total_scenarios)"
        in control_js
    )
    assert "formatArtifactRate(summary.pass_rate)" in control_js
    assert "renderArtifactSummary(artifacts)" in control_js
    assert "commandResult.appendChild(summary)" in control_js
    assert ".artifact-summary" in css


def test_frontend_surfaces_semantic_recovery_evidence() -> None:
    control_js = CONTROL_JS.read_text(encoding="utf-8")

    assert "const recovery = semantic?.recovery || {};" in control_js
    assert "const recoveryApplied = Boolean(recovery.applied);" in control_js
    assert "recuperado por" in control_js
    assert "recovery.active_backend" in control_js
    assert "recovery.candidate_source" in control_js
    assert "Frase recuperada y auditable." in control_js


def test_manual_natural_queries_are_dialogue_only() -> None:
    control_js = CONTROL_JS.read_text(encoding="utf-8")

    assert "const fallbackDialogueOnlyTextFragments = [" in control_js
    assert "function dialogueOnlyPreviewPayload(" in control_js
    assert (
        "currentState?.semantic_interpreter?.backend_contract?.dialogue_only_text_fragments"
        in control_js
    )
    assert "fallbackDialogueOnlyTextFragments" in control_js
    for phrase in (
        "que ves",
        "que objetos ves",
        "que objetos hay",
        "mira alrededor",
        "ayuda",
        "no se que hacer",
        "que puedo decirte",
        "que puedo hacer ahora",
        "que opciones tengo",
        "dime tus opciones",
        "quiero probar la demo",
        "guiame por la demo",
        "empezamos",
        "por donde empiezo la simulacion",
    ):
        assert f'"{phrase}"' in control_js
    assert "function normalizeCommandText(text)" in control_js
    assert "function isDialogueOnlyText(text)" in control_js
    start = control_js.find("async function previewTextCommand(text)")
    end = control_js.find("async function previewAudio(blob)", start)
    assert start != -1 and end != -1, "No se encontro previewTextCommand completo"
    body = control_js[start:end]
    assert "if (isDialogueOnlyText(clean))" in body
    assert "await previewDialogueOnly(clean);" in body
    assert (
        'gatewayJson("/api/preview-command"'
        not in body.split("if (isDialogueOnlyText(clean))", 1)[0]
    )


def test_audio_natural_queries_drop_executable_preview_payload() -> None:
    control_js = CONTROL_JS.read_text(encoding="utf-8")

    start = control_js.find("async function previewAudio(blob)")
    end = control_js.find("async function executeCandidate()", start)
    assert start != -1 and end != -1, "No se encontro previewAudio completo"
    body = control_js[start:end]
    assert "await api(audioPreviewPath" in body
    assert 'gatewayJson("/api/audio-preview"' not in body
    assert "if (isDialogueOnlyText(transcript))" in body
    assert "dialogueOnlyPreviewPayload(payload.transcription, transcript)" in body
    before_guard = body.split("if (isDialogueOnlyText(transcript))", 1)[0]
    assert "updateHriPreview(payload, dialogue);" not in before_guard


def test_action_graph_is_a_controller_not_only_preview() -> None:
    html = CONTROL_HTML.read_text(encoding="utf-8")
    js = CONTROL_JS.read_text(encoding="utf-8")
    # El grafo manda ordenes reales: barra de confirmacion in-situ + ejecucion.
    for marker in (
        'id="action-graph-confirm"',
        'id="action-graph-execute"',
        'id="action-graph-cancel"',
    ):
        assert marker in html, marker
    # query/stop/perception se ejecutan directas; el resto previsualiza y confirma.
    assert "ACTION_GRAPH_INSTANT_KINDS" in js
    assert "executeImmediateText" in js
    assert "showActionGraphConfirm" in js
    # Sigue respetando el invariante: la previsualizacion no habla.
    assert "previewTextCommand(option.command)" in js


def test_dialogue_preview_uses_piper_once_per_response() -> None:
    control_js = CONTROL_JS.read_text(encoding="utf-8")
    demo_js = DEMO_JS.read_text(encoding="utf-8")

    assert "setRobotResponse(dialogue.spoken_response, { speak: true });" in control_js
    assert "if (!force && clean === lastPiperSpeechText)" in control_js
    assert "await speakAssistantResponse(payload.spoken_response);" in demo_js
    assert "if (!force && clean === lastPiperSpeechText)" in demo_js


def test_piper_deduplication_resets_after_end_error_or_cancel() -> None:
    control_js = CONTROL_JS.read_text(encoding="utf-8")
    demo_js = DEMO_JS.read_text(encoding="utf-8")

    control_stop = control_js[
        control_js.index("function stopRobotSpeech()") : control_js.index(
            "function voicePlaybackAllowed()"
        )
    ]
    control_speech = control_js[
        control_js.index("async function speakRobotResponse") : control_js.index(
            "async function previewDialogue"
        )
    ]
    demo_stop = demo_js[
        demo_js.index("function stopCurrentAudio()") : demo_js.index(
            "function microphoneIsRecording()"
        )
    ]
    demo_speech = demo_js[
        demo_js.index("async function speakAssistantResponse") : demo_js.index(
            "function initializeSpeechControls()"
        )
    ]

    assert 'lastPiperSpeechText = "";' in control_stop
    assert 'lastPiperSpeechText = "";' in demo_stop
    assert control_speech.count('lastPiperSpeechText = "";') >= 3
    assert demo_speech.count('lastPiperSpeechText = "";') >= 4
    assert 'audio.addEventListener("ended"' in control_speech
    assert "audio.onended = () =>" in demo_speech
    # Automatic browser speech remains deliberately absent; only explicit cancel is allowed.
    assert ".speechSynthesis.speak(" not in control_js
    assert ".speechSynthesis.speak(" not in demo_js


def test_control_panel_speaks_blocks_and_immediate_command_outcomes() -> None:
    control_js = CONTROL_JS.read_text(encoding="utf-8")

    assert "speak: false" not in control_js
    assert (
        "const immediateResponse = payload.dialogue_state?.spoken_response"
        in control_js
    )
    assert "|| payload.outcome?.message" in control_js
    assert "setRobotResponse(immediateResponse);" in control_js
    assert (
        'setRobotResponse("No he podido completar esa orden. El robot permanece '
        'detenido y puedes volver a intentarlo.");'
    ) in control_js


def test_control_panel_narrates_exploration_waypoint_arrivals() -> None:
    control_js = CONTROL_JS.read_text(encoding="utf-8")

    assert 'phase === "dwell"' in control_js
    assert 'String(normalized.action || "") === "explore_environment"' in control_js
    assert (
        "terminalRuntimePhases.has(phase) || narratesExplorationArrival" in control_js
    )


def test_operational_guide_dialogue_prompts_use_dialogue_preview() -> None:
    control_js = CONTROL_JS.read_text(encoding="utf-8")

    assert 'if (prompt.mode === "dialogue")' in control_js
    assert "await previewDialogueOnly(command);" in control_js
    assert "await previewTextCommand(command);" in control_js


def test_operational_guide_prompt_cards_show_safety_detail() -> None:
    control_js = CONTROL_JS.read_text(encoding="utf-8")
    css = (STATIC / "control.css").read_text(encoding="utf-8")

    assert 'const detail = String(prompt?.detail || "").trim();' in control_js
    assert "mission-prompt-detail" in control_js
    assert 'detail.textContent = prompt.detail || "";' in control_js
    assert "button.appendChild(detail)" in control_js
    assert ".mission-prompt-detail" in css


def test_operational_guide_shows_blocked_voice_prompts_as_notes() -> None:
    control_html = CONTROL_HTML.read_text(encoding="utf-8")
    control_js = CONTROL_JS.read_text(encoding="utf-8")
    css = (STATIC / "control.css").read_text(encoding="utf-8")

    assert 'id="mission-blocked-prompts"' in control_html
    assert 'aria-label="Frases reconocidas pero bloqueadas"' in control_html
    assert "blocked_voice_prompts" in control_js
    assert "function renderBlockedVoicePrompts(blockedPrompts)" in control_js
    start = control_js.find("function renderBlockedVoicePrompts(blockedPrompts)")
    end = control_js.find("function loadVoiceHelpPhrase(item)", start)
    assert start != -1 and end != -1
    body = control_js[start:end]
    assert 'document.createElement("span")' in body
    assert 'item.setAttribute("role", "note")' in body
    assert "addEventListener" not in body
    assert "runGuidePrompt" not in body
    assert ".mission-blocked-prompt" in css


def test_operational_guide_shows_voice_help_without_direct_execution() -> None:
    control_html = CONTROL_HTML.read_text(encoding="utf-8")
    control_js = CONTROL_JS.read_text(encoding="utf-8")
    css = (STATIC / "control.css").read_text(encoding="utf-8")

    assert 'id="mission-voice-help"' in control_html
    assert 'aria-label="Ayuda de voz por modo"' in control_html
    assert "voice_help_sections" in control_js
    assert "function renderVoiceHelpSections(sections)" in control_js
    assert "function loadVoiceHelpPhrase(item)" in control_js
    load_start = control_js.find("function loadVoiceHelpPhrase(item)")
    render_start = control_js.find("function renderVoiceHelpSections(sections)")
    guide_start = control_js.find("function renderOperationalGuide(payload)")
    assert load_start != -1 and render_start != -1 and guide_start != -1
    load_body = control_js[load_start:render_start]
    render_body = control_js[render_start:guide_start]
    assert "setTextCommandValue(phrase);" in load_body
    assert "previewTextCommand" not in load_body
    assert "executeImmediateText" not in load_body
    assert "runGuidePrompt" not in load_body
    assert 'document.createElement(blocked ? "span" : "button")' in render_body
    assert 'chip.setAttribute("role", "note")' in render_body
    assert "loadVoiceHelpPhrase(item)" in render_body
    assert ".mission-voice-help" in css
    assert ".mission-help-chip" in css


def test_hri_queue_explains_busy_reoffers_without_auto_execution() -> None:
    control_html = CONTROL_HTML.read_text(encoding="utf-8")
    control_js = CONTROL_JS.read_text(encoding="utf-8")
    css = (STATIC / "control.css").read_text(encoding="utf-8")

    assert 'id="queue-status"' in control_html
    assert "function renderQueueStatus(payload, entries)" in control_js
    assert "function queueEntryHint(entry)" in control_js
    assert 'rejected_runtime_busy: "Ocupado"' in control_js
    assert 'queued_after_busy: "Reoferta"' in control_js
    assert "Cola HRI no disponible" in control_js
    assert (
        "pulsa Revisar para volver a enviarla cuando el robot este libre" in control_js
    )
    assert "Orden pendiente: carga la frase de nuevo en la consola" in control_js
    assert "Retenida porque ROS estaba ocupado" in control_js
    assert "Revisar reoferta sin ejecutar" in control_js
    assert "Descartar esta reoferta sin ejecutar" in control_js
    assert 'command.className = "queue-command";' in control_js
    assert 'hint.className = "queue-hint";' in control_js
    review_start = control_js.find("async function reviewQueueEntry(entry)")
    cancel_start = control_js.find("async function cancelQueueEntry(entry)")
    assert review_start != -1 and cancel_start != -1
    review_body = control_js[review_start:cancel_start]
    assert "previewTextCommand(text)" in review_body
    assert "executeCandidate" not in review_body
    assert "executeImmediateText" not in review_body
    assert ".queue-status" in css
    assert ".queue-command" in css
    assert ".queue-hint" in css


def test_text_command_hint_guides_busy_and_priority_input() -> None:
    control_html = CONTROL_HTML.read_text(encoding="utf-8")
    control_js = CONTROL_JS.read_text(encoding="utf-8")
    css = (STATIC / "control.css").read_text(encoding="utf-8")

    assert 'id="text-command-hint"' in control_html
    assert "function renderTextCommandHint" in control_js
    assert "function setTextCommandValue" in control_js
    assert (
        "Orden prioritaria: puede enviarse aunque haya una accion ROS en curso."
        in control_js
    )
    assert (
        "Orden lista: la simulacion la ejecutara automaticamente y mostrara su progreso real."
        in control_js
    )
    assert (
        "Pregunta de ayuda/contexto: se consulta el dialogo y no se envia una accion ROS."
        in control_js
    )
    assert "La comunicacion de voz aun no esta lista" in control_js
    assert "renderTextCommandHint();" in control_js
    assert 'textCommand?.addEventListener("input"' in control_js
    assert "setTextCommandValue(command)" in control_js
    assert "setTextCommandValue(text)" in control_js
    assert ".command-hint" in css
    assert '.command-hint[data-tone="warn"]' in css
    assert '.command-hint[data-tone="ready"]' in css


def test_operational_guide_shows_exact_prompt_commands() -> None:
    control_html = CONTROL_HTML.read_text(encoding="utf-8")
    control_js = CONTROL_JS.read_text(encoding="utf-8")
    control_css = (STATIC / "control.css").read_text(encoding="utf-8")

    assert 'id="mission-primary-detail"' in control_html
    assert "function guideActionModeLabel" in control_js
    assert "function guidePrimaryDetail" in control_js
    assert 'command.className = "mission-prompt-command";' in control_js
    assert 'mode.className = "mission-prompt-mode";' in control_js
    assert "guideActionModeLabel(prompt)" in control_js
    assert ".mission-primary-action" in control_css
    assert ".mission-prompt-command" in control_css
    assert ".mission-prompt-mode" in control_css


def test_simulation_ready_message_is_contextual_for_semantic_map() -> None:
    control_js = CONTROL_JS.read_text(encoding="utf-8")

    assert "function simulationReadyMessage" in control_js
    assert "lab_semantic" in control_js
    assert "Todo esta preparado" in control_js
    assert "recorrer las zonas" in control_js
    assert "la botella, la pelota, la caja y el boton" in control_js
    assert "lab_office" in control_js
    assert "Todo esta preparado en la oficina" in control_js
    assert "function simulationHriReady" in control_js
    assert "health.asr?.available === true" in control_js
    assert "health.semantic_interpreter?.offline_usable === true" in control_js
    assert "state?.semantic_interpreter?.available === true" in control_js
    assert '["rules", "rules_fallback", "local_model", "cloud_gemini"]' in control_js
    assert "const readyForHri = simulationHriReady(state);" in control_js
    assert 'state.run_id || "runtime"' in control_js
    assert "speak: state.gateway?.body?.tts?.available === true" in control_js


def test_control_center_defaults_to_discovery_scenario() -> None:
    control_html = CONTROL_HTML.read_text(encoding="utf-8")
    control_js = CONTROL_JS.read_text(encoding="utf-8")

    scenario_select = re.search(
        r'<select id="scenario-select">(?P<body>.*?)</select>',
        control_html,
        flags=re.S,
    )
    assert scenario_select is not None
    select_body = scenario_select.group("body")

    assert (
        '<option value="lab_discovery" selected>Descubrimiento</option>' in select_body
    )
    assert '<option value="lab_semantic" selected>Semantico</option>' not in select_body
    assert (
        'const configuredScenario = state.runtime_config?.default_scenario || "lab_discovery";'
        in control_js
    )
    assert "function syncScenarioSelectorFromConfig" in control_js
    assert "function syncScenarioOptions" in control_js
    assert "state.commands?.scenarios" in control_js
    assert "[scenarioSelect, configDefaultScenario]" in control_js
    assert "select.replaceChildren(fragment)" in control_js
    assert "scenarioSelectTouched = true;" in control_js


def test_action_cards_do_not_advance_graph_before_runtime_completion() -> None:
    control_js = CONTROL_JS.read_text(encoding="utf-8")

    run_body = re.search(
        r"function actionGraphRun\(option, card\) \{(?P<body>.*?)\n\}",
        control_js,
        flags=re.S,
    )
    assert run_body, "No se encontro actionGraphRun"
    assert "previewTextCommand(option.command)" in run_body.group("body")
    assert "actionGraphGoTo(option.next_node)" not in run_body.group("body")
    assert 'phase === "completed"' in control_js
    assert "actionGraphJumpTo(nextNode)" in control_js


def test_runtime_suggested_next_actions_are_resolved_safely() -> None:
    control_js = CONTROL_JS.read_text(encoding="utf-8")

    assert "const HRI_SUGGESTION_ACTIONS" in control_js
    assert "function resolveRuntimeSuggestion" in control_js
    assert "function formatNextActionForSpeech" in control_js
    for suggestion_id in (
        "new_task",
        "retry_safe",
        "safe_alternatives",
        "emergency_abort_to_safe_zone",
        "explore_environment",
        "find_visual_target",
    ):
        assert suggestion_id in control_js

    # Los ids conocidos se vuelven chips clicables con frase cerrada; los ids
    # abstractos o futuros no desaparecen, pero quedan deshabilitados para no
    # parecer ordenes ejecutables sin contrato.
    assert "clickable: true" in control_js
    assert "clickable: false" in control_js
    assert 'chip.dataset.kind = "informative"' in control_js
    assert (
        'chip.title = suggestion.phrase || "Sugerencia informativa del runtime";'
        in control_js
    )
    assert ".map((item) => formatNextActionForSpeech(item))" in control_js
    assert "suggestion.spoken" in control_js
    assert (
        'return suggestion?.clickable ? String(suggestion.spoken || "").trim() : "";'
        in control_js
    )
    assert "`opcion ${suggestion.label}`" not in control_js
    assert "HRI_SUGGESTION_PHRASES" not in control_js


def test_runtime_state_from_control_state_prefers_fresh_sse_events() -> None:
    control_js = CONTROL_JS.read_text(encoding="utf-8")

    assert "function runtimeStateUpdatedMs(state)" in control_js
    assert "const polledState = state?.runtime_action?.state || null;" in control_js
    assert "const liveState = runtimeActionState || null;" in control_js
    assert "runtimeStateUpdatedMs(polledState)" in control_js
    assert "runtimeStateUpdatedMs(liveState)" in control_js
    assert "liveUpdated >= polledUpdated" in control_js
    assert "return polledState || liveState || {};" in control_js


def test_discovery_graph_requires_scan_then_uses_detected_instances() -> None:
    empty = build_action_context(
        "SIMULATION", scenario="lab_discovery", perception_inventory={}
    )
    assert empty["graph"]["start"] == "reconocimiento"
    first = empty["graph"]["nodes"]["reconocimiento"]["options"][0]
    assert first["command"] == "robot, explora el laboratorio"

    inventory = {
        "available": True,
        "detection_count": 5,
        "mode": "localized_3d",
        "detections": [
            {
                "object_id": "ball_blue_1",
                "label": "Pelota azul izquierda",
                "object_class": "ball",
                "color": "blue",
                "distance_m": 1.0,
                "confidence": 0.91,
                "validated": True,
            },
            {
                "object_id": "ball_blue_2",
                "label": "Pelota azul derecha",
                "object_class": "ball",
                "color": "blue",
                "distance_m": 2.0,
                "confidence": 0.88,
                "validated": True,
            },
            {
                "object_id": "backpack_red_1",
                "label": "Mochila roja",
                "object_class": "backpack",
                "color": "red",
                "distance_m": 1.5,
                "confidence": 0.86,
                "validated": True,
            },
            {
                "object_id": "cup_red_1",
                "label": "Taza roja",
                "object_class": "cup",
                "color": "red",
                "distance_m": 1.2,
                "confidence": 0.84,
                "validated": True,
            },
            {
                "object_id": "person_blue_1",
                "label": "Persona azul",
                "object_class": "person",
                "color": "blue",
                "distance_m": 2.2,
                "confidence": 0.82,
                "validated": True,
            },
        ],
    }
    ready = build_action_context(
        "SIMULATION", scenario="lab_discovery", perception_inventory=inventory
    )
    assert ready["graph"]["start"] == "inicio"
    commands = [
        option["command"] for option in ready["graph"]["nodes"]["objetos"]["options"]
    ]
    assert "robot, acercate a la primera pelota azul" in commands
    assert "robot, acercate a la segunda pelota azul" in commands
    assert "robot, acercate a la mochila roja" in commands
    assert "robot, acercate a la taza roja" in commands
    assert "robot, que puedo hacer con la persona azul" in commands
    assert not any(
        command == "robot, acercate a la persona azul" for command in commands
    )
    parser = RuleIntentParser()
    assert all(
        parser.parse(command).action != CommandAction.UNKNOWN for command in commands
    )


def test_discovery_graph_uses_gateway_scan_gate_state() -> None:
    context = build_action_context(
        "SIMULATION",
        scenario="lab_discovery",
        perception_inventory={
            "available": True,
            "detection_count": 1,
            "detections": [
                {
                    "object_id": "ball_orange_1",
                    "object_class": "ball",
                    "color": "orange",
                    "validated": True,
                }
            ],
            "scan_gate": {
                "enabled": True,
                "scan_ready": False,
                "phase": "scan_stale",
                "reason": "El inventario ha caducado.",
            },
        },
    )

    graph = context["graph"]
    assert graph["scan_ready"] is False
    assert graph["scan_phase"] == "scan_stale"
    assert graph["start"] == "reconocimiento"
    assert "caducado" in graph["nodes"]["reconocimiento"]["hint"]


def test_discovery_graph_blocks_motion_without_spatial_validation() -> None:
    context = build_action_context(
        "SIMULATION",
        scenario="lab_discovery",
        perception_inventory={
            "available": True,
            "detection_count": 1,
            "detections": [
                {
                    "object_id": "bottle_green_1",
                    "label": "Botella verde",
                    "object_class": "bottle",
                    "color": "green",
                    "confidence": 0.93,
                    "validated": False,
                    "motion_target_ready": False,
                    "spatial_validation": {
                        "status": "untrusted_spatial_source",
                        "reason": "la fuente espacial no esta declarada como valida",
                    },
                }
            ],
        },
    )

    option = context["graph"]["nodes"]["objetos"]["options"][0]
    assert option["command"] == "robot, acercate a la botella verde"
    assert option["allowed"] is False
    assert option["motion_target_ready"] is False
    assert "fuente espacial" in option["reason"]


def test_discovery_graph_allows_motion_with_spatial_validation() -> None:
    context = build_action_context(
        "SIMULATION",
        scenario="lab_discovery",
        perception_inventory={
            "available": True,
            "detection_count": 1,
            "detections": [
                {
                    "object_id": "ball_orange_1",
                    "label": "Pelota naranja",
                    "object_class": "ball",
                    "color": "orange",
                    "confidence": 0.93,
                    "validated": True,
                    "motion_target_ready": True,
                    "spatial_validation": {
                        "status": "validated",
                        "reason": "fuente espacial fiable y confianza suficiente",
                    },
                }
            ],
        },
    )

    option = context["graph"]["nodes"]["objetos"]["options"][0]
    assert option["command"] == "robot, acercate a la pelota naranja"
    assert option["allowed"] is True
    assert option["motion_target_ready"] is True
