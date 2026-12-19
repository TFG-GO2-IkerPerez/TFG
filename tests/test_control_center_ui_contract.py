from __future__ import annotations

from pathlib import Path


STATIC_ROOT = (
    Path(__file__).resolve().parents[1]
    / "ros2_ws/src/apps/control_center/control_center/static"
)


def test_voice_console_text_input_has_an_explicit_accessible_name() -> None:
    html = (STATIC_ROOT / "control.html").read_text(encoding="utf-8")

    assert (
        '<label class="sr-only" for="text-command">Orden de voz o texto</label>' in html
    )
    assert 'id="text-command"' in html


def test_mobile_topbar_keeps_the_emergency_control_in_view() -> None:
    css = (STATIC_ROOT / "control.css").read_text(encoding="utf-8")
    mobile_start = css.find("@media (max-width: 620px) {")
    mobile_end = css.find("/* ===", mobile_start)
    mobile_rules = css[mobile_start:mobile_end]

    assert mobile_start >= 0
    assert mobile_end > mobile_start
    assert (
        ".topbar {\n    position: sticky;\n    top: 0;\n    z-index: 9;" in mobile_rules
    )
    assert "#emergency-button" in css
    assert "min-height: 44px" in css
    assert "scroll-padding-top: 244px;" in css
    assert "grid-template-columns: repeat(8, minmax(118px, 1fr));" in css


def test_real_json_details_start_collapsed_and_action_groups_do_not_skip_a_heading() -> (
    None
):
    html = (STATIC_ROOT / "control.html").read_text(encoding="utf-8")
    css = (STATIC_ROOT / "control.css").read_text(encoding="utf-8")
    js = (STATIC_ROOT / "control.js").read_text(encoding="utf-8")

    assert html.count('<details class="json-details">') == 8
    assert "Ver detalle JSON de cobertura" in html
    assert "Ver detalle JSON de la fase" in html
    assert "Ver JSON de recursos" in html
    assert "Ver JSON de logs" in html
    assert 'document.createElement("h4")' in js
    assert ".mc-cat-group h4" in css


def test_voice_console_uses_real_push_to_talk_and_persistent_microphone() -> None:
    html = (STATIC_ROOT / "control.html").read_text(encoding="utf-8")
    css = (STATIC_ROOT / "control.css").read_text(encoding="utf-8")
    js = (STATIC_ROOT / "control.js").read_text(encoding="utf-8")

    assert '<label class="microphone-select-label" for="microphone-select">' in html
    assert 'id="microphone-select"' in html
    assert 'aria-label="Mantener pulsado para hablar"' in html
    assert 'aria-keyshortcuts="Space Enter"' in html
    for event_name in ("pointerdown", "pointerup", "pointercancel", "keydown", "keyup"):
        assert f'addEventListener("{event_name}"' in js
    assert "window.localStorage.setItem(microphoneStorageKey" in js
    assert "deviceId: { exact: deviceId }" in js
    assert 'addEventListener("touchstart"' not in js
    assert "touch-action: none" in css
    assert 'const audioPreviewPath = "/api/control/audio-preview";' in js
    preview_start = js.find("async function previewAudio(blob)")
    preview_end = js.find("async function executeCandidate()", preview_start)
    preview_body = js[preview_start:preview_end]
    assert "await api(audioPreviewPath" in preview_body
    assert 'gatewayJson("/api/audio-preview"' not in preview_body


def test_same_origin_api_surfaces_structured_gateway_errors() -> None:
    js = (STATIC_ROOT / "control.js").read_text(encoding="utf-8")

    api_start = js.find("async function api(path, options = {})")
    api_end = js.find("function parsePpmSnapshot", api_start)
    assert api_start != -1 and api_end != -1
    api_body = js[api_start:api_end]
    assert 'typeof detailRaw === "object"' in api_body
    assert "detailRaw.reason || detailRaw.code" in api_body


def test_ptt_release_during_microphone_setup_stops_late_stream() -> None:
    js = (STATIC_ROOT / "control.js").read_text(encoding="utf-8")

    ensure_start = js.find("async function ensureRecorder(requestToken)")
    start_start = js.find("async function startRecording(requestToken)")
    stop_start = js.find("function stopRecording(", start_start)
    begin_start = js.find("function beginPushToTalk(event)")
    assert (
        ensure_start != -1
        and start_start != -1
        and stop_start != -1
        and begin_start != -1
    )

    ensure_body = js[ensure_start:start_start]
    start_body = js[start_start:stop_start]
    begin_body = js[begin_start : js.find("function endPushToTalk", begin_start)]

    assert "function stopStreamTracks(stream)" in js
    assert "if (!isPushToTalkRequestActive(requestToken))" in ensure_body
    assert "stopStreamTracks(stream);" in ensure_body
    assert "return null;" in ensure_body
    assert "const recorder = await ensureRecorder(requestToken);" in start_body
    assert "if (!recorder || !isPushToTalkRequestActive(requestToken))" in start_body
    assert "releaseRecorder({ recorder, discard: true });" in start_body
    assert (
        'recordingStatus.textContent = "Grabacion cancelada; no se ha enviado audio.";'
        in start_body
    )
    assert "const requestToken = ++pttRequestToken;" in begin_body
    assert "startRecording(requestToken);" in begin_body


def test_tts_is_abortable_and_cannot_start_during_capture_or_stop() -> None:
    js = (STATIC_ROOT / "control.js").read_text(encoding="utf-8")

    assert "let ttsGeneration = 0" in js
    assert "new AbortController()" in js
    assert "ttsAbortController.abort()" in js
    assert "generation === ttsGeneration" in js
    assert "function voicePlaybackAllowed()" in js
    assert 'mediaRecorder?.state !== "recording"' in js
    assert "voiceSafetyHold = true;\n  cancelVoiceActivity();" in js


def test_operational_contract_exposes_gates_ids_budget_and_inventory_truth() -> None:
    html = (STATIC_ROOT / "control.html").read_text(encoding="utf-8")
    js = (STATIC_ROOT / "control.js").read_text(encoding="utf-8")

    for element_id in (
        "real-release-gate-status",
        "real-approval-status",
        "runtime-action-id-value",
        "runtime-command-id-value",
        "semantic-budget-value",
    ):
        assert f'id="{element_id}"' in html
    assert "per_utterance_budget" in js
    assert "requires_real_perception_replacement" in js
    assert "last_seen_age_s" in js
    assert "item.confidence" in js
    assert "approval.approval_id" in js


def test_real_profile_control_verifies_live_runtime_instead_of_applying_state() -> None:
    html = (STATIC_ROOT / "control.html").read_text(encoding="utf-8")
    js = (STATIC_ROOT / "control.js").read_text(encoding="utf-8")

    assert 'id="real-runtime-profile-status"' in html
    assert "Verificar fase activa" in html
    assert "Este control no cambia procesos ni habilita movimiento" in html
    assert "Aplicar fase" not in html
    assert "function renderRealStartStatus(state)" in js
    assert "function syncRealControlsFromState(state)" in js
    assert "selectedProfileMatchesRuntime" in js
    assert "gateway_deployment_profile" in js
    assert "La seleccion de fase no arranca procesos." in js
    assert "realReadonlyConfirmed" in js
    assert "realInterfaceReady" in js
    assert "Confirma que el arranque es solo lectura" in js
    assert 'realReadonlyCheck?.addEventListener("change"' in js


def test_perception_readiness_exposes_bounded_sensor_evidence_and_stale_state() -> None:
    html = (STATIC_ROOT / "control.html").read_text(encoding="utf-8")
    css = (STATIC_ROOT / "control.css").read_text(encoding="utf-8")
    js = (STATIC_ROOT / "control.js").read_text(encoding="utf-8")

    for element_id in (
        "perception-readiness",
        "perception-readiness-status",
        "perception-readiness-updated",
        "perception-evidence-grid",
    ):
        assert f'id="{element_id}"' in html
    readiness_markup = html.split('id="perception-readiness"', 1)[1].split(
        'id="perception-list"', 1
    )[0]
    assert "<pre" not in readiness_markup
    assert 'aria-live="polite"' in html

    for evidence_key in (
        "health_monitor_available",
        "depth_alignment_valid",
        "depth_fresh",
        "lidar_fresh",
        "calibration_valid",
        "image_scan_sync_delta_s",
        "image_frame_id",
        "scan_frame_id",
    ):
        assert evidence_key in js
    assert "PERCEPTION_HEALTH_DEFAULT_MAX_AGE_S" in js
    assert '"Listo"' in js
    assert '"Degradado"' in js
    assert '"No disponible"' in js
    assert "renderPerceptionReadiness(" in js
    assert "state.gateway?.body?.perception_health" in js
    assert "renderPerceptionReadiness(perception?.health, perception)" in js
    assert '"spatial_sources.depth.source_mode"' in js
    assert '"spatial_sources.depth.external_calibration_valid"' in js
    assert '"Camara primaria"' in js
    assert 'externalRgbd ? "RGB / depth" : "Imagen / scan"' in js

    assert ".perception-evidence-grid" in css
    assert '.perception-evidence[data-tone="degraded"]' in css
    assert '.perception-evidence[data-tone="unavailable"]' in css
    assert "grid-template-columns: repeat(2, minmax(0, 1fr));" in css
    assert "overflow-wrap: anywhere" in css


def test_real_scan_acceptance_requires_completed_exploration_and_current_review() -> (
    None
):
    js = (STATIC_ROOT / "control.js").read_text(encoding="utf-8")

    assert "let realScanAcceptanceEvidence = null;" in js
    assert "function scanAcceptanceEvidence(perceptionPayload, runtimePayload)" in js
    assert 'gatewayJson("/api/runtime/action-state")' in js
    assert 'String(runtime.action || "") !== "explore_environment"' in js
    assert 'String(runtime.phase || "") !== "completed"' in js
    assert "Falta el action_id confirmado de la exploracion." in js
    assert "La revision expuesta no corresponde al inventario actual." in js
    assert "health.valid !== true" in js
    assert "health.stale === true" in js
    assert "function scanAcceptanceEvidenceMatches(expected, current)" in js
    assert "action_updated_at" in js
    assert "inventory_revision" in js

    accept_start = js.find("async function acceptRealScan()")
    repeat_start = js.find("async function repeatRealScan()", accept_start)
    accept_body = js[accept_start:repeat_start]
    assert accept_start != -1 and repeat_start != -1
    assert 'gatewayJson("/api/perception/inventory")' in accept_body
    assert 'gatewayJson("/api/runtime/action-state")' in accept_body
    assert "if (!currentEvidence.available)" in accept_body
    assert (
        "if (!realScanAcceptanceEvidence || !scanAcceptanceEvidenceMatches("
        in accept_body
    )
    assert accept_body.find("if (!currentEvidence.available)") < accept_body.find(
        "scan_coverage_complete: true"
    )
    assert "reason: scanAcceptanceReason(currentEvidence)" in accept_body
    assert "realScanReason.textContent = error.message;" in accept_body


def test_inventory_ui_exposes_live_object_facts_affordances_and_folded_json() -> None:
    html = (STATIC_ROOT / "control.html").read_text(encoding="utf-8")
    css = (STATIC_ROOT / "control.css").read_text(encoding="utf-8")
    js = (STATIC_ROOT / "control.js").read_text(encoding="utf-8")

    for element_id in (
        "perception-source-value",
        "perception-revision-value",
        "perception-change-value",
        "perception-rescan-recommendation",
        "perception-rescan-button",
        "perception-inventory-output",
    ):
        assert f'id="{element_id}"' in html
    inventory_details = html.split("Ver JSON tecnico del inventario", 1)[0].rsplit(
        '<details class="json-details perception-json-details">', 1
    )[1]
    assert " open" not in inventory_details

    assert "perception-object-facts" in js
    assert '["Fuente", item.source || inventory.source || "No disponible"]' in js
    assert '["Confianza", Number.isFinite(Number(item.confidence))' in js
    assert '["Distancia", Number.isFinite(Number(item.distance_m))' in js
    assert "Array.isArray(item.affordances)" in js
    assert 'affordanceLabel.textContent = "Affordances publicadas";' in js
    assert "perceptionAffordanceLabel(affordance)" in js
    assert "inventory: model.inventory" in js
    assert ".perception-object-facts" in css
    assert ".perception-affordances" in css


def test_scan_progress_revision_change_and_rescan_recommendation_are_accessible() -> (
    None
):
    html = (STATIC_ROOT / "control.html").read_text(encoding="utf-8")
    css = (STATIC_ROOT / "control.css").read_text(encoding="utf-8")
    js = (STATIC_ROOT / "control.js").read_text(encoding="utf-8")

    for element_id in (
        "perception-scan-status",
        "perception-scan-progress",
        "perception-scan-progress-label",
        "real-scan-status",
        "real-scan-progress",
        "real-scan-progress-label",
    ):
        assert f'id="{element_id}"' in html
    assert html.count("<progress") == 2
    assert 'id="perception-scan-status" role="status"' in html
    assert 'id="real-scan-status" role="status"' in html
    assert "function scanInventoryViewModel(payload, runtimePayload = null)" in js
    assert 'scanState === "scanning"' in js
    assert 'String(runtime.action || "") === "explore_environment"' in js
    assert 'busyRuntimePhases.has(String(runtime.phase || ""))' in js
    assert "inventoryChange.must_rescan === true" in js
    assert "review.must_rescan === true" in js
    assert 'status = "Inventario invalidado";' in js
    assert 'status = "Inventario obsoleto";' in js
    assert "!rescanRequired && inventoryAvailable" in js
    assert "recommendation = `Actualizacion requerida:" in js
    assert 'recommendation = "Actualizacion no necesaria:' in js
    assert 'progress.removeAttribute("value")' in js
    assert "progress.value = value" in js
    assert ".scan-progress-panel progress" in css
    assert '.rescan-recommendation[data-tone="warn"]' in css


def test_semantic_backend_status_is_a_live_non_actuating_boundary() -> None:
    html = (STATIC_ROOT / "control.html").read_text(encoding="utf-8")
    js = (STATIC_ROOT / "control.js").read_text(encoding="utf-8")

    assert 'id="semantic-backend-value" role="status"' in html
    assert 'aria-label="Estado del interprete semantico"' in html
    assert "status.active_backend" in js
    assert "status.configured_backend" in js
    assert "!status.may_publish_ros && !status.may_call_task_manager" in js


def test_hardware_confirmation_is_explicit_and_never_uses_client_counts() -> None:
    html = (STATIC_ROOT / "control.html").read_text(encoding="utf-8")
    js = (STATIC_ROOT / "control.js").read_text(encoding="utf-8")

    assert 'id="hardware-confirmation"' in html
    assert 'id="hardware-confirmation-confirm"' in html
    assert 'id="hardware-confirmation-cancel"' in html
    assert "function renderHardwareConfirmation(confirmation, commandText)" in js
    assert "hardware_challenge_id: hardwareConfirmation.challengeId" in js
    assert "hardware_confirm: true" in js
    assert "pendingHardwareConfirmation.sessionId !== dialogueSessionId" in js
    assert "La confirmacion de hardware ha caducado" in js
    assert "confirmation_count: 1" not in js
