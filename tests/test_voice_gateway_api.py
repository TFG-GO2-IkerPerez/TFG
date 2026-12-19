import io
import json
import urllib.error
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("fastapi")

from intent_parser import RuleIntentParser
from tests.asgi_client import ASGISyncClient as TestClient
from voice_gateway.app import ACTION_CONTRACT, create_app
from voice_gateway.asr import FasterWhisperTranscriber, transcriber_status
from voice_gateway.config import get_settings
from voice_gateway.semantic_interpreter import (
    SemanticInterpreter,
    extract_gemini_candidate_payload,
)


def build_test_client(
    tmp_path: Path, *, simulation_auto_execute_dialogue: bool = False
) -> TestClient:
    settings = replace(
        get_settings(),
        transcriber_backend="mock",
        use_ros_orchestrator=False,
        semantic_interpreter_backend="rules",
        semantic_interpreter_gemini_api_key="",
        semantic_interpreter_local_endpoint="",
        semantic_interpreter_release_tier="unpromoted",
        semantic_interpreter_strict_promotion=False,
        simulation_auto_execute_dialogue=simulation_auto_execute_dialogue,
        command_log_path=tmp_path / "mock_hw" / "command_log.jsonl",
        activity_root=tmp_path / "voice_gateway_activity",
        diagnostics_root=tmp_path / "diagnostics",
        activity_recent_limit=5,
    )
    return TestClient(create_app(settings))


def test_semantic_interpreter_default_timeout_matches_operator_profile(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(
        "VOICE_GATEWAY_SEMANTIC_INTERPRETER_TIMEOUT_SECONDS", raising=False
    )

    assert get_settings().semantic_interpreter_timeout_seconds == 3.0
    assert SemanticInterpreter().timeout_seconds == 3.0


def test_semantic_release_tier_is_reported_without_granting_authority(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TFG_SEMANTIC_RELEASE_TIER", "guarded_operational")
    monkeypatch.setenv("TFG_SEMANTIC_STRICT_PROMOTION", "0")
    settings = get_settings()
    interpreter = SemanticInterpreter(
        release_tier=settings.semantic_interpreter_release_tier,
        strict_promotion=settings.semantic_interpreter_strict_promotion,
    )

    status = interpreter.status()

    assert status["release_tier"] == "guarded_operational"
    assert status["strict_promotion"] is False
    assert status["may_publish_ros"] is False
    assert status["may_call_task_manager"] is False


def test_compose_voice_defaults_match_native_operator_profile(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in (
        "VOICE_GATEWAY_SEMANTIC_INTERPRETER_TIMEOUT_SECONDS",
        "VOICE_GATEWAY_SEMANTIC_INTERPRETER_GEMINI_MODEL",
        "VOICE_GATEWAY_SEMANTIC_INTERPRETER_GEMINI_MODELS",
        "VOICE_GATEWAY_TTS_BACKEND",
    ):
        monkeypatch.delenv(name, raising=False)

    settings = get_settings()
    compose = (
        Path(__file__).resolve().parents[1] / "compose" / "compose.yaml"
    ).read_text(encoding="utf-8")
    models = ",".join(settings.semantic_interpreter_gemini_models)

    assert (
        "VOICE_GATEWAY_SEMANTIC_INTERPRETER_TIMEOUT_SECONDS: "
        f"${{VOICE_GATEWAY_SEMANTIC_INTERPRETER_TIMEOUT_SECONDS:-{settings.semantic_interpreter_timeout_seconds}}}"
        in compose
    )
    assert (
        "VOICE_GATEWAY_SEMANTIC_INTERPRETER_GEMINI_MODEL: "
        f"${{VOICE_GATEWAY_SEMANTIC_INTERPRETER_GEMINI_MODEL:-{settings.semantic_interpreter_gemini_model}}}"
        in compose
    )
    assert (
        "VOICE_GATEWAY_SEMANTIC_INTERPRETER_GEMINI_MODELS: "
        f"${{VOICE_GATEWAY_SEMANTIC_INTERPRETER_GEMINI_MODELS:-{models}}}" in compose
    )
    assert (
        "VOICE_GATEWAY_TTS_BACKEND: "
        f"${{VOICE_GATEWAY_TTS_BACKEND:-{settings.tts_backend}}}" in compose
    )


def _localized_dialogue_inventory() -> dict[str, object]:
    return {
        "scenario": "lab_discovery",
        "mode": "localized_3d",
        "source": "semantic_discovery_ground_truth",
        "available": True,
        "detections": [
            {
                "object_id": "ball_blue_1",
                "object_class": "ball",
                "color": "blue",
                "confidence": 0.94,
                "validated": True,
                "localized": True,
                "distance_m": 1.1,
                "bearing_deg": -12.0,
                "approach_goal": {"x_m": 0.6, "y_m": -0.2, "yaw_deg": -8.0},
            },
            {
                "object_id": "bottle_green_1",
                "object_class": "bottle",
                "color": "green",
                "confidence": 0.9,
                "validated": True,
                "localized": True,
                "distance_m": 1.8,
                "bearing_deg": 22.0,
                "approach_goal": {"x_m": 1.1, "y_m": 0.3, "yaw_deg": 12.0},
            },
        ],
    }


def _orange_ball_inventory() -> dict[str, object]:
    return {
        "scenario": "lab_discovery",
        "mode": "localized_3d",
        "source": "semantic_discovery_ground_truth",
        "available": True,
        "detections": [
            {
                "object_id": "ball_orange_1",
                "object_class": "ball",
                "color": "orange",
                "confidence": 0.95,
                "validated": True,
                "localized": True,
                "distance_m": 1.2,
                "bearing_deg": 8.0,
                "approach_goal": {"x_m": 0.8, "y_m": 0.1, "yaw_deg": 5.0},
            }
        ],
    }


def test_health_endpoint(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    response = client.get("/api/health")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["transcriber"] == "mock"
    assert payload["asr"]["schema"] == "tfg.voice_gateway.asr.status.v1"
    assert payload["asr"]["backend"] == "mock"
    assert payload["asr"]["offline_ready"] is True
    assert payload["asr"]["execution_boundary"]["may_publish_ros"] is False
    assert payload["mode"] == "mock_runtime"
    assert payload["target_mode"] in {"SIMULATION", "HARDWARE"}
    assert payload["deployment_profile"] in {
        "SIMULATION",
        "HARDWARE_SAFE_LAB",
        "HARDWARE_MICRO_LAB",
        "HARDWARE_MAPPED_LAB",
        "HARDWARE_ARM_LAB",
        "HARDWARE_FULL_LAB",
    }
    assert payload["run_id"].startswith("run-")


def test_asr_status_endpoint_reports_non_actuating_mock_backend(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    response = client.get("/api/asr/status")

    assert response.status_code == 200
    payload = response.json()
    assert payload["backend"] == "mock"
    assert payload["available"] is True
    assert payload["offline_ready"] is True
    assert payload["release_ready"] is True
    assert payload["execution_boundary"] == {
        "may_publish_ros": False,
        "may_call_task_manager": False,
        "may_generate_motion_command": False,
        "role": "audio_to_text_only",
    }


def test_faster_whisper_status_is_config_only_and_flags_remote_model(
    tmp_path: Path,
) -> None:
    settings = replace(
        get_settings(),
        transcriber_backend="faster_whisper",
        faster_whisper_model="small",
        use_ros_orchestrator=False,
        command_log_path=tmp_path / "mock_hw" / "command_log.jsonl",
        activity_root=tmp_path / "voice_gateway_activity",
        diagnostics_root=tmp_path / "diagnostics",
    )

    payload = transcriber_status(settings)

    assert payload["backend"] == "faster_whisper"
    assert payload["requires_network"] is True
    assert payload["offline_ready"] is False
    assert payload["release_ready"] is False
    assert payload["available"] is False
    assert payload["execution_boundary"]["may_call_task_manager"] is False
    assert payload["config"]["model"] == "small"
    assert payload["config"]["model_is_local_path"] is False
    assert payload["config"]["model_download_allowed"] is False
    assert payload["config"]["runtime_start_allowed"] is False
    assert "bloqueara" in " ".join(payload["warnings"])


def test_faster_whisper_runtime_blocks_downloadable_model_by_default(
    tmp_path: Path,
) -> None:
    settings = replace(
        get_settings(),
        transcriber_backend="faster_whisper",
        faster_whisper_model="small",
        use_ros_orchestrator=False,
        command_log_path=tmp_path / "mock_hw" / "command_log.jsonl",
        activity_root=tmp_path / "voice_gateway_activity",
        diagnostics_root=tmp_path / "diagnostics",
    )

    with pytest.raises(RuntimeError, match="ruta local"):
        FasterWhisperTranscriber(settings)


def test_favicon_endpoint(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    response = client.get("/favicon.ico")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("image/svg+xml")


def test_home_page_contains_primary_controls(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    response = client.get("/")

    assert response.status_code == 200
    html = response.text
    assert "Go2W + D1" in html
    assert "Mantener para hablar" in html
    assert "Modo rapido" in html
    assert "quick-category-base" in html
    assert "/demo" in html


def test_demo_page_contains_visual_presentation(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    response = client.get("/demo")

    assert response.status_code == 200
    html = response.text
    assert "Consola HRI de voz para simulacion y laboratorio" in html
    assert "Flujo HRI" in html
    assert "Comandos de demostracion" in html
    assert "Herramientas operativas y laboratorio" in html
    assert "operator-launcher-list" in html
    assert "Acciones disponibles y bloqueadas ahora" in html
    assert "action-availability-list" in html
    assert "Baseline estable de simulacion" in html
    assert "simulation-baseline-list" in html
    assert "Estado operativo" in html
    assert 'id="operational-state"' in html
    assert 'id="operational-state-value">LISTO' in html
    assert "Timeline operativo" in html
    assert "Confirmar y ejecutar en simulacion" in html
    assert "Bloqueo sesion" in html
    assert "PARADA EXTREMA" in html
    assert "Voz del asistente por altavoz local" in html
    assert "Repetir respuesta" in html
    assert "Comprobando Piper local / navegador" in html
    assert 'data-mode-option="SIMULATION"' in html
    assert 'data-mode-option="HARDWARE_SAFE_LAB"' in html
    assert 'data-mode-option="HARDWARE_MICRO_LAB"' in html
    assert 'data-mode-option="HARDWARE_FULL_LAB"' in html
    assert "Modo exposicion" in html
    assert "presentation-critical" in html
    assert "Cargando lanzadores, comandos, smokes y rutas de evidencia" in html
    assert "Enfoque del TFG" in html
    assert "Plan de laboratorio real" in html
    assert "Resumen operativo de laboratorio" in html
    assert "Frases por perfil" in html
    assert "Checklist Go2 real" in html
    assert "Kit portable de interaccion" in html
    assert "Capacidades del asistente" in html
    assert "asr-notice" in html
    assert "data-command" in html
    assert "/api/lab-interaction-kit" in html
    assert "/api/lab-session-checklist" in html
    assert "/api/lab-day-brief" in html
    assert "/api/lab-voice-cheatsheet" in html
    assert "/api/operator-launchers" in html
    assert "/api/action-availability" in html
    assert "/api/simulation-baseline" in html
    assert "/api/project-framing" in html


def test_demo_script_tracks_operator_visible_runtime_states(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    response = client.get("/static/demo.js")

    assert response.status_code == 200
    script = response.text
    assert 'ready: "LISTO"' in script
    assert 'listening: "ESCUCHANDO"' in script
    assert 'interpreting: "INTERPRETANDO"' in script
    assert 'awaiting_confirmation: "ESPERANDO CONFIRMACION"' in script
    assert 'executing: "EJECUTANDO"' in script
    assert 'blocked: "BLOQUEADO"' in script
    assert 'emergency: "EMERGENCIA"' in script
    assert 'setOperationalState("emergency")' in script
    assert 'flow.className = "activity-item-flow"' in script
    assert 'flowSteps.push("esperando confirmacion")' in script
    assert 'flowSteps.push("bloqueada")' in script
    assert "outcome?.safety?.allowed === false" in script


def test_simulation_baseline_endpoint_exposes_frozen_regression_contract(
    tmp_path: Path,
) -> None:
    client = build_test_client(tmp_path)

    response = client.get("/api/simulation-baseline")

    assert response.status_code == 200
    payload = response.json()
    assert payload["version"] == "2026.06.simulation-baseline-v1"
    assert payload["status"] == "frozen_for_regression"
    assert payload["summary"]["robot_real_scope"] == "excluded_from_this_baseline"
    assert payload["summary"]["runtime_components"] >= 5
    assert payload["summary"]["scenarios"] >= 5
    assert payload["summary"]["regression_steps"] >= 6
    assert payload["current"]["deployment_profile"] in {
        "SIMULATION",
        "HARDWARE_SAFE_LAB",
        "HARDWARE_MICRO_LAB",
        "HARDWARE_MAPPED_LAB",
        "HARDWARE_ARM_LAB",
        "HARDWARE_FULL_LAB",
    }
    commands = {step["command"] for step in payload["quick_regression"]}
    assert (
        "./scripts/run_voice_nav2_demo.sh --backend mock --headless --no-browser"
        in commands
    )
    assert "./scripts/smoke_voice_nav2_motion.sh" in commands
    assert "./scripts/smoke_voice_nav2_contract.sh" in commands
    assert "./scripts/smoke_voice_nav2_action_catalog.sh" in commands
    assert "./scripts/smoke_voice_nav2_stress.sh" in commands
    assert "./scripts/validate_hri_offline_release.sh" in commands
    assert (
        "No se toca robot real en baseline de simulacion."
        in payload["safety_invariants"]
    )
    assert payload["linked_endpoints"]["emergency_stop"] == "/api/emergency-stop"


def test_operator_launchers_endpoint_exposes_visual_tools_and_smokes(
    tmp_path: Path,
) -> None:
    client = build_test_client(tmp_path)

    response = client.get("/api/operator-launchers")

    assert response.status_code == 200
    payload = response.json()
    assert payload["version"].startswith("2026.06.")
    assert payload["current"]["deployment_profile"] in {
        "SIMULATION",
        "HARDWARE_SAFE_LAB",
        "HARDWARE_MICRO_LAB",
        "HARDWARE_MAPPED_LAB",
        "HARDWARE_ARM_LAB",
        "HARDWARE_FULL_LAB",
    }
    groups = {group["id"]: group for group in payload["groups"]}
    assert {
        "visualizers",
        "safety",
        "scenarios_and_maps",
        "validation",
        "go2_lab",
        "logs_and_reports",
    } <= set(groups)

    items = {item["id"]: item for group in payload["groups"] for item in group["items"]}
    assert items["v2_launch_voice_nav2"]["label"] == "V2 00 Lanzar demo Voz real"
    assert items["v2_open_rviz"]["command"].startswith("rviz2 -d")
    assert items["v2_open_gazebo"]["command"] == "gzclient"
    assert items["v2_hard_stop"]["safety"] == "priority_stop"
    assert (
        items["offline_release"]["command"]
        == "./scripts/validate_hri_offline_release.sh"
    )
    assert items["semantic_interpreter_benchmark"]["mode"] == "OFFLINE"
    assert (
        items["semantic_interpreter_benchmark"]["command"]
        == "./scripts/benchmark_semantic_interpreters.sh --backend rules --compact"
    )
    assert items["semantic_interpreter_benchmark"]["safety"] == "no_hardware"
    assert items["phase_audit"]["command"] == "./scripts/audit_hri_project_phases.sh"
    assert items["go2_safe_voice"]["mode"] == "HARDWARE_SAFE_LAB"
    assert items["go2_safe_voice"]["safety"] == "movement_blocked"


@pytest.mark.parametrize(
    ("robot_profile", "robot_label"),
    [
        (None, "Go2 visual"),
        ("go2_visual", "Go2 visual"),
        ("turtlebot_legacy", "Robot simulado"),
    ],
)
def test_simulation_api_uses_profile_aware_robot_labels(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    robot_profile: str | None,
    robot_label: str,
) -> None:
    if robot_profile is None:
        monkeypatch.delenv("TFG_SIM_ROBOT_PROFILE", raising=False)
        expected_profile = "go2_visual"
    else:
        monkeypatch.setenv("TFG_SIM_ROBOT_PROFILE", robot_profile)
        expected_profile = robot_profile
    client = build_test_client(tmp_path)

    action_contract = client.get("/api/action-contract").json()
    simulation = action_contract["deployment_modes"]["SIMULATION"]
    assert simulation["robot_profile"] == expected_profile
    assert simulation["robot_label"] == robot_label
    assert robot_label in simulation["base_motion"]
    assert "TurtleBot" not in simulation["base_motion"]

    launchers = client.get("/api/operator-launchers").json()
    assert launchers["current"]["simulation_robot_profile"] == expected_profile
    assert launchers["current"]["simulation_robot_label"] == robot_label
    items = {
        item["id"]: item for group in launchers["groups"] for item in group["items"]
    }
    assert robot_label in items["v2_open_gazebo"]["purpose"]
    assert "TurtleBot" not in items["v2_open_gazebo"]["purpose"]


def test_action_availability_endpoint_summarizes_profiles(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    response = client.get("/api/action-availability")

    assert response.status_code == 200
    payload = response.json()
    assert payload["version"].startswith("2026.06.")
    assert payload["current"]["profile_key"] == "simulation"
    assert payload["current_profile"]["label"] == "SIMULATION"
    assert payload["current_profile"]["summary"]["available"] > 0

    profiles = payload["profiles"]
    assert set(profiles) == {
        "simulation",
        "lab_safe",
        "lab_micro",
        "lab_mapped",
        "lab_arm",
        "lab_full",
    }
    lab_safe = profiles["lab_safe"]["actions_by_bucket"]
    lab_micro = profiles["lab_micro"]["actions_by_bucket"]
    lab_safe_available = {item["action"] for item in lab_safe["available"]}
    lab_safe_blocked = {item["action"] for item in lab_safe["blocked"]}
    lab_micro_gated = {item["action"] for item in lab_micro["gated"]}

    assert {"stop", "report_status", "take_snapshot"} <= lab_safe_available
    assert {"move_forward", "go_to_pose", "arm_ready"} <= lab_safe_blocked
    assert {"move_forward", "turn_left", "approach_marker"} <= lab_micro_gated

    stop_guidance = next(
        item["operator_guidance"]
        for item in lab_safe["available"]
        if item["action"] == "stop"
    )
    move_guidance = next(
        item["operator_guidance"]
        for item in lab_micro["gated"]
        if item["action"] == "move_forward"
    )
    nav_guidance = next(
        item["operator_guidance"]
        for item in lab_safe["blocked"]
        if item["action"] == "go_to_pose"
    )
    assert stop_guidance["risk_level"] == "low_read_only"
    assert "canal de parada" in stop_guidance["requirements"][0]
    assert move_guidance["requirements"] == ["TFG_GO2_REAL_MOTION_ENABLE=1"]
    assert "smoke fisico" in move_guidance["next_step"]
    assert nav_guidance["risk_level"] == "blocked_by_profile"
    assert "mapa/geofence real" in nav_guidance["next_step"]
    assert payload["linked_endpoints"]["action_contract"] == "/api/action-contract"


def test_preview_text_command_does_not_execute(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    response = client.post(
        "/api/preview-command",
        json={"text": "robot, navega a x 1 y 2", "source": "test_preview"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["command"]["action"] == "go_to_pose"
    assert payload["safety"]["requires_confirmation"] is True
    assert payload["preview"]["requires_confirmation"] is True

    activity_response = client.get("/api/activity/recent?limit=2")
    assert activity_response.status_code == 200
    assert activity_response.json()["items"] == []


def test_audio_preview_transcribes_without_executing(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    response = client.post(
        "/api/audio-preview",
        data={"mock_transcript": "robot para"},
        files={"audio": ("sample.webm", b"fake-audio", "audio/webm")},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["transcription"]["transcript"] == "robot para"
    assert payload["command"]["action"] == "stop"
    assert payload["preview"]["requires_confirmation"] is False


def test_text_command_flow(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    response = client.post(
        "/api/text-command",
        json={
            "text": "robot, avanza medio metro",
            "auto_confirm": False,
            "source": "test",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["command"]["action"] == "move_forward"
    assert payload["outcome"]["requires_confirmation"] is False
    assert payload["outcome"]["executed"] is True

    activity_response = client.get("/api/activity/recent?limit=2")
    assert activity_response.status_code == 200
    activity_payload = activity_response.json()
    assert len(activity_payload["items"]) == 1
    assert activity_payload["items"][0]["input_type"] == "text"
    assert activity_payload["items"][0]["audio_url"] is None
    assert activity_payload["items"][0]["run_id"].startswith("run-")
    assert activity_payload["items"][0]["command_id"].startswith("cmd-")
    assert activity_payload["items"][0]["mode"] == "mock_runtime"
    assert activity_payload["items"][0]["durations"]["total_seconds"] >= 0.0


def test_text_command_recovers_misheard_unknown_via_speech_aid(tmp_path: Path) -> None:
    # "aborda" es un mishear de "aborta" que el parser cerrado no entiende; la ayuda
    # de voz lo recupera (re-parseado por el parser cerrado) y se ejecuta.
    client = build_test_client(tmp_path)
    response = client.post(
        "/api/text-command",
        json={"text": "aborda a zona segura", "auto_confirm": True, "source": "test"},
    )
    assert response.status_code == 200
    assert response.json()["command"]["action"] == "emergency_abort_to_safe_zone"


def test_text_command_recovers_fotografia_to_snapshot(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)
    response = client.post(
        "/api/text-command",
        json={"text": "saca una fotografia", "auto_confirm": True, "source": "test"},
    )
    assert response.status_code == 200
    assert response.json()["command"]["action"] == "take_snapshot"


def test_text_command_recovers_unknown_via_semantic_interpreter_candidate(
    tmp_path: Path,
) -> None:
    client = build_test_client(tmp_path)

    response = client.post(
        "/api/text-command",
        json={
            "text": "ensenarme la botella verde",
            "auto_confirm": True,
            "source": "test",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["command"]["action"] == "take_snapshot"
    assert payload["command"]["source"] == "test+semantic_interpreter"
    assert payload["outcome"]["executed"] is True
    recovery = payload["semantic_recovery"]
    assert recovery["applied"] is True
    assert recovery["method"] == "semantic_interpreter"
    assert recovery["canonical_text"] == "robot, saca una foto de la botella verde"
    assert recovery["candidate_source"] == "deterministic_rules"


def test_text_command_cloud_semantic_recovery_requires_action_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = 0

    class _FakeResponse:
        def __enter__(self) -> "_FakeResponse":
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def read(self) -> bytes:
            candidate = {
                "intent": "take_snapshot",
                "requested_action": "take_snapshot",
                "object": {
                    "class": "ball",
                    "color": "orange",
                    "reference": "nearest",
                },
                "ambiguity": "none",
                "candidate_status": "proposed",
                "confidence": 0.82,
            }
            return json.dumps({"output_text": json.dumps(candidate)}).encode("utf-8")

    def _fake_urlopen(request: object, timeout: float) -> _FakeResponse:
        nonlocal calls
        calls += 1
        assert timeout == 2.0
        body = json.loads(request.data.decode("utf-8"))
        assert body["model"] == "gemini-test"
        return _FakeResponse()

    monkeypatch.setattr(
        "voice_gateway.semantic_interpreter.urllib.request.urlopen",
        _fake_urlopen,
    )
    settings = replace(
        get_settings(),
        transcriber_backend="mock",
        use_ros_orchestrator=False,
        command_log_path=tmp_path / "mock_hw" / "command_log.jsonl",
        activity_root=tmp_path / "voice_gateway_activity",
        diagnostics_root=tmp_path / "diagnostics",
        activity_recent_limit=5,
        semantic_interpreter_backend="cloud_gemini",
        semantic_interpreter_timeout_seconds=2.0,
        semantic_interpreter_gemini_api_key="test-key",
        semantic_interpreter_gemini_model="gemini-test",
        semantic_interpreter_gemini_endpoint=(
            "https://generativelanguage.googleapis.com/v1beta/interactions"
        ),
        semantic_interpreter_local_endpoint="",
        semantic_interpreter_local_first_before_cloud=False,
    )
    client = TestClient(create_app(settings))
    client.app.state.perception_inventory_store.update(_orange_ball_inventory())

    response = client.post(
        "/api/text-command",
        json={
            "text": "blorpea la pelota naranja",
            "auto_confirm": True,
            "source": "test",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["command"]["action"] == "unknown"
    assert payload["command"]["source"] == "test"
    assert payload["outcome"]["accepted"] is False
    assert payload["outcome"]["executed"] is False
    assert payload["semantic_recovery"] == {"applied": False}
    assert calls == 1


def test_text_command_garbage_stays_unknown_not_invented(tmp_path: Path) -> None:
    # No se inventa una accion: lo que no se entiende sigue UNKNOWN (sin ejecutar).
    client = build_test_client(tmp_path)
    response = client.post(
        "/api/text-command",
        json={"text": "ponme un cafe", "auto_confirm": True, "source": "test"},
    )
    assert response.status_code == 200
    assert response.json()["command"]["action"] == "unknown"
    assert response.json()["outcome"]["accepted"] is False


def test_audio_command_recovers_misheard_unknown_via_speech_aid(
    tmp_path: Path,
) -> None:
    # La VOZ es donde mas mishears hay: el mismo recobro aplica en /api/audio-command.
    client = build_test_client(tmp_path)
    response = client.post(
        "/api/audio-command",
        data={"mock_transcript": "aborda a zona segura", "auto_confirm": "true"},
        files={"audio": ("sample.webm", b"fake-audio", "audio/webm")},
    )
    assert response.status_code == 200
    assert response.json()["command"]["action"] == "emergency_abort_to_safe_zone"


def test_audio_command_requires_confirmation_for_arm(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    response = client.post(
        "/api/audio-command",
        data={"mock_transcript": "abre pinza", "auto_confirm": "false"},
        files={"audio": ("sample.webm", b"fake-audio", "audio/webm")},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["transcription"]["backend"] == "mock"
    assert payload["command"]["action"] == "gripper_open"
    assert payload["outcome"]["requires_confirmation"] is True
    assert payload["outcome"]["executed"] is False

    activity_response = client.get("/api/activity/recent?limit=2")
    assert activity_response.status_code == 200
    activity_payload = activity_response.json()
    assert len(activity_payload["items"]) == 1
    recent = activity_payload["items"][0]
    assert recent["input_type"] == "audio"
    assert recent["audio_url"] is not None
    audio_response = client.get(recent["audio_url"])
    assert audio_response.status_code == 200
    assert audio_response.content == b"fake-audio"


def test_metrics_and_diagnostics_endpoints(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    response = client.post(
        "/api/text-command",
        json={
            "text": "robot para",
            "auto_confirm": False,
            "source": "test_metrics",
        },
    )

    assert response.status_code == 200

    metrics_response = client.get("/api/metrics")
    assert metrics_response.status_code == 200
    metrics_payload = metrics_response.json()
    assert metrics_payload["totals"]["commands"] == 1
    assert metrics_payload["by_source"]["test_metrics"] == 1
    assert metrics_payload["by_action"]["stop"] == 1
    assert metrics_payload["mode"] == "mock_runtime"

    summary_response = client.get("/api/diagnostics/summary")
    assert summary_response.status_code == 200
    summary_payload = summary_response.json()
    assert summary_payload["run_id"].startswith("run-")
    assert summary_payload["paths"]["diagnostics_root"].endswith("diagnostics")
    assert summary_payload["artifacts"]["recent_activity_count"] == 1
    assert summary_payload["artifacts"]["bundle_latest_exists"] is False

    bundle_response = client.get("/api/diagnostics/bundle/latest")
    assert bundle_response.status_code == 404


def test_emergency_stop_endpoint_executes_plain_stop(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    response = client.post("/api/emergency-stop")

    assert response.status_code == 200
    payload = response.json()
    assert payload["command"]["action"] == "stop"
    assert payload["outcome"]["executed"] is True
    assert payload["emergency_stop"]["kind"] == "hard_stop"
    assert payload["emergency_stop"]["safe_zone_navigation_started"] is False
    assert payload["emergency_stop"]["direct_zero_twist_published"] is False

    metrics_response = client.get("/api/metrics")
    assert metrics_response.status_code == 200
    metrics_payload = metrics_response.json()
    assert metrics_payload["by_action"]["stop"] == 1
    assert metrics_payload["by_source"]["demo_hard_stop"] == 1


class _FakeRosClient:
    instances: list["_FakeRosClient"] = []

    def __init__(self, service_name: str, *, language: str) -> None:
        self.service_name = service_name
        self.language = language
        self.calls: list[dict[str, object]] = []
        self.zero_twist_calls = 0
        self.instances.append(self)

    def publish_zero_twist(self) -> bool:
        self.zero_twist_calls += 1
        return True

    def submit_text_command(self, **kwargs: object) -> dict[str, object]:
        self.calls.append(dict(kwargs))
        text = str(kwargs.get("text", ""))
        source = str(kwargs.get("source", "test"))
        return {
            "transcription": {
                "backend": "text",
                "transcript": text,
                "language": self.language,
            },
            "command": {
                "raw_text": text,
                "normalized_text": text,
                "action": "stop",
                "target": "base",
                "parameters": {},
                "confidence": None,
                "requires_confirmation": False,
                "required_confirmations": 0,
                "confirmations_provided": int(kwargs.get("confirmation_count") or 0),
                "source": source,
                "matched_rule": None,
            },
            "outcome": {
                "accepted": True,
                "executed": True,
                "requires_confirmation": False,
                "message": "stop enviado",
            },
        }


def _build_ros_proxy_test_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[TestClient, _FakeRosClient]:
    _FakeRosClient.instances.clear()
    monkeypatch.setattr("voice_gateway.app.RosOrchestratorClient", _FakeRosClient)
    settings = replace(
        get_settings(),
        transcriber_backend="mock",
        use_ros_orchestrator=True,
        command_log_path=tmp_path / "mock_hw" / "command_log.jsonl",
        activity_root=tmp_path / "voice_gateway_activity",
        diagnostics_root=tmp_path / "diagnostics",
        activity_recent_limit=5,
    )
    client = TestClient(create_app(settings))
    return client, _FakeRosClient.instances[-1]


def test_emergency_stop_ros_proxy_forwards_command_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, fake_ros = _build_ros_proxy_test_client(tmp_path, monkeypatch)

    response = client.post("/api/emergency-stop")

    assert response.status_code == 200
    assert fake_ros.zero_twist_calls == 1
    assert fake_ros.calls[-1]["command_id"]
    activity = client.get("/api/activity/recent?limit=1").json()["items"][0]
    assert fake_ros.calls[-1]["command_id"] == activity["command_id"]


def test_audio_command_ros_proxy_forwards_command_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, fake_ros = _build_ros_proxy_test_client(tmp_path, monkeypatch)

    response = client.post(
        "/api/audio-command",
        data={"mock_transcript": "robot para", "auto_confirm": "true"},
        files={"audio": ("sample.webm", b"fake-audio", "audio/webm")},
    )

    assert response.status_code == 200
    assert fake_ros.calls[-1]["command_id"]
    activity = client.get("/api/activity/recent?limit=1").json()["items"][0]
    assert fake_ros.calls[-1]["command_id"] == activity["command_id"]
    entries = client.get("/api/hri/queue").json()["entries"]
    assert len(entries) == 1
    assert entries[0]["command_id"] == fake_ros.calls[-1]["command_id"]
    assert entries[0]["source"] == "audio"
    assert entries[0]["state"] == "completed"


def test_audio_command_local_records_once_and_settles_from_action_state(
    tmp_path: Path,
) -> None:
    client = build_test_client(tmp_path)

    response = client.post(
        "/api/audio-command",
        data={"mock_transcript": "robot, avanza medio metro", "auto_confirm": "true"},
        files={"audio": ("sample.webm", b"fake-audio", "audio/webm")},
    )

    assert response.status_code == 200
    assert response.json()["outcome"]["executed"] is True
    activity = client.get("/api/activity/recent?limit=1").json()["items"][0]
    command_id = activity["command_id"]
    entries = client.get("/api/hri/queue").json()["entries"]
    assert len(entries) == 1
    assert entries[0]["command_id"] == command_id
    assert entries[0]["source"] == "audio"
    assert entries[0]["state"] == "executing"

    client.app.state.runtime_action_store.update(
        {
            "command_id": command_id,
            "action_id": "audio-local-action",
            "phase": "navigating",
            "action": "move_forward",
        }
    )
    client.app.state.runtime_action_store.update(
        {
            "action_id": "audio-local-action",
            "phase": "completed",
            "action": "move_forward",
        }
    )

    settled = client.get("/api/hri/queue").json()["entries"]
    assert len(settled) == 1
    assert settled[0]["command_id"] == command_id
    assert settled[0]["linked_action_id"] == "audio-local-action"
    assert settled[0]["state"] == "completed"


def test_text_command_ros_proxy_blocks_outside_geofence_before_ros(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, fake_ros = _build_ros_proxy_test_client(tmp_path, monkeypatch)

    response = client.post(
        "/api/text-command",
        json={
            "text": "robot, navega a x 4.2 y 0",
            "auto_confirm": True,
            "source": "test_geofence",
            "allow_preempt": True,
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["command"]["action"] == "go_to_pose"
    assert payload["outcome"]["accepted"] is False
    assert payload["outcome"]["executed"] is False
    assert payload["outcome"]["safety"]["allowed"] is False
    assert "geofence" in payload["outcome"]["safety"]["reason"]
    assert fake_ros.calls == []


def test_audio_command_ros_proxy_blocks_outside_geofence_before_ros(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, fake_ros = _build_ros_proxy_test_client(tmp_path, monkeypatch)

    response = client.post(
        "/api/audio-command",
        data={
            "mock_transcript": "robot, navega a x 4.2 y 0",
            "auto_confirm": "true",
        },
        files={"audio": ("sample.webm", b"fake-audio", "audio/webm")},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["command"]["action"] == "go_to_pose"
    assert payload["outcome"]["accepted"] is False
    assert payload["outcome"]["executed"] is False
    assert payload["outcome"]["safety"]["allowed"] is False
    assert "geofence" in payload["outcome"]["safety"]["reason"]
    assert fake_ros.calls == []


def test_action_contract_endpoint_lists_demo_actions(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    response = client.get("/api/action-contract")

    assert response.status_code == 200
    payload = response.json()
    actions = {item["action"] for item in payload["actions"]}
    assert "go_to_pose" in actions
    assert "move_backward" in actions
    assert "turn_left" in actions
    assert "turn_right" in actions
    assert "take_snapshot" in actions
    assert "patrol_route" in actions
    assert "patrol_hazardous_zones" in actions
    assert "emergency_abort_to_safe_zone" in actions
    assert "inspect_hazard_zone" in actions
    assert "explore_environment" in actions
    assert "find_visual_target" in actions
    assert "pick_marker_object" in actions
    assert payload["version"] == "2026.06.sim-real-lab-contract-v11"
    assert payload["safety"]["unknown"] == "dialogue_clarification_no_execution"
    assert payload["safety"]["hard_stop_endpoint"] == "/api/emergency-stop"
    assert (
        payload["dynamic_environment"]["update_endpoint"] == "/api/update-environment"
    )
    assert payload["deployment_modes"]["HARDWARE_SAFE_LAB"]["base_motion"].startswith(
        "blocked"
    )
    assert payload["deployment_modes"]["HARDWARE_MICRO_LAB"]["base_motion"].startswith(
        "enabled only"
    )
    assert payload["lab_plan_endpoint"] == "/api/lab-plan"
    assert payload["lab_interaction_kit_endpoint"] == "/api/lab-interaction-kit"
    assert payload["lab_session_checklist_endpoint"] == "/api/lab-session-checklist"
    assert payload["lab_day_brief_endpoint"] == "/api/lab-day-brief"
    assert payload["lab_voice_cheatsheet_endpoint"] == "/api/lab-voice-cheatsheet"
    assert payload["project_framing_endpoint"] == "/api/project-framing"
    assert payload["runtime_contract_endpoint"] == "/api/runtime-contract"
    assert (
        payload["go2_real_adapter_contract_endpoint"]
        == "/api/go2-real-adapter-contract"
    )
    assert payload["semantic_frame_schema_endpoint"] == "/api/semantic-frame-schema"
    assert (
        payload["semantic_interpreter_candidate_schema_endpoint"]
        == "/api/semantic-interpreter-candidate-schema"
    )
    assert payload["semantic_interpret_endpoint"] == "/api/semantic-interpret"
    assert payload["assistant_graph_endpoint"] == "/api/assistant-graph"
    assert payload["assistant_capabilities_endpoint"] == "/api/assistant-capabilities"
    assert payload["dialogue_playbooks_endpoint"] == "/api/dialogue-playbooks"
    assert payload["dialogue_turn_endpoint"] == "/api/dialogue-turn"
    assert payload["dialogue_execute_endpoint"] == "/api/dialogue-execute"
    assert payload["hri_contract_audit_endpoint"] == "/api/hri-contract-audit"
    assert payload["asr_status_endpoint"] == "/api/asr/status"
    assert payload["tts_status_endpoint"] == "/api/tts/status"
    assert payload["tts_speak_endpoint"] == "/api/tts/speak"
    required_profiles = {
        "simulation",
        "lab_safe",
        "lab_micro",
        "lab_mapped",
        "lab_arm",
        "lab_full",
    }
    assert all("profiles" in item for item in payload["actions"])
    assert all(
        required_profiles <= set(item["profiles"]) for item in payload["actions"]
    )


def test_arm_action_profiles_are_permanently_simulation_only(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    response = client.get("/api/action-contract")

    assert response.status_code == 200
    payload = response.json()
    arm_actions = {
        "pick_marker_object",
        "arm_ready",
        "arm_stow",
        "gripper_open",
        "gripper_close",
        "grasp_object",
        "press_button",
    }
    hardware_profiles = {
        "lab_safe",
        "lab_micro",
        "lab_mapped",
        "lab_arm",
        "lab_full",
    }
    expected_block = (
        "bloqueado permanentemente: D1 es exclusivamente de simulacion; "
        "no se conecta ni actua en Go2 real"
    )

    for item in payload["actions"]:
        if item["action"] not in arm_actions:
            continue
        profiles = item["profiles"]
        assert "mock" in profiles["simulation"].lower()
        assert {profiles[profile] for profile in hardware_profiles} == {expected_block}
        assert all(
            "habilitable" not in profiles[profile].lower()
            for profile in hardware_profiles
        )


def test_assistant_graph_closes_historical_hardware_arm_alias(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    response = client.get("/api/assistant-graph")

    assert response.status_code == 200
    rules = response.json()["global_safety_rules"]
    assert (
        "HARDWARE_ARM_LAB is a closed historical alias; arm actions remain "
        "permanently unavailable because D1 is simulation-only."
    ) in rules
    assert not any("D1/MoveIt real contract" in rule for rule in rules)


def test_semantic_frame_schema_endpoint_exposes_strict_closed_router_contract(
    tmp_path: Path,
) -> None:
    client = build_test_client(tmp_path)

    response = client.get("/api/semantic-frame-schema")

    assert response.status_code == 200
    payload = response.json()
    schema = payload["schema"]
    assert payload["version"] == "2026.05.semantic-frame-schema-endpoint-v1"
    assert schema["$id"] == "https://tfg.local/schemas/semantic-frame-v1.json"
    assert schema["additionalProperties"] is False
    assert schema["properties"]["router"]["const"] == "closed_graph_orchestrator"
    assert schema["properties"]["external_model"]["const"] == "disabled"
    assert "execution_contract" in schema["required"]
    assert "profile" in schema["required"]

    turn = client.post(
        "/api/dialogue-turn",
        json={"text": "robot, empuja la pelota naranja", "session_id": "schema-test"},
    )
    assert turn.status_code == 200
    frame = turn.json()["semantic_frame"]
    assert set(frame) == set(schema["required"])
    assert frame["version"] == schema["properties"]["version"]["const"]
    assert frame["router"] == schema["properties"]["router"]["const"]
    assert frame["external_model"] == schema["properties"]["external_model"]["const"]
    assert frame["intent_type"] in schema["properties"]["intent_type"]["enum"]
    assert (
        frame["execution_contract"]
        in schema["properties"]["execution_contract"]["enum"]
    )


def test_semantic_interpreter_candidate_schema_is_non_executing_boundary(
    tmp_path: Path,
) -> None:
    client = build_test_client(tmp_path)

    response = client.get("/api/semantic-interpreter-candidate-schema")

    assert response.status_code == 200
    payload = response.json()
    schema = payload["schema"]
    assert (
        payload["version"]
        == "2026.07.semantic-interpreter-candidate-schema-endpoint-v2"
    )
    assert payload["runtime_status"] == "rules_backend_active_optional_models_disabled"
    assert payload["interpret_endpoint"] == "/api/semantic-interpret"
    assert payload["provider"]["active_backend"] == "rules"
    assert payload["backend_contract"]["supported_backends"] == [
        "rules",
        "local_model",
        "api_model",
        "cloud_gemini",
    ]
    assert payload["backend_contract"]["fallback_required"] is True
    assert {
        "que ves",
        "mira alrededor",
        "ayuda",
        "no se que hacer",
        "que puedo decirte",
        "dime tus opciones",
        "quiero probar la demo",
        "guiame por la demo",
        "empezamos",
        "por donde empiezo la simulacion",
    } <= set(payload["backend_contract"]["dialogue_only_text_fragments"])
    assert payload["backend_contract"]["forbidden_capabilities"] == [
        "publish_ros",
        "call_task_manager",
        "execute_motion",
    ]
    assert (
        schema["$id"]
        == "https://tfg.local/schemas/semantic-interpreter-candidate-v2.json"
    )
    assert schema["additionalProperties"] is False
    assert schema["properties"]["router"]["const"] == "semantic_interpreter_candidate"
    assert schema["properties"]["source"]["enum"] == [
        "deterministic_rules",
        "local_model",
        "api_model",
    ]
    assert "safety" in schema["required"]
    assert "constraints" in schema["required"]
    assert "reparse_hint" in schema["required"]
    reparse_hint_schema = schema["properties"]["reparse_hint"]
    assert reparse_hint_schema["additionalProperties"] is False
    assert (
        reparse_hint_schema["properties"]["parser_source"]["const"]
        == "rule_intent_parser"
    )
    assert (
        "speech_aid_recovery"
        in reparse_hint_schema["properties"]["mapping_reason"]["enum"]
    )
    safety_schema = schema["properties"]["safety"]
    assert safety_schema["additionalProperties"] is False
    assert safety_schema["properties"]["may_publish_ros"]["const"] is False
    assert safety_schema["properties"]["may_call_task_manager"]["const"] is False
    assert safety_schema["properties"]["must_pass_graph_validation"]["const"] is True
    assert safety_schema["properties"]["must_pass_safety_supervisor"]["const"] is True

    property_names: set[str] = set()

    def collect_property_names(node: object) -> None:
        if isinstance(node, dict):
            properties = node.get("properties")
            if isinstance(properties, dict):
                property_names.update(str(key) for key in properties)
            for value in node.values():
                collect_property_names(value)
        elif isinstance(node, list):
            for value in node:
                collect_property_names(value)

    collect_property_names(schema)
    forbidden_execution_fields = {
        "cmd_vel",
        "ros_topic",
        "ros_service",
        "ros_action",
        "task_manager_call",
        "twist",
        "pose_goal",
        "nav2_goal",
    }
    assert property_names.isdisjoint(forbidden_execution_fields)


def test_dialogue_turn_attaches_non_actuating_semantic_interpreter_candidate(
    tmp_path: Path,
) -> None:
    client = build_test_client(tmp_path)

    response = client.post(
        "/api/dialogue-turn",
        json={
            "text": "robot, empuja la pelota naranja",
            "session_id": "semantic-dialogue",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    attached = payload["semantic_interpreter"]
    assert attached["enabled"] is True
    assert attached["provider"]["active_backend"] == "rules"
    assert attached["validation"]["schema_status"] == "ok"
    assert attached["validation"]["policy_status"] == "ok"
    assert attached["candidate"]["requested_action"] == "push"
    assert attached["candidate"]["object"]["class"] == "ball"
    assert attached["candidate"]["safety"]["may_publish_ros"] is False
    assert attached["candidate"]["safety"]["may_call_task_manager"] is False
    assert attached["execution_boundary"]["executed"] is False
    assert payload["semantic_frame"]["router"] == "closed_graph_orchestrator"
    assert payload["semantic_frame"]["external_model"] == "disabled"


def test_dialogue_turn_recovers_unknown_status_question_via_semantic_reparse(
    tmp_path: Path,
) -> None:
    client = build_test_client(tmp_path)

    response = client.post(
        "/api/dialogue-turn",
        json={
            "text": "donde estas",
            "session_id": "semantic-dialogue-recovery",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    attached = payload["semantic_interpreter"]
    assert payload["blocked"] is False
    assert payload["candidate_action"] == "report_status"
    assert payload["command"]["action"] == "report_status"
    assert payload["safety"]["allowed"] is True
    assert payload["semantic_frame"]["requested_action"] == "report_status"
    assert payload["semantic_frame"]["command_action"] == "report_status"
    assert payload["spoken_response"].strip()
    recovery = attached["recovery"]
    assert recovery["applied"] is True
    assert recovery["method"] == "semantic_interpreter"
    assert recovery["canonical_text"] == "robot, estado"
    assert recovery["reason"] == "unknown_intent_reparsed_by_closed_parser"
    assert recovery["candidate_source"] == "deterministic_rules"
    assert attached["execution_boundary"]["executed"] is False
    assert attached["execution_boundary"]["may_publish_ros"] is False
    assert attached["execution_boundary"]["may_call_task_manager"] is False


def test_dialogue_turn_recovers_blocked_unknown_command_via_semantic_reparse(
    tmp_path: Path,
) -> None:
    client = build_test_client(tmp_path)
    client.app.state.perception_inventory_store.update(_localized_dialogue_inventory())

    response = client.post(
        "/api/dialogue-turn",
        json={
            "text": "ponte un poco mas cerca del recipiente verde para verlo mejor",
            "session_id": "semantic-dialogue-blocked-unknown-recovery",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["blocked"] is False
    assert payload["command"]["action"] == "find_visual_target"
    assert payload["object_id"] == "bottle_green_1"
    recovery = payload["semantic_interpreter"]["recovery"]
    assert recovery["applied"] is True
    assert recovery["canonical_text"] == "robot, acercate a la botella verde"
    assert recovery["candidate_source"] == "deterministic_rules"


def test_dialogue_turn_cloud_candidate_without_action_evidence_stays_unknown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = 0

    class _FakeResponse:
        def __enter__(self) -> "_FakeResponse":
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def read(self) -> bytes:
            candidate = {
                "intent": "take_snapshot",
                "requested_action": "take_snapshot",
                "object": {
                    "class": "ball",
                    "color": "orange",
                    "reference": "nearest",
                },
                "ambiguity": "none",
                "candidate_status": "proposed",
                "confidence": 0.82,
            }
            return json.dumps({"output_text": json.dumps(candidate)}).encode("utf-8")

    def _fake_urlopen(_request: object, timeout: float) -> _FakeResponse:
        nonlocal calls
        assert timeout == 2.0
        calls += 1
        return _FakeResponse()

    monkeypatch.setattr(
        "voice_gateway.semantic_interpreter.urllib.request.urlopen",
        _fake_urlopen,
    )
    settings = replace(
        get_settings(),
        transcriber_backend="mock",
        use_ros_orchestrator=False,
        command_log_path=tmp_path / "mock_hw" / "command_log.jsonl",
        activity_root=tmp_path / "voice_gateway_activity",
        diagnostics_root=tmp_path / "diagnostics",
        activity_recent_limit=5,
        semantic_interpreter_backend="cloud_gemini",
        semantic_interpreter_timeout_seconds=2.0,
        semantic_interpreter_gemini_api_key="test-key",
        semantic_interpreter_gemini_model="gemini-test",
        semantic_interpreter_gemini_endpoint=(
            "https://generativelanguage.googleapis.com/v1beta/interactions"
        ),
        semantic_interpreter_local_endpoint="",
        semantic_interpreter_local_first_before_cloud=False,
    )
    client = TestClient(create_app(settings))
    client.app.state.perception_inventory_store.update(_orange_ball_inventory())

    response = client.post(
        "/api/dialogue-turn",
        json={
            "text": "blorpea la naranja",
            "session_id": "semantic-dialogue-cloud-recovery",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    attached = payload["semantic_interpreter"]
    assert payload["command"] is None
    assert payload["semantic_frame"]["command_action"] is None
    assert payload["graph_node"] == "unknown_intent"
    assert attached["provider"]["active_backend"] == "rules_fallback"
    assert (
        "action_requires_deterministic_text_evidence"
        in attached["provider"]["fallback"]
    )
    assert attached["candidate"]["source"] == "deterministic_rules"
    recovery = attached["recovery"]
    assert recovery["applied"] is False
    assert calls == 1


def test_dialogue_turn_help_phrases_return_capabilities_without_command(
    tmp_path: Path,
) -> None:
    client = build_test_client(tmp_path)

    for phrase in (
        "ayuda",
        "no se que hacer",
        "que puedo decirte",
        "que puedo hacer ahora",
        "que opciones tengo",
    ):
        response = client.post(
            "/api/dialogue-turn",
            json={
                "text": phrase,
                "session_id": f"semantic-help-{phrase.replace(' ', '-')}",
            },
        )

        assert response.status_code == 200
        payload = response.json()
        attached = payload["semantic_interpreter"]
        candidate = attached["candidate"]
        assert payload["blocked"] is False
        assert payload["command"] is None
        assert payload["graph_node"] == "free_conversation"
        assert payload["formal_state"] == "asking_goal"
        assert "mira alrededor" in payload["suggested_replies"]
        assert "robot, explora el laboratorio" in payload["suggested_replies"]
        assert candidate["intent"] == "ask_capabilities"
        assert candidate["requested_action"] == "report"
        assert candidate["object"] is None
        assert candidate["constraints"]["read_only"] is True
        assert candidate["constraints"]["needs_motion"] is False
        assert candidate["safety"]["may_publish_ros"] is False
        assert candidate["safety"]["may_call_task_manager"] is False
        assert attached["execution_boundary"]["executed"] is False
        assert attached["recovery"] == {"applied": False}


def test_dialogue_turn_help_uses_validated_inventory_context(
    tmp_path: Path,
) -> None:
    client = build_test_client(tmp_path)
    client.app.state.perception_inventory_store.update(_localized_dialogue_inventory())

    response = client.post(
        "/api/dialogue-turn",
        json={
            "text": "que puedes hacer",
            "session_id": "semantic-help-inventory",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["blocked"] is False
    assert payload["command"] is None
    assert payload["graph_node"] == "free_conversation"
    assert "objetos" in payload["spoken_response"].lower()
    assert "pelota azul" in payload["spoken_response"].lower()
    assert "botella verde" in payload["spoken_response"].lower()
    assert "robot, busca la pelota azul" in payload["suggested_replies"]
    assert "robot, saca una foto de la pelota azul" in payload["suggested_replies"]
    assert len(payload["suggested_replies"]) == 3
    options = {item["id"]: item for item in payload["next_step_options"]}
    assert options["robot, busca la pelota azul"]["enabled"] is True
    assert options["robot, busca la pelota azul"]["command_text"] == (
        "robot, busca la pelota azul"
    )
    assert options["robot, saca una foto de la pelota azul"]["enabled"] is True
    attached = payload["semantic_interpreter"]
    assert attached["candidate"]["intent"] == "ask_capabilities"
    assert attached["candidate"]["constraints"]["read_only"] is True
    assert attached["execution_boundary"]["executed"] is False


def test_dialogue_turn_inventory_colloquial_semantic_attachment_is_read_only(
    tmp_path: Path,
) -> None:
    client = build_test_client(tmp_path)

    response = client.post(
        "/api/dialogue-turn",
        json={
            "text": "mira alrededor",
            "session_id": "semantic-dialogue-inventory",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    attached = payload["semantic_interpreter"]
    candidate = attached["candidate"]
    assert payload["blocked"] is False
    assert payload["command"] is None
    assert payload["candidate_action"] == "perception_inventory_report"
    assert payload["semantic_frame"]["intent_type"] == "vision_read_only"
    assert candidate["intent"] == "report_inventory"
    assert candidate["requested_action"] == "report"
    assert candidate["object"] is None
    assert candidate["constraints"]["read_only"] is True
    assert candidate["constraints"]["needs_motion"] is False
    assert candidate["reparse_hint"]["canonical_text"] == "dime el inventario"
    assert "alrededor" not in str(candidate["reparse_hint"]["canonical_text"])
    assert attached["execution_boundary"]["executed"] is False
    assert attached["execution_boundary"]["may_publish_ros"] is False


def test_dialogue_turn_mira_que_hay_returns_public_inventory_summary(
    tmp_path: Path,
) -> None:
    client = build_test_client(tmp_path)
    client.app.state.perception_inventory_store.update(_localized_dialogue_inventory())

    response = client.post(
        "/api/dialogue-turn",
        json={"text": "mira qué hay", "session_id": "public-inventory-request"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["blocked"] is False
    assert payload["command"] is None
    assert payload["candidate_action"] == "perception_inventory_report"
    assert payload["graph_node"] == "goal_selection"
    spoken = payload["spoken_response"].lower()
    assert "pelota azul" in spoken
    assert "botella verde" in spoken
    assert "object_not_found" not in spoken


def test_dialogue_turn_can_disable_semantic_interpreter_attachment(
    tmp_path: Path,
) -> None:
    settings = replace(
        get_settings(),
        transcriber_backend="mock",
        use_ros_orchestrator=False,
        command_log_path=tmp_path / "mock_hw" / "command_log.jsonl",
        activity_root=tmp_path / "voice_gateway_activity",
        diagnostics_root=tmp_path / "diagnostics",
        activity_recent_limit=5,
        semantic_interpreter_attach_dialogue=False,
    )
    client = TestClient(create_app(settings))

    response = client.post(
        "/api/dialogue-turn",
        json={
            "text": "robot, empuja la pelota naranja",
            "session_id": "semantic-dialogue-disabled",
        },
    )

    assert response.status_code == 200
    attached = response.json()["semantic_interpreter"]
    assert attached["enabled"] is False
    assert attached["provider"]["active_backend"] == "rules"
    assert "candidate" not in attached
    assert attached["execution_boundary"]["may_publish_ros"] is False


def test_semantic_interpret_endpoint_outputs_non_executing_candidate(
    tmp_path: Path,
) -> None:
    client = build_test_client(tmp_path)

    response = client.post(
        "/api/semantic-interpret",
        json={"text": "acercate a la pelota naranja"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["version"] == "2026.07.semantic-interpret-endpoint-v1"
    assert payload["schema_endpoint"] == "/api/semantic-interpreter-candidate-schema"
    assert payload["validation"]["schema_status"] == "ok"
    assert payload["execution"] == {
        "may_publish_ros": False,
        "may_call_task_manager": False,
        "executed": False,
    }
    candidate = payload["candidate"]
    assert candidate["router"] == "semantic_interpreter_candidate"
    assert candidate["source"] == "deterministic_rules"
    assert candidate["intent"] == "approach_object"
    assert candidate["requested_action"] == "approach"
    assert candidate["object"]["class"] == "ball"
    assert candidate["object"]["color"] == "orange"
    assert candidate["reparse_hint"]["mapping_reason"] == "object_action"
    assert (
        candidate["reparse_hint"]["canonical_text"]
        == "robot, acercate a la pelota naranja"
    )
    assert candidate["reparse_hint"]["parser_source"] == "rule_intent_parser"
    assert candidate["constraints"]["needs_motion"] is True
    assert candidate["safety"]["may_publish_ros"] is False


@pytest.mark.parametrize(
    (
        "phrase",
        "intent",
        "requested_action",
        "requires_confirmation",
        "risk_level",
        "canonical",
    ),
    (
        (
            "vuelve al origen",
            "return_home",
            "return_home",
            True,
            "low",
            "robot, vuelve al origen",
        ),
        (
            "ve a cargar",
            "go_to_charging_station",
            "go_to_charging_station",
            True,
            "low",
            "robot, ve a cargar",
        ),
        (
            "vuelve a la zona segura",
            "go_to_known_place",
            "go_to_pose",
            True,
            "low",
            None,
        ),
        (
            "parada segura",
            "emergency_abort_to_safe_zone",
            "emergency_abort_to_safe_zone",
            False,
            "high",
            "robot, parada segura",
        ),
    ),
)
def test_semantic_interpret_known_navigation_targets_are_non_executing_candidates(
    tmp_path: Path,
    phrase: str,
    intent: str,
    requested_action: str,
    requires_confirmation: bool,
    risk_level: str,
    canonical: str | None,
) -> None:
    client = build_test_client(tmp_path)

    response = client.post("/api/semantic-interpret", json={"text": phrase})

    assert response.status_code == 200
    payload = response.json()
    candidate = payload["candidate"]
    assert payload["validation"]["schema_status"] == "ok"
    assert payload["execution"] == {
        "may_publish_ros": False,
        "may_call_task_manager": False,
        "executed": False,
    }
    assert candidate["intent"] == intent
    assert candidate["requested_action"] == requested_action
    if phrase == "vuelve a la zona segura":
        assert candidate["object"]["class"] == "safe_zone"
    else:
        assert candidate["object"] is None
    assert candidate["constraints"]["needs_motion"] is True
    assert candidate["constraints"]["needs_perception"] is False
    assert candidate["requires_confirmation"] is requires_confirmation
    assert candidate["risk_level"] == risk_level
    assert candidate["reparse_hint"]["mapping_reason"] == "direct_action"
    assert candidate["reparse_hint"]["canonical_text"] == canonical
    assert candidate["reparse_hint"]["requires_reparse"] is (canonical is not None)
    assert candidate["safety"]["may_publish_ros"] is False
    assert candidate["safety"]["may_call_task_manager"] is False


@pytest.mark.parametrize(
    (
        "phrase",
        "intent",
        "requested_action",
        "object_class",
        "color",
        "reference",
        "distance_hint_m",
        "canonical",
    ),
    (
        (
            "muestrame la taza roja de la izquierda",
            "take_snapshot",
            "take_snapshot",
            "cup",
            "red",
            "left",
            None,
            "robot, saca una foto de la taza roja",
        ),
        (
            "ensename la mochila negra del fondo",
            "take_snapshot",
            "take_snapshot",
            "backpack",
            "black",
            "back",
            None,
            "robot, saca una foto de la mochila negra",
        ),
        (
            "acercate al cono amarillo mas cercano",
            "approach_object",
            "approach",
            "cone",
            "yellow",
            "nearest",
            None,
            "robot, acercate al cono amarillo",
        ),
        (
            "haz una foto de la caja azul a dos metros",
            "take_snapshot",
            "take_snapshot",
            "box",
            "blue",
            "unspecified",
            2.0,
            "robot, saca una foto de la caja azul",
        ),
        (
            "fotografia la taza roja de la izquierda",
            "take_snapshot",
            "take_snapshot",
            "cup",
            "red",
            "left",
            None,
            "robot, saca una foto de la taza roja",
        ),
        (
            "colocate al lado de la pelota azul",
            "approach_object",
            "approach",
            "ball",
            "blue",
            "unspecified",
            None,
            "robot, acercate a la pelota azul",
        ),
    ),
)
def test_semantic_interpret_normalizes_natural_lab_object_phrases(
    tmp_path: Path,
    phrase: str,
    intent: str,
    requested_action: str,
    object_class: str,
    color: str,
    reference: str,
    distance_hint_m: float | None,
    canonical: str,
) -> None:
    client = build_test_client(tmp_path)

    response = client.post("/api/semantic-interpret", json={"text": phrase})

    assert response.status_code == 200
    payload = response.json()
    candidate = payload["candidate"]
    assert payload["validation"]["schema_status"] == "ok"
    assert payload["execution"] == {
        "may_publish_ros": False,
        "may_call_task_manager": False,
        "executed": False,
    }
    assert candidate["intent"] == intent
    assert candidate["requested_action"] == requested_action
    assert candidate["candidate_status"] == "proposed"
    assert candidate["object"]["class"] == object_class
    assert candidate["object"]["color"] == color
    assert candidate["object"]["reference"] == reference
    assert candidate["object"]["relative_position"] == (
        None if reference == "unspecified" else reference
    )
    assert candidate["object"]["distance_hint_m"] == distance_hint_m
    assert candidate["reparse_hint"]["canonical_text"] == canonical
    assert " a el " not in candidate["reparse_hint"]["canonical_text"]
    assert candidate["safety"]["may_publish_ros"] is False
    assert candidate["safety"]["may_call_task_manager"] is False


def test_semantic_interpret_help_phrases_are_read_only_capability_requests(
    tmp_path: Path,
) -> None:
    client = build_test_client(tmp_path)

    for phrase in (
        "ayuda",
        "no se que hacer",
        "que puedo decirte",
        "como paro el robot",
    ):
        response = client.post("/api/semantic-interpret", json={"text": phrase})

        assert response.status_code == 200
        payload = response.json()
        candidate = payload["candidate"]
        assert payload["validation"]["schema_status"] == "ok"
        assert payload["execution"] == {
            "may_publish_ros": False,
            "may_call_task_manager": False,
            "executed": False,
        }
        assert candidate["intent"] == "ask_capabilities"
        assert candidate["requested_action"] == "report"
        assert candidate["object"] is None
        assert candidate["requires_confirmation"] is False
        assert candidate["constraints"]["read_only"] is True
        assert candidate["constraints"]["needs_motion"] is False
        assert candidate["constraints"]["needs_contact"] is False
        assert candidate["reparse_hint"]["canonical_text"] == "robot, estado"
        assert candidate["safety"]["may_publish_ros"] is False
        assert candidate["safety"]["may_call_task_manager"] is False


@pytest.mark.parametrize(
    ("phrase", "object_class", "color"),
    (
        ("que puedes hacer con la botella verde", "bottle", "green"),
        ("que puedo hacer con la pelota", "ball", None),
        ("opciones para la pelota azul", "ball", "blue"),
    ),
)
def test_semantic_interpret_object_capability_phrases_keep_object_context(
    tmp_path: Path, phrase: str, object_class: str, color: str
) -> None:
    client = build_test_client(tmp_path)

    response = client.post("/api/semantic-interpret", json={"text": phrase})

    assert response.status_code == 200
    payload = response.json()
    candidate = payload["candidate"]
    assert payload["validation"]["schema_status"] == "ok"
    assert payload["execution"] == {
        "may_publish_ros": False,
        "may_call_task_manager": False,
        "executed": False,
    }
    assert candidate["intent"] == "ask_capabilities"
    assert candidate["requested_action"] == "report"
    assert candidate["object"]["class"] == object_class
    assert candidate["object"]["color"] == color
    assert candidate["requires_confirmation"] is False
    assert candidate["constraints"]["read_only"] is True
    assert candidate["constraints"]["needs_motion"] is False
    assert candidate["constraints"]["needs_contact"] is False
    assert candidate["reparse_hint"]["canonical_text"] is None
    assert candidate["reparse_hint"]["requires_reparse"] is False
    assert candidate["safety"]["may_publish_ros"] is False
    assert candidate["safety"]["may_call_task_manager"] is False


def test_semantic_interpret_demo_start_phrases_are_read_only_guidance(
    tmp_path: Path,
) -> None:
    client = build_test_client(tmp_path)

    for phrase in (
        "quiero probar la demo",
        "guiame por la demo",
        "empezamos",
        "por donde empiezo la simulacion",
    ):
        response = client.post("/api/semantic-interpret", json={"text": phrase})

        assert response.status_code == 200
        payload = response.json()
        candidate = payload["candidate"]
        assert payload["validation"]["schema_status"] == "ok"
        assert payload["execution"]["executed"] is False
        assert candidate["intent"] == "ask_capabilities"
        assert candidate["requested_action"] == "report"
        assert candidate["object"] is None
        assert candidate["constraints"]["read_only"] is True
        assert candidate["constraints"]["needs_motion"] is False
        assert candidate["safety"]["may_publish_ros"] is False
        assert candidate["safety"]["may_call_task_manager"] is False


def test_semantic_interpret_understands_scan_and_contact_without_execution(
    tmp_path: Path,
) -> None:
    client = build_test_client(tmp_path)

    scan_candidates = [
        client.post(
            "/api/semantic-interpret",
            json={"text": phrase},
        ).json()["candidate"]
        for phrase in (
            "mira que hay ahi",
            "que tienes delante",
            "identifica que objetos tienes delante",
            "mira toda la sala",
            "mira toda la habitacion",
            "revisa que hay en la sala",
            "haz un escaneo",
            "inicia el escaneo",
            "escanea la habitacion",
        )
    ]
    push = client.post(
        "/api/semantic-interpret",
        json={"text": "empuja la botella verde"},
    ).json()["candidate"]

    for scan in scan_candidates:
        assert scan["intent"] == "scan_environment"
        assert scan["requested_action"] == "scan"
        assert scan["constraints"]["needs_motion"] is True
        assert scan["reparse_hint"]["canonical_text"] == "robot, explora el laboratorio"
    assert push["intent"] == "push_object"
    assert push["requested_action"] == "push"
    assert push["constraints"]["needs_contact"] is True
    assert push["requires_confirmation"] is True
    assert push["safety"]["may_call_task_manager"] is False


def test_semantic_interpret_inventory_questions_are_read_only_reports(
    tmp_path: Path,
) -> None:
    client = build_test_client(tmp_path)

    for text in (
        "que ves ahora mismo",
        "mira alrededor",
        "mira que hay",
        "dime que ves",
        "dime que objetos hay",
        "que objetos tienes localizados",
        "dime el inventario",
    ):
        response = client.post("/api/semantic-interpret", json={"text": text})

        assert response.status_code == 200
        payload = response.json()
        candidate = payload["candidate"]
        assert payload["validation"]["schema_status"] == "ok"
        assert candidate["intent"] == "report_inventory"
        assert candidate["requested_action"] == "report"
        assert candidate["candidate_status"] == "proposed"
        assert candidate["object"] is None
        assert candidate["requires_confirmation"] is False
        assert candidate["constraints"]["read_only"] is True
        assert candidate["constraints"]["needs_motion"] is False
        assert candidate["constraints"]["needs_contact"] is False
        assert candidate["reparse_hint"]["canonical_text"] == "dime el inventario"
        assert candidate["safety"]["may_publish_ros"] is False


def test_semantic_interpret_unknown_requires_clarification(
    tmp_path: Path,
) -> None:
    client = build_test_client(tmp_path)

    response = client.post(
        "/api/semantic-interpret",
        json={"text": "ponme un cafe"},
    )

    assert response.status_code == 200
    candidate = response.json()["candidate"]
    assert candidate["intent"] == "unknown"
    assert candidate["candidate_status"] == "needs_clarification"
    assert candidate["ambiguity"] == "insufficient_context"
    assert candidate["requested_action"] == "none"
    assert candidate["clarification_question"]
    assert candidate["reparse_hint"]["canonical_text"] is None
    assert candidate["reparse_hint"]["requires_reparse"] is False
    assert candidate["reparse_hint"]["mapping_reason"] == "needs_clarification"


def test_semantic_interpret_uses_speech_aid_execute_recovery(
    tmp_path: Path,
) -> None:
    client = build_test_client(tmp_path)

    response = client.post(
        "/api/semantic-interpret",
        json={"text": "ensenarme la botella verde"},
    )

    assert response.status_code == 200
    payload = response.json()
    candidate = payload["candidate"]
    assert payload["validation"]["schema_status"] == "ok"
    assert candidate["intent"] == "take_snapshot"
    assert candidate["requested_action"] == "take_snapshot"
    assert candidate["candidate_status"] == "proposed"
    assert candidate["object"]["class"] == "bottle"
    assert candidate["object"]["color"] == "green"
    assert candidate["reparse_hint"]["mapping_reason"] == "speech_aid_recovery"
    assert (
        candidate["reparse_hint"]["canonical_text"]
        == "robot, saca una foto de la botella verde"
    )
    assert candidate["reparse_hint"]["requires_reparse"] is True
    assert candidate["safety"]["may_publish_ros"] is False


def test_semantic_interpret_optional_model_backend_keeps_clear_rule_result(
    tmp_path: Path,
) -> None:
    settings = replace(
        get_settings(),
        transcriber_backend="mock",
        use_ros_orchestrator=False,
        command_log_path=tmp_path / "mock_hw" / "command_log.jsonl",
        activity_root=tmp_path / "voice_gateway_activity",
        diagnostics_root=tmp_path / "diagnostics",
        activity_recent_limit=5,
        semantic_interpreter_backend="local_model",
    )
    client = TestClient(create_app(settings))

    response = client.post(
        "/api/semantic-interpret",
        json={"text": "reduce la separacion respecto de la pelota naranja"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["provider"]["configured_backend"] == "local_model"
    assert payload["provider"]["active_backend"] == "rules"
    assert payload["provider"]["local_model"]["endpoint_configured"] is False
    assert payload["provider"]["local_model"]["attempted"] is False
    assert payload["provider"]["backend_contract"]["fallback_required"] is True
    assert payload["candidate"]["intent"] == "approach_object"
    assert payload["candidate"]["requested_action"] == "approach"
    assert payload["candidate"]["object"]["class"] == "ball"
    assert payload["candidate"]["object"]["color"] == "orange"
    assert payload["candidate"]["safety"]["may_publish_ros"] is False


def test_semantic_interpret_local_model_uses_loopback_preloaded_backend(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured: dict[str, object] = {}

    class _FakeResponse:
        def __enter__(self) -> "_FakeResponse":
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def read(self) -> bytes:
            candidate = {
                "intent": "take_snapshot",
                "requested_action": "take_snapshot",
                "object": {
                    "object_id": "invented_bottle_99",
                    "class": "bottle",
                    "color": "green",
                },
                "ambiguity": "none",
                "candidate_status": "proposed",
                "confidence": 0.83,
            }
            return json.dumps(
                {"choices": [{"message": {"content": json.dumps(candidate)}}]}
            ).encode("utf-8")

    def _fake_urlopen(request: object, timeout: float) -> _FakeResponse:
        captured["url"] = request.full_url
        captured["timeout"] = timeout
        captured["body"] = json.loads(request.data.decode("utf-8"))
        return _FakeResponse()

    monkeypatch.setattr(
        "voice_gateway.semantic_interpreter.urllib.request.urlopen",
        _fake_urlopen,
    )
    settings = replace(
        get_settings(),
        transcriber_backend="mock",
        use_ros_orchestrator=False,
        command_log_path=tmp_path / "mock_hw" / "command_log.jsonl",
        activity_root=tmp_path / "voice_gateway_activity",
        diagnostics_root=tmp_path / "diagnostics",
        activity_recent_limit=5,
        semantic_interpreter_backend="local_model",
        semantic_interpreter_timeout_seconds=1.5,
        semantic_interpreter_local_endpoint=(
            "http://127.0.0.1:8080/v1/chat/completions"
        ),
        semantic_interpreter_local_model="qwen3-1.7b-semantic",
        semantic_interpreter_local_format="openai_chat",
    )
    client = TestClient(create_app(settings))
    client.app.state.perception_inventory_store.update(_localized_dialogue_inventory())

    response = client.post(
        "/api/semantic-interpret",
        json={"text": "retrata el vial verde"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["provider"]["configured_backend"] == "local_model"
    assert payload["provider"]["active_backend"] == "local_model"
    assert payload["provider"]["local_model"]["attempted"] is True
    assert payload["provider"]["local_model"]["endpoint_is_loopback"] is True
    assert payload["provider"]["cloud"]["attempted"] is False
    assert payload["candidate"]["source"] == "local_model"
    assert payload["candidate"]["intent"] == "take_snapshot"
    assert payload["candidate"]["requested_action"] == "take_snapshot"
    assert payload["candidate"]["object"]["object_id"] == "bottle_green_1"
    assert payload["candidate"]["safety"]["may_publish_ros"] is False
    context = payload["semantic_context"]
    assert context["inventory"]["objects"] == [
        {
            "object_id": "ball_blue_1",
            "class": "ball",
            "label": "ball_blue_1",
            "aliases": [],
            "color": "blue",
            "affordances": ["approach", "inspect", "push", "take_snapshot"],
            "ambiguous": False,
            "motion_target_ready": True,
        },
        {
            "object_id": "bottle_green_1",
            "class": "bottle",
            "label": "bottle_green_1",
            "aliases": [],
            "color": "green",
            "affordances": ["approach", "grasp", "inspect", "take_snapshot"],
            "ambiguous": False,
            "motion_target_ready": True,
        },
    ]
    assert captured["url"] == "http://127.0.0.1:8080/v1/chat/completions"
    assert captured["timeout"] == 1.5
    assert captured["body"]["model"] == "qwen3-1.7b-semantic"
    assert captured["body"]["max_tokens"] == 512
    assert captured["body"]["response_format"]["type"] == "json_schema"
    assert captured["body"]["response_format"]["json_schema"]["name"] == (
        "semantic_interpreter_candidate"
    )
    assert captured["body"]["response_format"]["json_schema"]["strict"] is True
    assert captured["body"]["response_format"]["json_schema"]["schema"]
    prompt = captured["body"]["messages"][1]["content"]
    assert "bottle_green_1" in prompt
    assert "ball_blue_1" not in prompt
    assert "approach_goal" not in prompt
    assert "distance_m" not in prompt


def test_semantic_interpret_falls_through_local_failure_to_cloud_with_context(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[str, dict[str, object]]] = []

    class _FakeResponse:
        def __init__(self, payload: dict[str, object]) -> None:
            self.payload = payload

        def __enter__(self) -> "_FakeResponse":
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def read(self) -> bytes:
            return json.dumps(self.payload).encode("utf-8")

    def _candidate(action: str) -> dict[str, object]:
        return {
            "intent": (
                "take_snapshot" if action == "take_snapshot" else "inspect_object"
            ),
            "requested_action": action,
            "object": {"class": "bottle", "color": "green"},
            "ambiguity": "none",
            "candidate_status": "proposed",
            "confidence": 0.92,
        }

    def _fake_urlopen(request: object, timeout: float) -> _FakeResponse:
        url = request.full_url
        body = json.loads(request.data.decode("utf-8"))
        calls.append((url, body))
        assert timeout == 2.0
        if url.startswith("http://127.0.0.1"):
            raise OSError("local semantic service unavailable")
        return _FakeResponse({"output_text": json.dumps(_candidate("take_snapshot"))})

    monkeypatch.setattr(
        "voice_gateway.semantic_interpreter.urllib.request.urlopen",
        _fake_urlopen,
    )
    settings = replace(
        get_settings(),
        transcriber_backend="mock",
        use_ros_orchestrator=False,
        command_log_path=tmp_path / "mock_hw" / "command_log.jsonl",
        activity_root=tmp_path / "voice_gateway_activity",
        diagnostics_root=tmp_path / "diagnostics",
        activity_recent_limit=5,
        semantic_interpreter_backend="cloud_gemini",
        semantic_interpreter_timeout_seconds=2.0,
        semantic_interpreter_gemini_api_key="test-key",
        semantic_interpreter_gemini_model="gemini-test",
        semantic_interpreter_gemini_endpoint=(
            "https://generativelanguage.googleapis.com/v1beta/interactions"
        ),
        semantic_interpreter_local_endpoint=(
            "http://127.0.0.1:8080/v1/chat/completions"
        ),
        semantic_interpreter_local_model="semantic-local",
        semantic_interpreter_local_format="openai_chat",
        semantic_interpreter_local_first_before_cloud=True,
    )
    client = TestClient(create_app(settings))
    client.app.state.perception_inventory_store.update(_localized_dialogue_inventory())

    response = client.post(
        "/api/semantic-interpret",
        json={"text": "retrata el vial verde"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["provider"]["active_backend"] == "cloud_gemini"
    assert payload["provider"]["local_model"]["attempted"] is True
    assert payload["candidate"]["source"] == "api_model"
    assert payload["candidate"]["requested_action"] == "take_snapshot"
    assert payload["candidate"]["object"]["object_id"] == "bottle_green_1"
    assert len(calls) == 2
    for _url, body in calls:
        serialized = json.dumps(body, ensure_ascii=False)
        assert "bottle_green_1" in serialized
        assert "approach_goal" not in serialized
        assert "distance_m" not in serialized


def test_semantic_interpret_local_model_rejects_non_loopback_endpoint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = 0

    def _fake_urlopen(*_args: object, **_kwargs: object) -> object:
        nonlocal calls
        calls += 1
        raise AssertionError("external local model endpoint must not be called")

    monkeypatch.setattr(
        "voice_gateway.semantic_interpreter.urllib.request.urlopen",
        _fake_urlopen,
    )
    settings = replace(
        get_settings(),
        transcriber_backend="mock",
        use_ros_orchestrator=False,
        command_log_path=tmp_path / "mock_hw" / "command_log.jsonl",
        activity_root=tmp_path / "voice_gateway_activity",
        diagnostics_root=tmp_path / "diagnostics",
        activity_recent_limit=5,
        semantic_interpreter_backend="local_model",
        semantic_interpreter_local_endpoint="https://example.com/v1/chat/completions",
    )
    client = TestClient(create_app(settings))

    response = client.post(
        "/api/semantic-interpret",
        json={"text": "acorta el espacio hasta el esferoide naranja"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["provider"]["active_backend"] == "rules_fallback"
    assert payload["provider"]["local_model"]["endpoint_configured"] is True
    assert payload["provider"]["local_model"]["endpoint_is_loopback"] is False
    assert "loopback" in payload["provider"]["fallback"]
    assert payload["candidate"]["source"] == "deterministic_rules"
    assert calls == 0


def test_semantic_interpret_cloud_backend_prefers_local_model_before_gemini(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []

    class _FakeResponse:
        def __enter__(self) -> "_FakeResponse":
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def read(self) -> bytes:
            candidate = {
                "intent": "take_snapshot",
                "requested_action": "take_snapshot",
                "object": {
                    "class": "bottle",
                    "color": "green",
                    "reference": "nearest",
                },
                "ambiguity": "none",
                "candidate_status": "proposed",
                "confidence": 0.82,
            }
            return json.dumps({"message": {"content": json.dumps(candidate)}}).encode(
                "utf-8"
            )

    def _fake_urlopen(request: object, timeout: float) -> _FakeResponse:
        assert timeout > 0
        calls.append(request.full_url)
        assert request.full_url.startswith("http://localhost:8080/")
        return _FakeResponse()

    monkeypatch.setattr(
        "voice_gateway.semantic_interpreter.urllib.request.urlopen",
        _fake_urlopen,
    )
    settings = replace(
        get_settings(),
        transcriber_backend="mock",
        use_ros_orchestrator=False,
        command_log_path=tmp_path / "mock_hw" / "command_log.jsonl",
        activity_root=tmp_path / "voice_gateway_activity",
        diagnostics_root=tmp_path / "diagnostics",
        activity_recent_limit=5,
        semantic_interpreter_backend="cloud_gemini",
        semantic_interpreter_gemini_api_key="test-key",
        semantic_interpreter_local_endpoint=(
            "http://localhost:8080/v1/chat/completions"
        ),
        semantic_interpreter_local_model="semantic-local",
        semantic_interpreter_local_first_before_cloud=True,
    )
    client = TestClient(create_app(settings))

    response = client.post(
        "/api/semantic-interpret",
        json={"text": "retrata el vial verde"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["provider"]["configured_backend"] == "cloud_gemini"
    assert payload["provider"]["active_backend"] == "local_model"
    assert payload["provider"]["local_model"]["attempted"] is True
    assert payload["provider"]["local_model"]["first_before_cloud"] is True
    assert payload["provider"]["cloud"]["attempted"] is False
    assert payload["candidate"]["source"] == "local_model"
    assert payload["candidate"]["intent"] == "take_snapshot"
    assert payload["candidate"]["object"]["class"] == "bottle"
    assert calls == ["http://localhost:8080/v1/chat/completions"]


def test_semantic_interpret_cloud_backend_without_key_falls_back_to_rules(
    tmp_path: Path,
) -> None:
    settings = replace(
        get_settings(),
        transcriber_backend="mock",
        use_ros_orchestrator=False,
        command_log_path=tmp_path / "mock_hw" / "command_log.jsonl",
        activity_root=tmp_path / "voice_gateway_activity",
        diagnostics_root=tmp_path / "diagnostics",
        activity_recent_limit=5,
        semantic_interpreter_backend="cloud_gemini",
        semantic_interpreter_gemini_api_key="",
        semantic_interpreter_local_endpoint="",
        semantic_interpreter_local_first_before_cloud=False,
    )
    client = TestClient(create_app(settings))

    schema_response = client.get("/api/semantic-interpreter-candidate-schema")
    response = client.post(
        "/api/semantic-interpret",
        json={"text": "acorta el espacio hasta el esferoide naranja"},
    )

    assert schema_response.status_code == 200
    assert (
        schema_response.json()["runtime_status"]
        == "semantic_interpreter_rules_fallback"
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["provider"]["configured_backend"] == "cloud_gemini"
    assert payload["provider"]["active_backend"] == "rules_fallback"
    assert payload["provider"]["cloud"]["api_key_configured"] is False
    assert payload["candidate"]["source"] == "deterministic_rules"
    assert payload["candidate"]["intent"] == "unknown"
    assert payload["candidate"]["candidate_status"] == "needs_clarification"
    assert payload["candidate"]["safety"]["may_publish_ros"] is False


def test_semantic_schema_reports_loopback_local_model_before_cloud_without_key(
    tmp_path: Path,
) -> None:
    settings = replace(
        get_settings(),
        transcriber_backend="mock",
        use_ros_orchestrator=False,
        command_log_path=tmp_path / "mock_hw" / "command_log.jsonl",
        activity_root=tmp_path / "voice_gateway_activity",
        diagnostics_root=tmp_path / "diagnostics",
        activity_recent_limit=5,
        semantic_interpreter_backend="cloud_gemini",
        semantic_interpreter_gemini_api_key="",
        semantic_interpreter_local_endpoint="http://localhost:8080/v1/chat/completions",
        semantic_interpreter_local_model="semantic-local",
        semantic_interpreter_local_first_before_cloud=True,
    )
    client = TestClient(create_app(settings))

    response = client.get("/api/semantic-interpreter-candidate-schema")

    assert response.status_code == 200
    payload = response.json()
    provider = payload["provider"]
    assert payload["runtime_status"] == "semantic_interpreter_local_model"
    assert provider["configured_backend"] == "cloud_gemini"
    assert provider["active_backend"] == "local_model"
    assert provider["fallback"] is None
    assert provider["local_model"]["endpoint_is_loopback"] is True
    assert provider["local_model"]["attempted"] is False
    assert provider["cloud"]["api_key_configured"] is False
    assert provider["may_publish_ros"] is False


def test_semantic_interpret_cloud_skips_api_when_rules_are_clear(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = 0

    def _fake_urlopen(*_args: object, **_kwargs: object) -> object:
        nonlocal calls
        calls += 1
        raise AssertionError("Gemini must not be called for clear rules candidates")

    monkeypatch.setattr(
        "voice_gateway.semantic_interpreter.urllib.request.urlopen",
        _fake_urlopen,
    )
    settings = replace(
        get_settings(),
        transcriber_backend="mock",
        use_ros_orchestrator=False,
        command_log_path=tmp_path / "mock_hw" / "command_log.jsonl",
        activity_root=tmp_path / "voice_gateway_activity",
        diagnostics_root=tmp_path / "diagnostics",
        activity_recent_limit=5,
        semantic_interpreter_backend="cloud_gemini",
        semantic_interpreter_gemini_api_key="test-key",
        semantic_interpreter_local_endpoint="",
        semantic_interpreter_local_first_before_cloud=False,
    )
    client = TestClient(create_app(settings))

    response = client.post("/api/semantic-interpret", json={"text": "robot estado"})

    assert response.status_code == 200
    payload = response.json()
    assert payload["provider"]["configured_backend"] == "cloud_gemini"
    assert payload["provider"]["active_backend"] == "rules"
    assert payload["provider"]["cloud"]["attempted"] is False
    assert payload["candidate"]["source"] == "deterministic_rules"
    assert payload["candidate"]["intent"] == "report_status"
    assert calls == 0


def test_semantic_interpret_cloud_gemini_candidate_is_validated_non_actuating(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured: dict[str, object] = {}

    class _FakeResponse:
        def __enter__(self) -> "_FakeResponse":
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def read(self) -> bytes:
            candidate = {
                "intent": "approach_object",
                "requested_action": "approach",
                "object": {
                    "class": "ball",
                    "color": "orange",
                    "reference": "nearest",
                },
                "ambiguity": "none",
                "candidate_status": "proposed",
                "confidence": 0.84,
            }
            return json.dumps({"output_text": json.dumps(candidate)}).encode("utf-8")

    def _fake_urlopen(request: object, timeout: float) -> _FakeResponse:
        captured["timeout"] = timeout
        captured["body"] = json.loads(request.data.decode("utf-8"))
        captured["headers"] = dict(request.headers)
        return _FakeResponse()

    monkeypatch.setattr(
        "voice_gateway.semantic_interpreter.urllib.request.urlopen",
        _fake_urlopen,
    )
    settings = replace(
        get_settings(),
        transcriber_backend="mock",
        use_ros_orchestrator=False,
        command_log_path=tmp_path / "mock_hw" / "command_log.jsonl",
        activity_root=tmp_path / "voice_gateway_activity",
        diagnostics_root=tmp_path / "diagnostics",
        activity_recent_limit=5,
        semantic_interpreter_backend="cloud_gemini",
        semantic_interpreter_timeout_seconds=2.0,
        semantic_interpreter_gemini_api_key="test-key",
        semantic_interpreter_gemini_model="gemini-test",
        semantic_interpreter_gemini_endpoint=(
            "https://generativelanguage.googleapis.com/v1beta/interactions"
        ),
        semantic_interpreter_local_endpoint="",
        semantic_interpreter_local_first_before_cloud=False,
    )
    client = TestClient(create_app(settings))

    response = client.post(
        "/api/semantic-interpret",
        json={"text": "acorta el espacio hasta el esferoide naranja"},
    )

    assert response.status_code == 200
    payload = response.json()
    candidate = payload["candidate"]
    assert payload["provider"]["active_backend"] == "cloud_gemini"
    assert payload["provider"]["cloud"]["attempted"] is True
    assert payload["validation"]["schema_status"] == "ok"
    assert candidate["source"] == "api_model"
    assert candidate["intent"] == "approach_object"
    assert candidate["requested_action"] == "approach"
    assert candidate["object"]["class"] == "ball"
    assert candidate["object"]["color"] == "orange"
    assert candidate["safety"]["may_publish_ros"] is False
    assert candidate["safety"]["may_call_task_manager"] is False
    assert captured["timeout"] == 2.0
    request_body = captured["body"]
    assert request_body["model"] == "gemini-test"
    assert request_body["response_format"]["mime_type"] == "application/json"


def test_semantic_interpret_cloud_gemini_does_not_retry_endpoint_during_cooldown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[dict[str, object]] = []

    class _FakeResponse:
        def __enter__(self) -> "_FakeResponse":
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def read(self) -> bytes:
            candidate = {
                "intent": "approach_object",
                "requested_action": "approach",
                "object": {
                    "class": "ball",
                    "color": "orange",
                    "reference": "nearest",
                },
                "ambiguity": "none",
                "candidate_status": "proposed",
                "confidence": 0.82,
            }
            return json.dumps(
                {
                    "candidates": [
                        {
                            "content": {
                                "parts": [{"text": json.dumps(candidate)}],
                            }
                        }
                    ]
                }
            ).encode("utf-8")

    def _fake_urlopen(request: object, timeout: float) -> _FakeResponse:
        calls.append(
            {
                "url": request.full_url,
                "timeout": timeout,
                "body": json.loads(request.data.decode("utf-8")),
            }
        )
        if len(calls) == 1:
            raise urllib.error.URLError("timed out")
        return _FakeResponse()

    monkeypatch.setattr(
        "voice_gateway.semantic_interpreter.urllib.request.urlopen",
        _fake_urlopen,
    )
    settings = replace(
        get_settings(),
        transcriber_backend="mock",
        use_ros_orchestrator=False,
        command_log_path=tmp_path / "mock_hw" / "command_log.jsonl",
        activity_root=tmp_path / "voice_gateway_activity",
        diagnostics_root=tmp_path / "diagnostics",
        activity_recent_limit=5,
        semantic_interpreter_backend="cloud_gemini",
        semantic_interpreter_timeout_seconds=2.5,
        semantic_interpreter_gemini_api_key="test-key",
        semantic_interpreter_gemini_model="gemini-test",
        semantic_interpreter_gemini_endpoint=(
            "https://generativelanguage.googleapis.com/v1beta/interactions"
        ),
        semantic_interpreter_local_endpoint="",
        semantic_interpreter_local_first_before_cloud=False,
    )
    client = TestClient(create_app(settings))

    response = client.post(
        "/api/semantic-interpret",
        json={"text": "acorta el espacio hasta el esferoide naranja"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["provider"]["active_backend"] == "rules_fallback"
    assert payload["provider"]["cloud"]["attempted"] is True
    assert payload["validation"]["schema_status"] == "ok"
    assert payload["candidate"]["source"] == "deterministic_rules"
    assert payload["candidate"]["intent"] == "unknown"
    assert payload["candidate"]["safety"]["may_publish_ros"] is False
    assert len(calls) == 1
    assert calls[0]["timeout"] == 2.5
    assert "interactions" in calls[0]["url"]
    first_body = calls[0]["body"]
    assert first_body["response_format"]["mime_type"] == "application/json"
    assert "schema" in first_body["response_format"]


def test_semantic_interpret_cloud_accepts_structured_generate_content_payload() -> None:
    candidate = {
        "intent": "approach_object",
        "requested_action": "approach",
        "object": {"class": "ball", "color": "orange", "reference": "nearest"},
        "ambiguity": "none",
        "candidate_status": "proposed",
        "confidence": 0.82,
    }
    payload = {"candidates": [{"content": {"parts": [candidate]}}]}

    assert extract_gemini_candidate_payload(payload) == candidate


def test_semantic_interpret_cloud_rate_limit_enters_local_backoff(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = 0

    def _fake_urlopen(request: object, timeout: float) -> object:
        nonlocal calls
        calls += 1
        raise urllib.error.HTTPError(
            request.full_url,
            503,
            "Service Unavailable",
            {},
            io.BytesIO(
                b'{"error":{"code":503,"message":"high demand","status":"UNAVAILABLE"}}'
            ),
        )

    monkeypatch.setattr(
        "voice_gateway.semantic_interpreter.urllib.request.urlopen",
        _fake_urlopen,
    )
    settings = replace(
        get_settings(),
        transcriber_backend="mock",
        use_ros_orchestrator=False,
        command_log_path=tmp_path / "mock_hw" / "command_log.jsonl",
        activity_root=tmp_path / "voice_gateway_activity",
        diagnostics_root=tmp_path / "diagnostics",
        activity_recent_limit=5,
        semantic_interpreter_backend="cloud_gemini",
        semantic_interpreter_timeout_seconds=2.5,
        semantic_interpreter_gemini_api_key="test-key",
        semantic_interpreter_gemini_model="gemini-test",
        semantic_interpreter_gemini_models=("gemini-test",),
        semantic_interpreter_local_endpoint="",
        semantic_interpreter_local_first_before_cloud=False,
    )
    client = TestClient(create_app(settings))

    first = client.post(
        "/api/semantic-interpret", json={"text": "haz una comprobacion rara"}
    )
    second = client.post(
        "/api/semantic-interpret", json={"text": "haz una comprobacion rara"}
    )

    assert first.status_code == 200
    first_payload = first.json()
    assert first_payload["provider"]["active_backend"] == "rules_fallback"
    assert first_payload["provider"]["cloud"]["attempted"] is True
    assert "HTTP 503" in first_payload["provider"]["fallback"]
    assert second.status_code == 200
    second_payload = second.json()
    assert second_payload["provider"]["active_backend"] == "rules_fallback"
    assert second_payload["provider"]["cloud"]["attempted"] is False
    assert second_payload["provider"]["cloud"]["backoff_active"] is True
    assert second_payload["provider"]["cloud"]["backoff_reason"] == "unavailable"
    assert "Gemini temporarily unavailable" in second_payload["provider"]["fallback"]
    assert "reason=unavailable" in second_payload["provider"]["fallback"]
    assert calls == 1


def test_semantic_interpret_cloud_cooldown_protects_low_rpm_quota(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = 0

    class _FakeResponse:
        def __enter__(self) -> "_FakeResponse":
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def read(self) -> bytes:
            candidate = {
                "intent": "approach_object",
                "requested_action": "approach",
                "object": {
                    "class": "ball",
                    "color": "orange",
                    "reference": "nearest",
                },
                "ambiguity": "none",
                "candidate_status": "proposed",
                "confidence": 0.82,
            }
            return json.dumps({"output_text": json.dumps(candidate)}).encode("utf-8")

    def _fake_urlopen(_request: object, timeout: float) -> _FakeResponse:
        nonlocal calls
        assert timeout == 2.5
        calls += 1
        return _FakeResponse()

    monkeypatch.setattr(
        "voice_gateway.semantic_interpreter.urllib.request.urlopen",
        _fake_urlopen,
    )
    settings = replace(
        get_settings(),
        transcriber_backend="mock",
        use_ros_orchestrator=False,
        command_log_path=tmp_path / "mock_hw" / "command_log.jsonl",
        activity_root=tmp_path / "voice_gateway_activity",
        diagnostics_root=tmp_path / "diagnostics",
        activity_recent_limit=5,
        semantic_interpreter_backend="cloud_gemini",
        semantic_interpreter_timeout_seconds=2.5,
        semantic_interpreter_gemini_api_key="test-key",
        semantic_interpreter_gemini_model="gemini-test",
        semantic_interpreter_gemini_models=("gemini-test",),
        semantic_interpreter_cloud_min_interval_seconds=60.0,
        semantic_interpreter_local_endpoint="",
        semantic_interpreter_local_first_before_cloud=False,
    )
    client = TestClient(create_app(settings))

    first = client.post(
        "/api/semantic-interpret",
        json={"text": "acorta el espacio hasta el esferoide naranja"},
    )
    second = client.post(
        "/api/semantic-interpret",
        json={"text": "acorta el espacio hasta el esferoide naranja"},
    )

    assert first.status_code == 200
    first_payload = first.json()
    assert first_payload["provider"]["active_backend"] == "cloud_gemini"
    assert first_payload["provider"]["cloud"]["attempted"] is True
    assert first_payload["candidate"]["source"] == "api_model"
    assert second.status_code == 200
    second_payload = second.json()
    provider = second_payload["provider"]
    assert provider["active_backend"] == "rules_fallback"
    assert provider["cloud"]["attempted"] is False
    assert provider["cloud"]["cooldown_active"] is True
    assert provider["cloud"]["cooldown_models"]["gemini-test"]["reason"] == (
        "rate_limit_guard"
    )
    assert "Gemini recovery cooldown active" in provider["fallback"]
    assert "reason=rate_limit_guard" in provider["fallback"]
    assert second_payload["candidate"]["source"] == "deterministic_rules"
    assert calls == 1


def test_semantic_interpret_cloud_single_flight_avoids_concurrent_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _unexpected_urlopen(_request: object, timeout: float) -> object:
        raise AssertionError("Concurrent Gemini recovery must not consume a request")

    monkeypatch.setattr(
        "voice_gateway.semantic_interpreter.urllib.request.urlopen",
        _unexpected_urlopen,
    )
    interpreter = SemanticInterpreter(
        configured_backend="cloud_gemini",
        timeout_seconds=2.5,
        gemini_api_key="test-key",
        gemini_model="gemini-test",
        gemini_models=("gemini-test",),
        cloud_min_interval_seconds=60.0,
    )

    assert interpreter._cloud_request_lock.acquire(blocking=False)
    try:
        result = interpreter.interpret("haz una comprobacion rara")
        assert result.provider["active_backend"] == "rules_fallback"
        assert result.provider["cloud"]["attempted"] is False
        assert result.provider["cloud"]["request_in_flight"] is True
        assert "already in progress" in result.provider["fallback"]
        assert result.candidate["source"] == "deterministic_rules"
    finally:
        interpreter._cloud_request_lock.release()


def test_semantic_interpret_cloud_does_not_rotate_inside_global_cooldown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []

    class _FakeResponse:
        def __enter__(self) -> "_FakeResponse":
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def read(self) -> bytes:
            candidate = {
                "intent": "approach_object",
                "requested_action": "approach",
                "object": {
                    "class": "ball",
                    "color": "orange",
                    "reference": "nearest",
                },
                "ambiguity": "none",
                "candidate_status": "proposed",
                "confidence": 0.82,
            }
            return json.dumps(
                {
                    "candidates": [
                        {"content": {"parts": [{"text": json.dumps(candidate)}]}}
                    ]
                }
            ).encode("utf-8")

    def _fake_urlopen(request: object, timeout: float) -> object:
        calls.append(request.full_url)
        if "gemini-a" in request.full_url:
            raise urllib.error.HTTPError(
                request.full_url,
                503,
                "Service Unavailable",
                {},
                io.BytesIO(
                    b'{"error":{"code":503,"message":"high demand","status":"UNAVAILABLE"}}'
                ),
            )
        return _FakeResponse()

    monkeypatch.setattr(
        "voice_gateway.semantic_interpreter.urllib.request.urlopen",
        _fake_urlopen,
    )
    settings = replace(
        get_settings(),
        transcriber_backend="mock",
        use_ros_orchestrator=False,
        command_log_path=tmp_path / "mock_hw" / "command_log.jsonl",
        activity_root=tmp_path / "voice_gateway_activity",
        diagnostics_root=tmp_path / "diagnostics",
        activity_recent_limit=5,
        semantic_interpreter_backend="cloud_gemini",
        semantic_interpreter_timeout_seconds=2.5,
        semantic_interpreter_gemini_api_key="test-key",
        semantic_interpreter_gemini_model="gemini-a",
        semantic_interpreter_gemini_models=("gemini-a", "gemini-b"),
        semantic_interpreter_local_endpoint="",
        semantic_interpreter_local_first_before_cloud=False,
    )
    client = TestClient(create_app(settings))

    response = client.post(
        "/api/semantic-interpret",
        json={"text": "acorta el espacio hasta el esferoide naranja"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["provider"]["active_backend"] == "rules_fallback"
    assert payload["provider"]["cloud"]["models"] == ["gemini-a", "gemini-b"]
    assert payload["provider"]["cloud"]["backoff_models"]["gemini-a"]["reason"] == (
        "unavailable"
    )
    assert payload["candidate"]["source"] == "deterministic_rules"
    assert payload["candidate"]["intent"] == "unknown"
    assert len(calls) == 1
    assert "gemini-a" in calls[0]
    assert all("gemini-b" not in call for call in calls)


def test_semantic_interpret_cloud_cannot_turn_unknown_text_into_emergency(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class _FakeResponse:
        def __enter__(self) -> "_FakeResponse":
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def read(self) -> bytes:
            candidate = {
                "intent": "emergency_abort_to_safe_zone",
                "requested_action": "emergency_abort_to_safe_zone",
                "object": None,
                "ambiguity": "none",
                "candidate_status": "proposed",
                "confidence": 0.99,
            }
            return json.dumps({"output_text": json.dumps(candidate)}).encode("utf-8")

    monkeypatch.setattr(
        "voice_gateway.semantic_interpreter.urllib.request.urlopen",
        lambda *_args, **_kwargs: _FakeResponse(),
    )
    settings = replace(
        get_settings(),
        transcriber_backend="mock",
        use_ros_orchestrator=False,
        command_log_path=tmp_path / "mock_hw" / "command_log.jsonl",
        activity_root=tmp_path / "voice_gateway_activity",
        diagnostics_root=tmp_path / "diagnostics",
        activity_recent_limit=5,
        semantic_interpreter_backend="cloud_gemini",
        semantic_interpreter_gemini_api_key="test-key",
        semantic_interpreter_local_endpoint="",
        semantic_interpreter_local_first_before_cloud=False,
    )
    client = TestClient(create_app(settings))

    response = client.post("/api/semantic-interpret", json={"text": "ponme un cafe"})

    assert response.status_code == 200
    payload = response.json()
    assert payload["provider"]["active_backend"] == "rules_fallback"
    assert "critical_action_requires_local_evidence" in payload["provider"]["fallback"]
    assert payload["candidate"]["intent"] == "unknown"
    assert payload["candidate"]["requested_action"] == "none"
    assert payload["candidate"]["candidate_status"] == "needs_clarification"
    assert payload["candidate"]["safety"]["may_publish_ros"] is False


def test_runtime_contract_endpoint_documents_sim_to_real_boundary(
    tmp_path: Path,
) -> None:
    client = build_test_client(tmp_path)

    response = client.get("/api/runtime-contract")

    assert response.status_code == 200
    payload = response.json()
    assert payload["version"] == "2026.05.runtime-contract-v1"
    assert payload["target_mode"] == "SIMULATION"
    assert payload["deployment_profile"] == "SIMULATION"
    assert payload["safety_boundary"]["external_llm_may_publish_ros"] is False
    assert payload["safety_boundary"]["hardware_motion_default"] == "blocked"
    assert "TFG_GO2_ALLOW_SUPERVISED_PUBLISH=1" in (
        payload["safety_boundary"]["supervised_publish_gate"]
    )
    assert (
        payload["interfaces"]["hardware_safe_lab"]["runtime"]
        == "UnitreeRealRuntime gated read-only profile"
    )
    assert (
        "move_forward" in payload["interfaces"]["hardware_safe_lab"]["blocked_actions"]
    )
    assert (
        payload["interfaces"]["hardware_micro_lab"]["status"]
        == "available_when_TFG_GO2_REAL_MOTION_ENABLE_is_1"
    )
    assert (
        payload["interfaces"]["hardware_arm_lab"]["status"]
        == "simulation_only_not_connected"
    )
    assert payload["interfaces"]["hardware_arm_lab"]["enabled"] is False
    assert "D1 es exclusivamente de simulacion" in (
        payload["interfaces"]["hardware_arm_lab"]["message"]
    )
    assert payload["linked_endpoints"]["action_contract"] == "/api/action-contract"
    assert payload["linked_endpoints"]["dialogue_execute"] == "/api/dialogue-execute"
    assert (
        payload["linked_endpoints"]["semantic_frame_schema"]
        == "/api/semantic-frame-schema"
    )
    assert (
        payload["linked_endpoints"]["semantic_interpreter_candidate_schema"]
        == "/api/semantic-interpreter-candidate-schema"
    )
    assert (
        payload["linked_endpoints"]["semantic_interpret"] == "/api/semantic-interpret"
    )
    assert (
        payload["linked_endpoints"]["go2_real_adapter_contract"]
        == "/api/go2-real-adapter-contract"
    )


def test_runtime_contract_accepts_direct_hardware_profile_alias(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_FULL_LAB")
    client = build_test_client(tmp_path)

    response = client.get("/api/runtime-contract")

    assert response.status_code == 200
    payload = response.json()
    assert payload["target_mode"] == "HARDWARE"
    assert payload["deployment_profile"] == "HARDWARE_FULL_LAB"
    assert payload["runtime_strategy"] == "UnitreeRealRuntime"
    assert payload["selection"]["env"]["TFG_TARGET_MODE"] == "HARDWARE"
    assert payload["selection"]["env"]["TFG_GO2_REAL_FULL_ENABLE"] == "1"
    assert payload["interfaces"]["hardware_mapped_lab"]["status"] == "implemented_gated"
    assert (
        payload["interfaces"]["hardware_arm_lab"]["status"]
        == "simulation_only_not_connected"
    )
    assert payload["interfaces"]["hardware_arm_lab"]["enabled"] is False


def test_hardware_arm_is_explained_but_never_executed_when_not_installed(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_ARM_LAB")
    monkeypatch.setenv("TFG_GO2_COMMAND_TRANSPORT", "audit_log")
    monkeypatch.setenv("TFG_GO2_COMMAND_AUDIT_LOG", str(tmp_path / "go2_arm.jsonl"))
    client = build_test_client(tmp_path)

    single = client.post(
        "/api/text-command",
        json={
            "text": "robot, abre pinza",
            "auto_confirm": True,
            "source": "test",
        },
    )
    assert single.status_code == 200
    single_payload = single.json()
    assert single_payload["outcome"]["accepted"] is False
    assert single_payload["outcome"]["executed"] is False
    assert (
        "d1 es exclusivamente de simulacion"
        in single_payload["outcome"]["message"].lower()
    )

    double = client.post(
        "/api/text-command",
        json={
            "text": "robot, abre pinza",
            "confirmation_count": 2,
            "source": "test",
        },
    )
    assert double.status_code == 200
    double_payload = double.json()
    assert double_payload["outcome"]["accepted"] is False
    assert double_payload["outcome"]["executed"] is False


def test_go2_real_adapter_contract_endpoint_keeps_physical_control_disabled(
    tmp_path: Path,
) -> None:
    client = build_test_client(tmp_path)

    response = client.get("/api/go2-real-adapter-contract")

    assert response.status_code == 200
    payload = response.json()
    assert payload["version"] == "2026.07.go2-real-adapter-contract-v7"
    assert payload["status"] == "IMPLEMENTED_GATED_ADAPTER"
    assert payload["default_policy"]["publish_control"] is False
    assert payload["profiles"]["HARDWARE_SAFE_LAB"]["control_publish"] is False
    assert (
        payload["profiles"]["HARDWARE_MICRO_LAB"]["enabled_by"]
        == "TFG_GO2_REAL_MOTION_ENABLE=1"
    )
    assert (
        payload["command_transport"]["options"]["ros2_topic"]["required_env"][
            "TFG_GO2_ALLOW_SUPERVISED_PUBLISH"
        ]
        == "1"
    )
    assert not any(item["validated"] for item in payload["activation_gates"])


def test_hri_contract_audit_reports_complete_playbook_coverage(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    response = client.get("/api/hri-contract-audit")

    assert response.status_code == 200
    payload = response.json()
    coverage = payload["playbook_coverage"]
    assert payload["version"] == "2026.05.hri-contract-audit-v2"
    assert payload["ready"] is True
    assert payload["total_object_classes"] == 18
    assert coverage["scenario_count"] >= 29
    assert coverage["missing_object_classes"] == []
    assert coverage["missing_contingencies"] == []
    assert all(payload["readiness_checks"].values())


def test_dialogue_session_health_exposes_bounded_lifecycle_policy(
    tmp_path: Path,
) -> None:
    client = build_test_client(tmp_path)

    response = client.get("/api/dialogue-session-health")

    assert response.status_code == 200
    payload = response.json()
    assert payload["version"] == "2026.05.dialogue-session-lifecycle-v1"
    assert payload["active_sessions"] == 0
    assert payload["max_sessions"] == 64
    assert payload["idle_timeout_s"] == 900.0
    assert payload["policy"]["pending_candidates"] == "expire_with_idle_session"
    assert payload["policy"]["safety_locked_sessions"] == "never_expire_automatically"


def test_assistant_graph_endpoint_exposes_closed_world_dialogue(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    response = client.get("/api/assistant-graph")

    assert response.status_code == 200
    payload = response.json()
    assert payload["version"] == "2026.07.proactive-assistant-graph-v4"
    assert "idle" in payload["contexts"]
    assert "bottle" in payload["object_classes"]
    assert "push" in payload["object_classes"]["bottle"]["blocked_actions"]
    assert "safety" in payload["closed_action_groups"]
    assert payload["dialogue_policy"]["controller"] == "closed_graph_orchestrator"
    assert (
        payload["dialogue_policy"]["external_model_status"] == "disabled_current_phase"
    )


def test_assistant_graph_exposes_formal_hri_state_model(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    response = client.get("/api/assistant-graph")

    assert response.status_code == 200
    payload = response.json()
    contexts = payload["contexts"]
    model = payload["formal_state_model"]
    formal_states = [
        "asking_goal",
        "understanding_task",
        "clarifying_object",
        "confirming_action",
        "navigating",
        "observing",
        "object_reached",
        "suggesting_affordances",
        "manipulating_mock",
        "blocked_by_safety",
        "task_completed",
        "recovering",
        "emergency_stopped",
    ]
    assert model["version"] == "2026.07.formal-hri-state-model-v2"
    assert model["initial"] == "asking_goal"
    assert model["states"] == formal_states
    terminal_states = set(model["terminal_states"])
    assert terminal_states == {"emergency_stopped"}
    assert set(model["safety_states"]) == {
        "blocked_by_safety",
        "recovering",
        "emergency_stopped",
    }
    assert set(formal_states).issubset(contexts)
    assert payload["state_aliases"]["asking_goal"] == "idle"
    assert "navigation_confirm" in payload["state_aliases"]["confirming_action"]

    for state in formal_states:
        node = contexts[state]
        assert node["prompt"]
        assert node["suggestions"]
        if state in terminal_states:
            assert node["next"] == []
        else:
            assert node["next"]


def test_assistant_graph_transitions_and_aliases_resolve(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    response = client.get("/api/assistant-graph")

    assert response.status_code == 200
    payload = response.json()
    contexts = payload["contexts"]
    for context_id, node in contexts.items():
        for target in node.get("next", []):
            assert (
                target in contexts
            ), f"{context_id} points to missing context {target}"

    for state, aliases in payload["state_aliases"].items():
        assert state in contexts
        for alias in aliases.split("|"):
            assert alias in contexts, f"{state} aliases missing context {alias}"


def test_assistant_capabilities_endpoint_crosses_objects_actions_and_profiles(
    tmp_path: Path,
) -> None:
    client = build_test_client(tmp_path)

    response = client.get("/api/assistant-capabilities")

    assert response.status_code == 200
    payload = response.json()
    assert payload["version"] == "2026.05.lab-assistant-capabilities-v1"
    groups = {item["id"]: item for item in payload["groups"]}
    assert {"conversation", "safety", "vision", "navigation", "manipulation"}.issubset(
        groups
    )
    assert payload["operation_model"]["closed_world"] is True
    assert payload["operation_model"]["controller"] == "closed_graph_orchestrator"
    assert (
        payload["operation_model"]["external_model_status"] == "disabled_current_phase"
    )
    assert (
        payload["operation_model"]["ros_execution_gate"]
        == "SafetySupervisor + TaskManager"
    )
    assert "bottle" in payload["objects"]
    assert "push" in payload["objects"]["bottle"]["blocked_actions"]
    assert "zone_occupied" in payload["contingencies"]
    assert (
        "move_forward" in payload["contingencies"]["zone_occupied"]["blocked_actions"]
    )
    navigation_actions = {item["action"] for item in groups["navigation"]["actions"]}
    assert {"move_forward", "go_to_pose", "explore_environment"}.issubset(
        navigation_actions
    )
    stop_action = next(
        item for item in groups["safety"]["actions"] if item["action"] == "stop"
    )
    assert stop_action["profiles"]["lab_safe"].startswith("permitido")


def test_hri_contract_audit_exposes_profile_and_affordance_matrix(
    tmp_path: Path,
) -> None:
    client = build_test_client(tmp_path)

    response = client.get("/api/hri-contract-audit")

    assert response.status_code == 200
    payload = response.json()
    assert payload["closed_world"] is True
    assert payload["external_model"] == "disabled"
    assert payload["total_actions"] >= 20
    assert payload["profile_summary"]["simulation"]["available"] >= 15
    assert payload["profile_summary"]["lab_safe"]["blocked"] >= 10
    assert {
        "simulation",
        "lab_safe",
        "lab_micro",
        "lab_mapped",
        "lab_arm",
        "lab_full",
    } <= set(payload["profile_summary"])
    assert (
        payload["safety_coverage"]["actions_with_examples"] == payload["total_actions"]
    )
    assert (
        payload["safety_coverage"]["actions_with_profiles"] == payload["total_actions"]
    )
    assert payload["safety_coverage"]["action_groups_missing"] == []
    assert payload["safety_coverage"]["action_group_missing_references"] == []
    assert payload["safety_coverage"]["required_profiles"] == [
        "lab_arm",
        "lab_full",
        "lab_mapped",
        "lab_micro",
        "lab_safe",
        "simulation",
    ]
    groups = {item["group"]: item for item in payload["action_group_coverage"]}
    assert {
        "conversation",
        "read_only",
        "base_motion",
        "perception",
        "manipulation",
        "safety",
    } <= set(groups)
    assert "move_forward" in groups["base_motion"]["executable_actions"]
    assert "take_snapshot" in groups["read_only"]["executable_actions"]
    assert "ask_goal" in groups["conversation"]["dialogue_or_pseudo_actions"]
    assert all(item["covered"] for item in payload["action_group_coverage"])
    bottle = next(
        item
        for item in payload["object_affordance_matrix"]
        if item["object_class"] == "bottle"
    )
    assert "push" in bottle["blocked_actions"]
    assert "take_snapshot" in bottle["allowed_actions"]


def test_dialogue_playbooks_endpoint_exposes_executable_conversations(
    tmp_path: Path,
) -> None:
    client = build_test_client(tmp_path)

    response = client.get("/api/dialogue-playbooks")

    assert response.status_code == 200
    payload = response.json()
    assert payload["version"] == "2026.07.hri-dialogue-playbooks-v4"
    assert payload["current"]["deployment_profile"] == "SIMULATION"
    scenario_ids = {item["id"] for item in payload["scenarios"]}
    assert {
        "button_press_demo",
        "help_non_expert_entrypoints",
        "demo_start_entrypoints",
        "bottle_grasp_candidate",
        "guided_objects_route",
        "box_pick_is_blocked",
        "charging_station_requires_confirmation",
        "hardware_safe_lab_keeps_motion_blocked",
    } <= scenario_ids
    for scenario in payload["scenarios"]:
        assert scenario["turns"]
        for turn in scenario["turns"]:
            assert turn["text"]
            assert turn["expect"]


def test_assistant_suggestions_respect_object_affordances(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    response = client.post(
        "/api/assistant-suggestions",
        json={"context": "object_detected", "object_class": "bottle"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["context"] == "object_detected"
    assert payload["object_class"] == "bottle"
    assert "take_snapshot" in payload["object_allowed_actions"]
    assert "push" in payload["object_blocked_actions"]
    assert "botella" in payload["object_prompt"].lower()


def test_dialogue_turn_blocks_fragile_bottle_push(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    response = client.post(
        "/api/dialogue-turn",
        json={"text": "robot, empuja la botella verde", "session_id": "bottle-test"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["graph_node"] == "blocked_or_unknown"
    assert payload["blocked"] is True
    assert payload["candidate_action"] == "push"
    assert payload["object_class"] == "bottle"
    assert payload["object_descriptor"] == "botella verde"
    assert "push" in payload["object_blocked_actions"]
    assert "romperse" in payload["reason"]
    assert payload["command"] is None
    assert "foto" in payload["spoken_response"].lower()


def test_dialogue_turn_greeting_is_conversational_not_blocked(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    response = client.post(
        "/api/dialogue-turn",
        json={"text": "hola robot, quien eres", "session_id": "hello-test"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["graph_node"] == "free_conversation"
    assert payload["formal_state"] == "asking_goal"
    assert payload["blocked"] is False
    assert payload["command"] is None
    assert "asistente de laboratorio" in payload["spoken_response"].lower()
    assert "recomiendame una tarea" in payload["suggested_replies"]


def test_dialogue_turn_unknown_intent_asks_clarification_not_safety_block(
    tmp_path: Path,
) -> None:
    client = build_test_client(tmp_path)

    response = client.post(
        "/api/dialogue-turn",
        json={"text": "ponme un cafe", "session_id": "unknown-intent-test"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["graph_node"] == "unknown_intent"
    assert payload["formal_state"] == "recovering"
    assert payload["blocked"] is False
    assert payload["candidate_action"] is None
    assert payload["candidate_command_text"] is None
    assert payload["execution_ready"] is False
    assert payload["command"] is None
    assert payload["active_task"]["status"] == "unknown_intent"
    assert payload["semantic_frame"]["intent_type"] == "unknown_intent"
    assert payload["semantic_frame"]["execution_contract"] == "dialogue_only"
    assert "no he entendido" in payload["spoken_response"].lower()
    assert "report_status" in payload["suggested_replies"]


def test_dialogue_turn_explains_capabilities_without_blocking(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    response = client.post(
        "/api/dialogue-turn",
        json={"text": "explica tus capacidades", "session_id": "capabilities-test"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["graph_node"] == "free_conversation"
    assert payload["blocked"] is False
    assert payload["command"] is None
    spoken = payload["spoken_response"].lower()
    assert "empujar una pelota" in spoken
    assert "coger una botella" in spoken
    assert "pulsar un boton" in spoken
    assert "inicia la ruta guiada de objetos" in payload["suggested_replies"]


def test_assistant_graph_exposes_zone_affordances(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    response = client.get("/api/assistant-graph")

    assert response.status_code == 200
    objects = response.json()["object_classes"]
    assert "charging_station" in objects
    assert "safe_zone" in objects
    assert "inspection_zone" in objects
    assert "go_to_charging_station" in objects["charging_station"]["allowed_actions"]
    assert "emergency_abort_to_safe_zone" in objects["safe_zone"]["allowed_actions"]


def test_dialogue_turn_object_recommendation_uses_affordances(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    response = client.post(
        "/api/dialogue-turn",
        json={"text": "que hago con la botella verde", "session_id": "object-rec-test"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["graph_node"] == "object_affordance_menu"
    assert payload["formal_state"] == "suggesting_affordances"
    assert payload["blocked"] is False
    assert payload["command"] is None
    assert payload["object_class"] == "bottle"
    assert payload["object_descriptor"] == "botella verde"
    assert payload["candidate_action"] == "object_affordance_menu"
    assert "take_snapshot" in payload["object_allowed_actions"]
    assert "push" in payload["object_blocked_actions"]
    assert "robot, explora el laboratorio" not in payload["suggested_replies"]


def test_dialogue_turn_recommends_safe_starter_tasks(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    response = client.post(
        "/api/dialogue-turn",
        json={"text": "recomiendame una tarea", "session_id": "recommend-test"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["graph_node"] == "goal_selection"
    assert payload["blocked"] is False
    assert payload["command"] is None
    assert "sacar una foto" in payload["spoken_response"].lower()
    assert "robot, estado" in payload["suggested_replies"]
    assert "robot, busca el cubo blando" in payload["suggested_replies"]
    assert "inicia la ruta guiada de objetos" in payload["suggested_replies"]


def test_dialogue_turn_guides_demo_start_without_executing(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    for phrase in (
        "quiero probar la demo",
        "guiame por la demo",
        "empezamos",
        "por donde empiezo la simulacion",
    ):
        response = client.post(
            "/api/dialogue-turn",
            json={"text": phrase, "session_id": f"demo-start-{phrase}"},
        )

        assert response.status_code == 200
        payload = response.json()
        assert payload["graph_node"] == "goal_selection"
        assert payload["blocked"] is False
        assert payload["command"] is None
        assert "probar la demo" in payload["spoken_response"].lower()
        assert "robot, explora el laboratorio" in payload["suggested_replies"]
        assert "inicia la ruta guiada de objetos" in payload["suggested_replies"]


def test_dialogue_turn_recommends_hardware_safe_read_only_tasks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE")
    monkeypatch.setenv("TFG_GO2_REAL_MOTION_ENABLE", "0")
    client = build_test_client(tmp_path)

    response = client.post(
        "/api/dialogue-turn",
        json={"text": "recomiendame una tarea", "session_id": "hardware-recommend"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["graph_node"] == "goal_selection"
    assert payload["command"] is None
    assert "laboratorio real seguro" in payload["spoken_response"].lower()
    assert "robot, captura camara externa" in payload["suggested_replies"]
    assert "robot, inspecciona el cono naranja" in payload["suggested_replies"]
    assert "robot, ve a la zona de inspeccion" not in payload["suggested_replies"]


def test_dialogue_turn_allows_ball_push_as_bounded_candidate(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    response = client.post(
        "/api/dialogue-turn",
        json={"text": "robot, empuja la pelota naranja", "session_id": "ball-test"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["graph_node"] == "manipulation_confirm"
    assert payload["blocked"] is False
    assert payload["candidate_action"] == "push"
    assert payload["object_class"] == "ball"
    assert payload["object_descriptor"] == "pelota naranja"
    assert payload["candidate_command_text"] == "robot, empuja la pelota naranja"
    assert payload["command"]["action"] == "push_object"
    assert payload["command"]["parameters"]["distance_m"] == 0.18
    assert payload["safety"]["allowed"] is True
    assert payload["execution_ready"] is True


def test_dialogue_turn_auto_executes_safe_simulation_candidate(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "SIMULATION")
    client = build_test_client(
        tmp_path,
        simulation_auto_execute_dialogue=True,
    )

    response = client.post(
        "/api/dialogue-turn",
        json={
            "text": "robot, empuja la pelota naranja",
            "session_id": "ball-auto-test",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    automatic = payload["auto_execution"]
    assert automatic["enabled"] is True
    assert automatic["eligible"] is True
    assert automatic["dispatched"] is True
    assert automatic["hardware_confirmation_unchanged"] is True
    assert automatic["execution"]["execution"]["command"]["action"] == "push_object"
    assert automatic["execution"]["execution"]["outcome"]["executed"] is True
    assert automatic["completion_requires_action_state"] is True
    assert payload["candidate_command_text"] is None
    assert payload["execution_ready"] is False
    assert payload["requires_confirmation"] is False
    assert payload["manual_confirmation_required"] is False
    assert payload["formal_state"] == "navigating"
    assert payload["graph_node"] == "navigating"
    assert payload["active_task"]["status"] == "executing"
    assert payload["semantic_frame"]["formal_state"] == "navigating"
    assert "empuje" in payload["spoken_response"].lower()


def test_dialogue_turn_never_auto_executes_in_hardware_mode(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE")
    monkeypatch.setenv("TFG_GO2_REAL_MOTION_ENABLE", "0")
    client = build_test_client(
        tmp_path,
        simulation_auto_execute_dialogue=True,
    )

    response = client.post(
        "/api/dialogue-turn",
        json={"text": "robot, estado", "session_id": "hardware-no-auto"},
    )

    assert response.status_code == 200
    automatic = response.json()["auto_execution"]
    assert automatic["enabled"] is False
    assert automatic["eligible"] is False
    assert automatic["dispatched"] is False
    assert automatic["hardware_confirmation_unchanged"] is True


def test_dialogue_turn_zone_recommendation_uses_zone_affordances(
    tmp_path: Path,
) -> None:
    client = build_test_client(tmp_path)

    response = client.post(
        "/api/dialogue-turn",
        json={"text": "que hago en la zona de carga", "session_id": "zone-rec"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["graph_node"] == "object_affordance_menu"
    assert payload["formal_state"] == "suggesting_affordances"
    assert payload["object_class"] == "charging_station"
    assert payload["object_descriptor"] == "estacion de carga"
    assert "go_to_charging_station" in payload["object_allowed_actions"]
    assert "push" in payload["object_blocked_actions"]


def test_dialogue_turn_zone_navigation_creates_known_goal_candidate(
    tmp_path: Path,
) -> None:
    client = build_test_client(tmp_path)

    response = client.post(
        "/api/dialogue-turn",
        json={"text": "robot, ve a la zona segura", "session_id": "safe-zone-go"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["object_class"] == "safe_zone"
    assert payload["candidate_action"] == "go"
    assert payload["candidate_command_text"] == "robot, ve a la zona segura"
    assert payload["command"]["action"] == "go_to_pose"
    assert payload["command"]["parameters"]["location_name"] == "safe_zone"


def test_dialogue_turn_uses_previous_bottle_context_for_followup_push(
    tmp_path: Path,
) -> None:
    client = build_test_client(tmp_path)

    first = client.post(
        "/api/dialogue-turn",
        json={"text": "robot, busca la botella verde", "session_id": "context-bottle"},
    )
    assert first.status_code == 200

    followup = client.post(
        "/api/dialogue-turn",
        json={"text": "ahora empujala", "session_id": "context-bottle"},
    )

    assert followup.status_code == 200
    payload = followup.json()
    assert payload["graph_node"] == "blocked_or_unknown"
    assert payload["formal_state"] == "blocked_by_safety"
    assert payload["blocked"] is True
    assert payload["candidate_action"] == "push"
    assert payload["object_class"] == "bottle"
    assert payload["object_descriptor"] == "botella verde"
    assert "push" in payload["object_blocked_actions"]


def test_dialogue_turn_uses_previous_ball_context_for_followup_push(
    tmp_path: Path,
) -> None:
    client = build_test_client(tmp_path)

    first = client.post(
        "/api/dialogue-turn",
        json={"text": "robot, busca la pelota naranja", "session_id": "context-ball"},
    )
    assert first.status_code == 200

    followup = client.post(
        "/api/dialogue-turn",
        json={"text": "ahora empujala", "session_id": "context-ball"},
    )

    assert followup.status_code == 200
    payload = followup.json()
    assert payload["graph_node"] == "manipulation_confirm"
    assert payload["formal_state"] == "confirming_action"
    assert payload["blocked"] is False
    assert payload["candidate_action"] == "push"
    assert payload["object_class"] == "ball"
    assert payload["object_descriptor"] == "pelota naranja"
    assert payload["candidate_command_text"] == "robot, empuja la pelota naranja"


def test_dialogue_turn_confirms_previous_candidate_without_executing(
    tmp_path: Path,
) -> None:
    client = build_test_client(tmp_path)

    first = client.post(
        "/api/dialogue-turn",
        json={"text": "robot, empuja la pelota naranja", "session_id": "confirm-test"},
    )
    assert first.status_code == 200

    confirm = client.post(
        "/api/dialogue-turn",
        json={"text": "confirmo", "session_id": "confirm-test"},
    )

    assert confirm.status_code == 200
    payload = confirm.json()
    assert payload["candidate_action"] == "push"
    assert payload["candidate_command_text"] == "robot, empuja la pelota naranja"
    assert payload["command"]["action"] == "push_object"
    assert payload["execution_ready"] is True
    spoken = payload["spoken_response"].lower()
    assert "empuje suave" in spoken
    assert "decir 'para'" in spoken
    assert "boton de ejecucion" not in spoken


@pytest.mark.parametrize("reply", ["si", "vale", "dale", "ok", "de acuerdo"])
def test_dialogue_turn_confirms_candidate_with_natural_short_answers(
    tmp_path: Path, reply: str
) -> None:
    client = build_test_client(tmp_path)
    session_id = f"confirm-natural-{reply.replace(' ', '-')}"

    first = client.post(
        "/api/dialogue-turn",
        json={"text": "robot, empuja la pelota naranja", "session_id": session_id},
    )
    assert first.status_code == 200

    confirm = client.post(
        "/api/dialogue-turn",
        json={"text": reply, "session_id": session_id},
    )

    assert confirm.status_code == 200
    payload = confirm.json()
    assert payload["candidate_action"] == "push"
    assert payload["candidate_command_text"] == "robot, empuja la pelota naranja"
    assert payload["command"]["action"] == "push_object"
    assert payload["execution_ready"] is True
    spoken = payload["spoken_response"].lower()
    assert "empuje suave" in spoken
    assert "decir 'para'" in spoken
    assert "boton de ejecucion" not in spoken


@pytest.mark.parametrize("reply", ["repite", "otra vez", "ultima orden"])
def test_dialogue_turn_repeats_pending_candidate_without_executing(
    tmp_path: Path, reply: str
) -> None:
    client = build_test_client(tmp_path)
    session_id = f"repeat-pending-{reply.replace(' ', '-')}"

    first = client.post(
        "/api/dialogue-turn",
        json={"text": "robot, empuja la pelota naranja", "session_id": session_id},
    )
    assert first.status_code == 200

    repeat = client.post(
        "/api/dialogue-turn",
        json={"text": reply, "session_id": session_id},
    )

    assert repeat.status_code == 200
    payload = repeat.json()
    assert payload["candidate_action"] == "push"
    assert payload["candidate_command_text"] == "robot, empuja la pelota naranja"
    assert payload["command"]["action"] == "push_object"
    assert payload["execution_ready"] is True
    spoken = payload["spoken_response"].lower()
    assert "ultima orden" in spoken
    assert "pelota naranja" in spoken


def test_dialogue_turn_repeat_recovers_cancelled_candidate_without_executing(
    tmp_path: Path,
) -> None:
    client = build_test_client(tmp_path)
    session_id = "repeat-cancelled-candidate"
    command_text = "robot, empuja la pelota naranja"

    first = client.post(
        "/api/dialogue-turn",
        json={"text": command_text, "session_id": session_id},
    )
    assert first.status_code == 200
    cancel = client.post(
        "/api/dialogue-turn",
        json={"text": "no", "session_id": session_id},
    )
    assert cancel.status_code == 200
    assert cancel.json()["candidate_action"] is None

    repeat = client.post(
        "/api/dialogue-turn",
        json={"text": "repite", "session_id": session_id},
    )

    assert repeat.status_code == 200
    payload = repeat.json()
    assert payload["candidate_action"] == "push"
    assert payload["candidate_command_text"] == command_text
    assert payload["command"]["action"] == "push_object"
    assert payload["execution_ready"] is True
    state = client.get(f"/api/dialogue-state?session_id={session_id}").json()
    assert state["last_candidate_action"] == "push"
    assert state["last_candidate_command_text"] == command_text


def test_dialogue_turn_repeat_without_history_asks_for_task(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    repeat = client.post(
        "/api/dialogue-turn",
        json={"text": "repite", "session_id": "repeat-empty"},
    )

    assert repeat.status_code == 200
    payload = repeat.json()
    assert payload["graph_node"] == "goal_selection"
    assert payload["candidate_action"] is None
    assert payload["command"] is None
    assert "no tengo una orden anterior" in payload["spoken_response"].lower()


def test_dialogue_execute_consumes_confirmed_candidate_and_rejects_replay(
    tmp_path: Path,
) -> None:
    client = build_test_client(tmp_path)
    session_id = "dialogue-execute-test"
    expected = "robot, empuja la pelota naranja"

    first = client.post(
        "/api/dialogue-turn",
        json={"text": "robot, empuja la pelota naranja", "session_id": session_id},
    )
    assert first.status_code == 200
    assert first.json()["candidate_command_text"] == expected

    missing_confirmation = client.post(
        "/api/dialogue-execute",
        json={
            "session_id": session_id,
            "expected_command_text": expected,
            "explicit_confirm": False,
        },
    )
    assert missing_confirmation.status_code == 409

    execution = client.post(
        "/api/dialogue-execute",
        json={
            "session_id": session_id,
            "expected_command_text": expected,
            "explicit_confirm": True,
        },
    )
    assert execution.status_code == 200
    payload = execution.json()
    assert payload["dialogue_handoff"]["candidate_consumed"] is True
    assert payload["execution"]["command"]["action"] == "push_object"
    assert payload["execution"]["outcome"]["executed"] is True
    assert payload["runtime_feedback"]["long_running"] is True
    assert payload["runtime_feedback"]["completion_requires_action_state"] is True
    assert "empuje" in payload["runtime_feedback"]["initial_spoken_response"].lower()
    assert payload["dialogue_state"]["last_outcome"] == "executing"
    assert payload["dialogue_state"]["last_candidate_command_text"] is None

    replay = client.post(
        "/api/dialogue-execute",
        json={
            "session_id": session_id,
            "expected_command_text": expected,
            "explicit_confirm": True,
        },
    )
    assert replay.status_code == 409


def test_dialogue_execute_marks_long_running_runtime_feedback(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)
    session_id = "dialogue-long-running-test"
    expected = "robot, ve a la estacion de carga"

    first = client.post(
        "/api/dialogue-turn",
        json={"text": expected, "session_id": session_id},
    )
    assert first.status_code == 200
    assert first.json()["candidate_command_text"] == expected

    execution = client.post(
        "/api/dialogue-execute",
        json={
            "session_id": session_id,
            "expected_command_text": expected,
            "explicit_confirm": True,
        },
    )
    assert execution.status_code == 200
    feedback = execution.json()["runtime_feedback"]
    assert feedback["long_running"] is True
    assert (
        feedback["initial_spoken_response"]
        == "Voy hacia la estacion de carga y confirmare la llegada."
    )
    assert feedback["final_state_source"] == "/api/runtime/events"


def test_dialogue_emergency_abort_waits_for_action_state_completion(
    tmp_path: Path,
) -> None:
    client = build_test_client(tmp_path)
    session_id = "dialogue-emergency-abort"
    expected = "robot, aborta a zona segura"

    candidate = client.post(
        "/api/dialogue-turn",
        json={"text": expected, "session_id": session_id},
    )
    assert candidate.status_code == 200
    payload = candidate.json()
    automatic = payload["auto_execution"]
    assert payload["candidate_action"] == "emergency_abort_to_safe_zone"
    assert payload["candidate_command_text"] is None
    assert automatic["eligible"] is True
    assert automatic["dispatched"] is True
    assert automatic["execution"]["execution"]["command"]["action"] == (
        "emergency_abort_to_safe_zone"
    )
    feedback = automatic["execution"]["runtime_feedback"]
    assert feedback["long_running"] is True
    assert feedback["completion_requires_action_state"] is True
    dialogue_state = automatic["execution"]["dialogue_state"]
    assert dialogue_state["last_outcome"] == "executing"
    assert dialogue_state["active_task"]["status"] == "executing"


def test_dialogue_execute_rejects_hardware_safe_lab_motion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE")
    monkeypatch.setenv("TFG_GO2_REAL_MOTION_ENABLE", "0")
    client = build_test_client(tmp_path)
    session_id = "dialogue-hardware-block-test"
    expected = "robot, avanza 20 centimetros"

    preview = client.post(
        "/api/dialogue-turn",
        json={"text": expected, "session_id": session_id},
    )
    assert preview.status_code == 200
    assert preview.json()["blocked"] is True

    execution = client.post(
        "/api/dialogue-execute",
        json={
            "session_id": session_id,
            "expected_command_text": expected,
            "explicit_confirm": True,
        },
    )
    assert execution.status_code == 409
    detail = execution.json()["detail"]
    assert detail["code"] == "dialogue_candidate_blocked"


def test_dialogue_turn_cancel_clears_candidate_state(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    first = client.post(
        "/api/dialogue-turn",
        json={"text": "robot, empuja la pelota naranja", "session_id": "cancel-test"},
    )
    assert first.status_code == 200

    cancel = client.post(
        "/api/dialogue-turn",
        json={"text": "cancela", "session_id": "cancel-test"},
    )

    assert cancel.status_code == 200
    payload = cancel.json()
    assert payload["graph_node"] == "idle"
    assert payload["candidate_action"] is None
    state = client.get("/api/dialogue-state?session_id=cancel-test").json()
    assert state["last_candidate_action"] is None
    assert state["last_candidate_command_text"] is None
    assert state["active_task"] is None
    assert state["recent_tasks"][-1]["status"] == "cancelled"


def test_dialogue_cancel_dispatches_stop_for_active_runtime_and_waits_for_terminal(
    tmp_path: Path,
) -> None:
    client = build_test_client(tmp_path)
    session_id = "cancel-active-runtime"
    expected = "robot, ve a la estacion de carga"

    candidate = client.post(
        "/api/dialogue-turn",
        json={"text": expected, "session_id": session_id},
    )
    assert candidate.status_code == 200
    executed = client.post(
        "/api/dialogue-execute",
        json={
            "session_id": session_id,
            "expected_command_text": expected,
            "explicit_confirm": True,
        },
    )
    assert executed.status_code == 200

    store = client.app.state.runtime_action_store
    store.update(
        {
            "action_id": "runtime-active-1",
            "action": "go_to_charging_station",
            "phase": "navigating",
            "message": "Nav2 sigue navegando.",
        }
    )
    cancel = client.post(
        "/api/dialogue-turn",
        json={"text": "cancela", "session_id": session_id},
    )

    assert cancel.status_code == 200
    payload = cancel.json()
    assert payload["runtime_cancel_requested"] is True
    assert payload["command"]["action"] == "stop"
    assert payload["runtime_cancel"]["dispatch"]["command"]["action"] == "stop"
    assert payload["runtime_cancel"]["dispatched"] is True
    assert payload["runtime_cancel"]["completion_requires_action_state"] is True
    assert "He pedido detener" in payload["spoken_response"]
    state = client.get(f"/api/dialogue-state?session_id={session_id}").json()
    assert state["last_candidate_command_text"] is None
    assert state["last_outcome"] == "preempting"
    assert state["active_task"]["status"] == "preempting"

    store.update(
        {
            "action_id": "runtime-active-1",
            "action": "go_to_charging_station",
            "phase": "canceled",
            "message": "Nav2 cancelado y velocidad cero.",
        }
    )
    settled = client.get(f"/api/dialogue-state?session_id={session_id}").json()
    assert settled["active_task"] is None
    assert settled["last_outcome"] == "canceled"


def test_dialogue_cancel_dispatches_stop_while_guided_route_waits_for_choice(
    tmp_path: Path,
) -> None:
    client = build_test_client(tmp_path)
    session_id = "cancel-guided-route-waiting-choice"
    store = client.app.state.runtime_action_store
    store.update(
        {
            "action_id": "guided-runtime-1",
            "action": "guided_demo_route",
            "phase": "awaiting_choice",
            "message": "He llegado a la primera parada.",
            "extra": {
                "guided_route_active": True,
                "guided_route_id": "guided_objects",
                "guided_route_index": 0,
                "guided_route_total": 4,
            },
        }
    )

    cancel = client.post(
        "/api/dialogue-turn",
        json={"text": "cancela la demostracion", "session_id": session_id},
    )

    assert cancel.status_code == 200
    payload = cancel.json()
    assert payload["runtime_cancel_requested"] is True
    assert payload["runtime_cancel"]["dispatched"] is True
    assert payload["runtime_cancel"]["dispatch"]["command"]["action"] == "stop"
    assert "He pedido detener" in payload["spoken_response"]


@pytest.mark.parametrize(
    "reply", ["no", "mejor no", "no gracias", "cancelalo", "dejalo estar"]
)
def test_dialogue_turn_cancels_candidate_with_natural_no_answers(
    tmp_path: Path, reply: str
) -> None:
    client = build_test_client(tmp_path)
    session_id = f"cancel-natural-{reply.replace(' ', '-')}"

    first = client.post(
        "/api/dialogue-turn",
        json={"text": "robot, empuja la pelota naranja", "session_id": session_id},
    )
    assert first.status_code == 200

    cancel = client.post(
        "/api/dialogue-turn",
        json={"text": reply, "session_id": session_id},
    )

    assert cancel.status_code == 200
    payload = cancel.json()
    assert payload["graph_node"] == "idle"
    assert payload["candidate_action"] is None
    assert payload["command"] is None
    state = client.get(f"/api/dialogue-state?session_id={session_id}").json()
    assert state["last_candidate_action"] is None
    assert state["last_candidate_command_text"] is None
    assert state["active_task"] is None
    assert state["recent_tasks"][-1]["status"] == "cancelled"


@pytest.mark.parametrize(
    "reply", ["no para", "no te muevas", "no sigas", "interrumpe la orden"]
)
def test_dialogue_turn_stop_phrase_wins_over_natural_no_cancel(
    tmp_path: Path, reply: str
) -> None:
    client = build_test_client(tmp_path, simulation_auto_execute_dialogue=True)
    session_id = f"stop-priority-{reply.replace(' ', '-')}"

    first = client.post(
        "/api/dialogue-turn",
        json={"text": "robot, empuja la pelota naranja", "session_id": session_id},
    )
    assert first.status_code == 200
    assert first.json()["auto_execution"]["dispatched"] is True
    client.app.state.runtime_action_store.update(
        {
            "action_id": f"auto-{reply.replace(' ', '-')}",
            "action": "push_object",
            "phase": "navigating",
            "message": "Aproximacion al objeto en curso.",
        }
    )

    stop = client.post(
        "/api/dialogue-turn",
        json={"text": reply, "session_id": session_id},
    )

    assert stop.status_code == 200
    payload = stop.json()
    assert payload["graph_node"] == "task_complete"
    assert payload["formal_state"] == "task_completed"
    assert payload["command"]["action"] == "stop"
    assert payload["candidate_command_text"] is None
    assert payload["runtime_cancel_requested"] is True
    assert payload["runtime_cancel"]["dispatched"] is True
    assert payload["runtime_cancel"]["completion_requires_action_state"] is True
    state = client.get(f"/api/dialogue-state?session_id={session_id}").json()
    assert state["last_candidate_action"] is None
    assert state["last_outcome"] == "preempting"
    assert state["graph_node"] == "task_complete"
    assert state["active_task"]["status"] == "preempting"
    runtime_state = client.get("/api/runtime/action-state").json()["state"]
    assert runtime_state["phase"] == "navigating"


def test_dialogue_turn_blocks_marker_touch_and_offers_safe_options(
    tmp_path: Path,
) -> None:
    client = build_test_client(tmp_path)

    response = client.post(
        "/api/dialogue-turn",
        json={"text": "robot, toca la etiqueta 32", "session_id": "marker-test"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["blocked"] is True
    assert payload["object_class"] == "marker"
    assert payload["candidate_action"] == "press"
    assert "touch_marker_until_d1_validated" in payload["object_blocked_actions"]
    assert {"take_snapshot", "inspect_marker", "approach_marker"}.issubset(
        set(payload["object_allowed_actions"])
    )
    assert (
        "contacto" in payload["spoken_response"].lower()
        or "foto" in payload["spoken_response"].lower()
    )


def test_dialogue_turn_does_not_treat_prepara_brazo_as_stop(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    response = client.post(
        "/api/dialogue-turn",
        json={"text": "robot, prepara brazo", "session_id": "arm-test"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["candidate_action"] == "arm_ready"
    assert payload["command"]["target"] == "arm"
    assert payload["graph_node"] == "manipulation_confirm"
    assert payload["requires_confirmation"] is True
    assert "stop" not in payload["candidate_action"]


def test_dialogue_turn_blocks_box_carry_until_d1_validated(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    response = client.post(
        "/api/dialogue-turn",
        json={"text": "robot, recoge la caja azul", "session_id": "box-test"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["blocked"] is True
    assert payload["candidate_action"] == "hold"
    assert payload["object_class"] == "box"
    assert "grasp_unless_tool_validated" in payload["object_blocked_actions"]
    assert payload["object_descriptor"] == "caja azul"


def test_dialogue_turn_blocks_person_photo_without_permission(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    response = client.post(
        "/api/dialogue-turn",
        json={"text": "robot, saca foto a la persona", "session_id": "person-test"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["blocked"] is True
    assert payload["candidate_action"] == "photo"
    assert payload["object_class"] == "person"
    assert "consentimiento" in payload["reason"].lower()


def test_dialogue_turn_obstacle_inspection_uses_read_only_candidate(
    tmp_path: Path,
) -> None:
    client = build_test_client(tmp_path)

    response = client.post(
        "/api/dialogue-turn",
        json={"text": "robot, inspecciona el obstaculo", "session_id": "obstacle-test"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["blocked"] is False
    assert payload["candidate_action"] == "inspect"
    assert payload["object_class"] == "obstacle"
    assert payload["candidate_command_text"] == "robot, inspecciona el obstaculo"
    assert payload["command"]["action"] == "inspect"
    assert "observare de frente" in payload["spoken_response"].lower()
    assert "foto" not in payload["spoken_response"].lower()


def test_dialogue_state_and_reset_are_session_scoped(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    response = client.post(
        "/api/dialogue-turn",
        json={"text": "robot, busca la botella verde", "session_id": "session-a"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["semantic_frame"]["intent_type"] == "object_interaction"
    assert payload["semantic_frame"]["object_class"] == "bottle"
    assert payload["semantic_frame"]["object_color"] == "verde"
    assert payload["semantic_frame"]["profile"] == "SIMULATION"

    state = client.get("/api/dialogue-state?session_id=session-a")
    assert state.status_code == 200
    state_payload = state.json()
    assert state_payload["formal_state"] == "object_reached"
    assert state_payload["target_object"] == "bottle"
    assert state_payload["target_descriptor"] == "botella verde"
    assert state_payload["safety_lock"] is None
    assert state_payload["active_task"]["object_class"] == "bottle"
    assert state_payload["recent_tasks"]
    assert isinstance(state_payload["next_step_options"], list)
    assert state_payload["turns"] == 1

    reset = client.post("/api/dialogue-reset?session_id=session-a")
    assert reset.status_code == 200
    reset_payload = reset.json()
    assert reset_payload["graph_node"] == "idle"
    assert reset_payload["formal_state"] == "asking_goal"
    assert reset_payload["target_object"] is None
    assert reset_payload["target_descriptor"] is None
    assert reset_payload["safety_lock"] is None
    assert reset_payload["active_task"] is None
    assert reset_payload["recent_tasks"] == []
    assert {item["id"] for item in reset_payload["next_step_options"]} >= {
        "report_status",
        "take_snapshot",
    }


def test_dialogue_emergency_lock_is_visible_and_blocks_physical_followups(
    tmp_path: Path,
) -> None:
    client = build_test_client(tmp_path)

    emergency = client.post(
        "/api/dialogue-turn",
        json={"text": "para por seguridad", "session_id": "lock-test"},
    )
    assert emergency.status_code == 200
    emergency_payload = emergency.json()
    assert emergency_payload["formal_state"] == "emergency_stopped"
    assert emergency_payload["safety_lock"] == "emergency_or_user_discomfort"
    assert emergency_payload["command"] is None
    assert emergency_payload["active_task"]["status"] == "emergency_locked"
    assert emergency_payload["semantic_frame"]["intent_type"] == "contingency"
    assert (
        emergency_payload["semantic_frame"]["execution_contract"]
        == "blocked_by_session_safety_lock"
    )
    assert {item["id"] for item in emergency_payload["next_step_options"]} == {
        "report_status",
        "stop",
        "dialogue_reset",
        "cancel",
    }

    blocked = client.post(
        "/api/dialogue-turn",
        json={"text": "robot, avanza 20 centimetros", "session_id": "lock-test"},
    )
    assert blocked.status_code == 200
    blocked_payload = blocked.json()
    assert blocked_payload["formal_state"] == "emergency_stopped"
    assert blocked_payload["blocked"] is True
    assert blocked_payload["command"] is None
    assert blocked_payload["safety_lock"] == "emergency_or_user_discomfort"
    assert {item["id"] for item in blocked_payload["next_step_options"]} == {
        "report_status",
        "stop",
        "dialogue_reset",
        "cancel",
    }

    state = client.get("/api/dialogue-state?session_id=lock-test")
    assert state.status_code == 200
    assert state.json()["safety_lock"] == "emergency_or_user_discomfort"
    assert state.json()["active_task"]["status"] == "emergency_locked"
    assert {item["id"] for item in state.json()["next_step_options"]} == {
        "report_status",
        "stop",
        "dialogue_reset",
        "cancel",
    }

    reset = client.post("/api/dialogue-reset?session_id=lock-test")
    assert reset.status_code == 200
    assert reset.json()["safety_lock"] is None


def test_lab_plan_endpoint_separates_safe_and_micro_lab_phases(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    response = client.get("/api/lab-plan")

    assert response.status_code == 200
    payload = response.json()
    phases = {item["id"]: item for item in payload["phases"]}
    assert "lab_readonly" in phases
    assert "lab_micro_motion" in phases
    assert phases["lab_readonly"]["enabled_by_default"] is True
    assert phases["lab_micro_motion"]["enabled_by_default"] is False
    assert payload["physical_area"]["size_m"] == {"x": 3.0, "y": 3.0}
    assert payload["physical_area"]["initial_active_subzone_m"] == {
        "x": 1.2,
        "y": 1.2,
    }
    assert {item["id"] for item in payload["markers"]} >= {23, 32, 40}
    assert {item["id"] for item in payload["interaction_kit"]} >= {
        "soft_object",
        "ball",
        "cone",
        "marker",
    }
    assert (
        "robot, avanza 20 centimetros"
        in payload["voice_examples"]["recognized_but_blocked"]
    )


def test_lab_interaction_kit_endpoint_exposes_portable_objects(
    tmp_path: Path,
) -> None:
    client = build_test_client(tmp_path)

    response = client.get("/api/lab-interaction-kit")

    assert response.status_code == 200
    payload = response.json()
    assert payload["version"] == "2026.05.lab-interaction-kit-v1"
    items = {item["id"]: item for item in payload["items"]}
    assert {"soft_object", "ball", "cone", "bottle", "cup", "box", "marker"} <= set(
        items
    )
    assert items["soft_object"]["recommended_phase"] == "lab_micro_motion"
    assert "push_object" in items["soft_object"]["future_allowed_after_validation"]
    assert items["cone"]["recommended_phase"] == "lab_readonly"
    assert "push" in items["cone"]["blocked"]
    assert "soft_object" in payload["graph_affordances"]
    assert (
        "push_object" in payload["graph_affordances"]["soft_object"]["allowed_actions"]
    )
    assert "robot, estado" in payload["recommended_first_real_sequence"]
    assert "objetos de cristal" in payload["do_not_start_with"]


def test_lab_session_checklist_endpoint_guides_real_go2_session(
    tmp_path: Path,
) -> None:
    client = build_test_client(tmp_path)

    response = client.get("/api/lab-session-checklist")

    assert response.status_code == 200
    payload = response.json()
    assert payload["version"] == "2026.06.go2-lab-session-checklist-v2"
    assert payload["required_profile"] == "HARDWARE_SAFE_LAB"
    stage_ids = {item["id"] for item in payload["stages"]}
    assert {
        "network_and_dds",
        "safe_voice_panel",
        "read_only_observability",
        "portable_object_dialogue",
        "micro_motion_gated",
    } <= stage_ids
    observability_stage = next(
        item for item in payload["stages"] if item["id"] == "read_only_observability"
    )
    assert "robot para" in observability_stage["voice"]
    assert payload["linked_endpoints"]["interaction_kit"] == "/api/lab-interaction-kit"
    assert "rosbag de observabilidad" in payload["evidence"]


def test_lab_day_brief_endpoint_exposes_presentation_flow(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    response = client.get("/api/lab-day-brief")

    assert response.status_code == 200
    payload = response.json()
    assert payload["version"] == "2026.05.go2-lab-day-brief-v1"
    assert (
        payload["launch_commands"]["before_robot"] == "./scripts/go2_lab_day.sh prepare"
    )
    assert payload["launch_commands"]["stop"] == "./scripts/go2_lab_day.sh stop"
    assert payload["current"]["deployment_profile"] == "SIMULATION"
    assert "no Nav2 real sin mapa y geofence medidos" in payload["hard_limits"]
    assert "robot para" in payload["first_voice_script"]
    flow_ids = {item["id"] for item in payload["presentation_flow"]}
    assert {"framing", "safe_real_profile", "portable_objects", "evidence"} <= flow_ids
    assert payload["linked_endpoints"]["checklist"] == "/api/lab-session-checklist"


def test_lab_voice_cheatsheet_separates_profiles(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    response = client.get("/api/lab-voice-cheatsheet")

    assert response.status_code == 200
    payload = response.json()
    assert payload["version"] == "2026.05.lab-voice-cheatsheet-v1"
    safe_phrases = {item["phrase"] for item in payload["hardware_safe_now"]}
    blocked_phrases = {
        item["phrase"] for item in payload["hardware_recognized_but_blocked"]
    }
    sim_phrases = {item["phrase"] for item in payload["simulation_only"]}
    assert "robot, estado" in safe_phrases
    assert "robot para" in safe_phrases
    assert "robot, avanza 20 centimetros" in blocked_phrases
    assert "robot, explora el laboratorio" in sim_phrases
    assert payload["linked_endpoints"]["lab_day_brief"] == "/api/lab-day-brief"


def test_project_framing_endpoint_exposes_reframed_hri_focus(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    response = client.get("/api/project-framing")

    assert response.status_code == 200
    payload = response.json()
    assert payload["version"] == "2026.05.project-framing-hri-v1"
    assert payload["title"] == "Asistente HRI general de laboratorio"
    assert "persona no experta" in payload["current_focus"]
    assert "ningun LLM controla ROS" in payload["technical_thesis"]
    assert "DialogueManager" in payload["architecture"]
    runtime = next(
        item for item in payload["control_boundary"] if item["layer"] == "Runtime"
    )
    assert runtime["can_move_robot"] is True
    dialogue = next(
        item
        for item in payload["control_boundary"]
        if item["layer"] == "DialogueManager"
    )
    assert dialogue["can_move_robot"] is False
    assert payload["linked_endpoints"]["assistant_graph"] == "/api/assistant-graph"


def test_tts_status_defaults_to_piper_without_browser_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("VOICE_GATEWAY_TTS_BACKEND", raising=False)
    monkeypatch.setenv("VOICE_GATEWAY_PIPER_COMMAND", str(tmp_path / "missing-piper"))
    monkeypatch.setenv("VOICE_GATEWAY_PIPER_MODEL", str(tmp_path / "missing.onnx"))
    client = build_test_client(tmp_path)

    response = client.get("/api/tts/status")

    assert response.status_code == 200
    payload = response.json()
    assert payload["backend"] == "piper"
    assert payload["available"] is False
    assert payload["provider"] == "piper_local"


def test_tts_speak_piper_unavailable_returns_text_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("VOICE_GATEWAY_TTS_BACKEND", raising=False)
    monkeypatch.setenv("VOICE_GATEWAY_PIPER_COMMAND", str(tmp_path / "missing-piper"))
    monkeypatch.setenv("VOICE_GATEWAY_PIPER_MODEL", str(tmp_path / "missing.onnx"))
    client = build_test_client(tmp_path)

    response = client.post("/api/tts/speak", json={"text": "Hola laboratorio"})

    assert response.status_code == 200
    payload = response.json()
    assert payload["backend"] == "piper"
    assert payload["spoken"] is False
    assert payload["audio_url"] is None
    assert "piper" in payload["reason"].lower()


def test_tts_browser_backend_is_legacy_explicit_mode(tmp_path: Path) -> None:
    settings = replace(
        get_settings(),
        transcriber_backend="mock",
        use_ros_orchestrator=False,
        command_log_path=tmp_path / "mock_hw" / "command_log.jsonl",
        activity_root=tmp_path / "voice_gateway_activity",
        diagnostics_root=tmp_path / "diagnostics",
        tts_backend="browser",
    )
    client = TestClient(create_app(settings))

    response = client.post("/api/tts/speak", json={"text": "Hola laboratorio"})

    assert response.status_code == 200
    payload = response.json()
    assert payload["backend"] == "browser"
    assert payload["spoken"] is False
    assert payload["audio_url"] is None
    assert payload["reason"] == "client_browser_fallback"


def test_demo_ui_does_not_auto_fallback_to_browser_tts() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    demo_js = (
        repo_root / "ros2_ws/src/apps/voice_gateway/voice_gateway/static/demo.js"
    ).read_text(encoding="utf-8")
    update_dialogue_body = demo_js.split("function updateDialogue(payload) {", 1)[
        1
    ].split("async function previewDialogue", 1)[0]

    assert "Fallo reproduciendo Piper; usando navegador" not in demo_js
    assert (
        "Piper local no disponible. No se usa voz del navegador automaticamente."
        in demo_js
    )
    assert "speakAssistantResponse" not in update_dialogue_body


def test_demo_ui_uses_soft_runtime_guard_for_long_actions() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    demo_js = (
        repo_root / "ros2_ws/src/apps/voice_gateway/voice_gateway/static/demo.js"
    ).read_text(encoding="utf-8")

    assert (
        "recordButton.disabled = nextBusy || !microphoneTranscriptionEnabled;"
        in demo_js
    )
    assert "function runtimeGuardMs(action)" in demo_js
    assert "function expireRuntimeActionIfNeeded()" in demo_js
    assert '"interrumpe"' in demo_js
    assert 'blockIfRuntimeActionInProgress(transcript, "orden de voz")' in demo_js
    assert (
        'blockIfRuntimeActionInProgress("orden por microfono", "microfono")'
        not in demo_js
    )


def test_text_command_rejected_while_runtime_busy(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)
    store = client.app.state.runtime_action_store
    store.update(
        {
            "action_id": "runtime-busy-action",
            "command_id": "runtime-busy-command",
            "phase": "navigating",
            "action": "go_to_pose",
            "goal_label": "inspection_station",
        }
    )

    blocked = client.post(
        "/api/text-command",
        json={"text": "robot, avanza medio metro", "auto_confirm": True},
    )
    status_ok = client.post(
        "/api/text-command",
        json={"text": "robot, estado", "auto_confirm": True},
    )
    stop_ok = client.post(
        "/api/text-command",
        json={"text": "robot para", "auto_confirm": True},
    )

    unknown_blocked = client.post(
        "/api/text-command",
        json={"text": "xyzzy galimatias sin sentido", "auto_confirm": True},
    )

    assert blocked.status_code == 409
    detail = blocked.json()["detail"]
    assert detail["code"] == "runtime_busy"
    assert detail["current_action"] == "go_to_pose"
    assert "allowed_priority_commands" in detail
    # Una orden desconocida tampoco esquiva el guard de runtime ocupado.
    assert unknown_blocked.status_code == 409
    assert unknown_blocked.json()["detail"]["code"] == "runtime_busy"
    assert status_ok.status_code == 200
    assert stop_ok.status_code == 200

    preempt_ok = client.post(
        "/api/text-command",
        json={
            "text": "robot, ve a la zona segura",
            "auto_confirm": True,
            "allow_preempt": True,
        },
    )
    assert preempt_ok.status_code == 200

    store.update(
        {
            "action_id": "runtime-busy-action",
            "command_id": "runtime-busy-command",
            "phase": "completed",
            "action": "go_to_pose",
        }
    )
    released = client.post(
        "/api/text-command",
        json={"text": "robot, avanza medio metro", "auto_confirm": True},
    )
    assert released.status_code == 200


def test_audio_command_rejects_busy_unknown_before_semantic_recovery(
    tmp_path: Path,
) -> None:
    client = build_test_client(tmp_path)
    client.app.state.runtime_action_store.update(
        {
            "action_id": "audio-busy-1",
            "phase": "navigating",
            "action": "go_to_pose",
            "goal_label": "inspection_station",
        }
    )
    semantic_calls: list[str] = []

    def unexpected_semantic_call(text: str, **_kwargs: object) -> None:
        semantic_calls.append(text)
        raise AssertionError("semantic recovery must not run while runtime is busy")

    client.app.state.semantic_interpreter.interpret = unexpected_semantic_call
    response = client.post(
        "/api/audio-command",
        data={"mock_transcript": "xyzzy galimatias", "auto_confirm": "true"},
        files={"audio": ("sample.webm", b"fake-audio", "audio/webm")},
    )

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "runtime_busy"
    assert semantic_calls == []


def test_audio_command_rechecks_runtime_after_semantic_recovery(
    tmp_path: Path,
) -> None:
    client = build_test_client(tmp_path)

    def semantic_recovery_then_runtime_busy(
        _text: str, **_kwargs: object
    ) -> SimpleNamespace:
        client.app.state.runtime_action_store.update(
            {
                "action_id": "became-busy-during-semantic",
                "phase": "navigating",
                "action": "go_to_pose",
            }
        )
        return SimpleNamespace(
            candidate={
                "intent": "take_snapshot",
                "requested_action": "take_snapshot",
                "object": {
                    "class": "ball",
                    "color": "orange",
                    "reference": "nearest",
                },
                "ambiguity": "none",
                "candidate_status": "proposed",
                "confidence": 0.99,
                "source": "test_semantic",
            },
            validation={"schema_status": "ok", "policy_status": "ok"},
            provider={"active_backend": "test_semantic"},
        )

    client.app.state.semantic_interpreter.interpret = (
        semantic_recovery_then_runtime_busy
    )
    response = client.post(
        "/api/audio-command",
        data={"mock_transcript": "haz lo de antes", "auto_confirm": "true"},
        files={"audio": ("sample.webm", b"fake-audio", "audio/webm")},
    )

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "runtime_busy"


@pytest.mark.parametrize(
    ("transcript", "expected_action"),
    [
        ("robot, estado", "report_status"),
        ("robot para", "stop"),
        ("cancelalo", "stop"),
        ("robot, aborta a zona segura", "emergency_abort_to_safe_zone"),
    ],
)
def test_audio_command_allows_closed_priority_actions_while_runtime_busy(
    tmp_path: Path,
    transcript: str,
    expected_action: str,
) -> None:
    client = build_test_client(tmp_path)
    client.app.state.runtime_action_store.update(
        {
            "action_id": "audio-priority-1",
            "phase": "navigating",
            "action": "go_to_pose",
        }
    )

    response = client.post(
        "/api/audio-command",
        data={"mock_transcript": transcript, "auto_confirm": "true"},
        files={"audio": ("sample.webm", b"fake-audio", "audio/webm")},
    )

    assert response.status_code == 200
    assert response.json()["command"]["action"] == expected_action


def test_runtime_policy_endpoint_aligns_ui_and_server(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    response = client.get("/api/runtime/policy")

    assert response.status_code == 200
    payload = response.json()
    assert payload["version"] == "2026.07.runtime-policy-v2"
    assert "go_to_pose" in payload["long_running_actions"]
    assert "stop" in payload["priority_actions"]
    assert "navigating" in payload["busy_phases"]
    assert "completed" in payload["terminal_phases"]
    assert "failed" in payload["terminal_phases"]
    completion_policy = payload["completion_policy"]
    assert completion_policy["truth_topic"] == "/tfg/hri/action_state"
    assert completion_policy["snapshot_endpoint"] == "/api/runtime/action-state"
    assert completion_policy["event_stream"] == "/api/runtime/events"
    assert completion_policy["long_running_initial_speech"] == (
        "acknowledge_start_only"
    )
    assert completion_policy["long_running_final_state_source"] == (
        "/api/runtime/events"
    )
    assert completion_policy["success_phase"] == "completed"
    assert completion_policy["ui_voice_must_not_claim_success_before_completed"] is True
    assert "failed" in completion_policy["non_success_terminal_phases"]
    assert "completed" not in completion_policy["non_success_terminal_phases"]


def test_runtime_contract_links_completion_policy(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    response = client.get("/api/runtime-contract")

    assert response.status_code == 200
    payload = response.json()
    assert payload["safety_boundary"]["completion_requires_action_state"] is True
    assert (
        payload["safety_boundary"]["runtime_completion_policy"] == "/api/runtime/policy"
    )
    assert (
        payload["linked_endpoints"]["runtime_completion_policy"]
        == "/api/runtime/policy"
    )


def test_demo_runtime_policy_syncs_phase_sets_from_backend() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    demo_js = (
        repo_root / "ros2_ws/src/apps/voice_gateway/voice_gateway/static/demo.js"
    ).read_text(encoding="utf-8")

    assert 'fetch("/api/runtime/policy")' in demo_js
    assert "payload.long_running_actions" in demo_js
    assert "payload.busy_phases" in demo_js
    assert "BUSY_RUNTIME_PHASES.add" in demo_js
    assert "payload.terminal_phases" in demo_js
    assert "TERMINAL_RUNTIME_PHASES.add" in demo_js


def test_gateway_cors_is_restricted_by_default() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    app_source = (
        repo_root / "ros2_ws/src/apps/voice_gateway/voice_gateway/app.py"
    ).read_text(encoding="utf-8")

    assert 'allow_origins=["*"]' not in app_source
    assert "resolved_settings.allowed_origins" in app_source

    default_origins = get_settings().allowed_origins
    assert "http://127.0.0.1:8010" in default_origins
    assert "*" not in default_origins


def test_demo_ui_consumes_runtime_events_with_pending_candidate() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    demo_js = (
        repo_root / "ros2_ws/src/apps/voice_gateway/voice_gateway/static/demo.js"
    ).read_text(encoding="utf-8")

    assert 'new EventSource("/api/runtime/events")' in demo_js
    assert "function handleRuntimeStateEvent(state)" in demo_js
    assert "function restorePendingCandidateIfAny()" in demo_js
    assert "function requestsStopWithPara(normalized)" in demo_js
    assert "Confirmado por estado ROS real, no por temporizador." in demo_js


def test_demo_ui_shows_live_action_card() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    static_dir = repo_root / "ros2_ws/src/apps/voice_gateway/voice_gateway/static"
    demo_html = (static_dir / "demo.html").read_text(encoding="utf-8")
    demo_js = (static_dir / "demo.js").read_text(encoding="utf-8")
    demo_css = (static_dir / "demo.css").read_text(encoding="utf-8")

    assert 'id="live-action-card"' in demo_html
    assert 'id="live-action-suggestions"' in demo_html
    assert "function updateLiveActionCard(state, phase, label" in demo_js
    assert "renderLiveActionSuggestions(state.suggested_next_actions)" in demo_js
    assert ".live-action-card" in demo_css


def test_demo_ui_has_command_queue_and_duplex_indicator() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    static_dir = repo_root / "ros2_ws/src/apps/voice_gateway/voice_gateway/static"
    demo_html = (static_dir / "demo.html").read_text(encoding="utf-8")
    demo_js = (static_dir / "demo.js").read_text(encoding="utf-8")
    demo_css = (static_dir / "demo.css").read_text(encoding="utf-8")

    assert 'id="duplex-indicator"' in demo_html
    assert 'id="command-timeline"' in demo_html
    assert "function setDuplexState(state)" in demo_js
    assert "function pushCommandTimeline(" in demo_js
    assert "function maybeHandleShortReply(" in demo_js
    assert "async function refreshServerQueue()" in demo_js
    assert 'fetch("/api/hri/queue")' in demo_js
    assert '.command-timeline li[data-status="ejecutando"]' in demo_css
    # Sin runtime activo, cancelar por voz descarta SOLO el candidato; nunca limpia el guard ROS.
    assert "function discardCandidate()" in demo_js
    cancel_branch = demo_js.split(
        "if (cancelWords.test(normalized) && !runtimeActionInProgress)", 1
    )[1].split("return true;", 1)[0]
    assert "discardCandidate();" in cancel_branch
    assert "clearPreview" not in cancel_branch
    assert "clearRuntimeAction" not in cancel_branch
    # El TTS del navegador no existe ni como funcion latente.
    assert "speakWithBrowserTts" not in demo_js


def test_demo_ui_cancels_inflight_tts_before_microphone_recording() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    demo_js = (
        repo_root / "ros2_ws/src/apps/voice_gateway/voice_gateway/static/demo.js"
    ).read_text(encoding="utf-8")
    speech_body = demo_js.split("async function speakAssistantResponse", 1)[1].split(
        "function initializeSpeechControls", 1
    )[0]
    recording_body = demo_js.split("async function startRecording()", 1)[1].split(
        "function stopRecording()", 1
    )[0]

    assert "let speechGeneration = 0;" in demo_js
    assert "let activeTtsAbortController = null;" in demo_js
    assert "function cancelPendingAssistantSpeech()" in demo_js
    assert "activeTtsAbortController?.abort();" in demo_js
    assert "signal: controller.signal" in speech_body
    assert speech_body.count("canStartAssistantSpeech(generation)") >= 3
    assert "AbortError" in speech_body
    assert recording_body.index(
        "cancelPendingAssistantSpeech();"
    ) < recording_body.index("await ensureRecorder();")


def test_demo_ui_correlates_terminal_runtime_events_with_known_ids() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    demo_js = (
        repo_root / "ros2_ws/src/apps/voice_gateway/voice_gateway/static/demo.js"
    ).read_text(encoding="utf-8")
    terminal_body = demo_js.split("function handleRuntimeStateEvent(state)", 1)[
        1
    ].split("function connectRuntimeEvents()", 1)[0]

    assert "function runtimeEventIdentifiers(...sources)" in demo_js
    assert 'read(["action_id", "actionId"])' in demo_js
    assert 'read(["command_id", "commandId"])' in demo_js
    assert "function terminalEventMatchesTrackedAction(state)" in demo_js
    assert "Legacy action_state payloads had no IDs" in demo_js
    assert "const identityMatches = Boolean(" in demo_js
    assert "if (!identityMatches)" in demo_js
    assert terminal_body.index(
        "if (!terminalEventMatchesTrackedAction(state))"
    ) < terminal_body.index("runtimeActionInProgress = null;")


def test_demo_ui_keeps_priority_stop_pending_until_terminal_runtime_state() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    demo_js = (
        repo_root / "ros2_ws/src/apps/voice_gateway/voice_gateway/static/demo.js"
    ).read_text(encoding="utf-8")
    execution_body = demo_js.split("function updateExecution(payload)", 1)[1].split(
        "function maybeHandleShortReply", 1
    )[0]
    hard_stop_body = demo_js.split("async function executeHardStop()", 1)[1].split(
        "async function refreshActivity", 1
    )[0]
    terminal_body = demo_js.split("function handleRuntimeStateEvent(state)", 1)[
        1
    ].split("function connectRuntimeEvents", 1)[0]
    matcher_body = demo_js.split(
        "function terminalEventMatchesTrackedAction(state)", 1
    )[1].split("function rememberRuntimeCancellationRequest", 1)[0]

    assert "let runtimeCancellationPending = null;" in demo_js
    assert "function rememberRuntimeCancellationRequest()" in demo_js
    assert (
        'action === "stop" && (runtimeActionInProgress || runtimeCancellationPending)'
        in execution_body
    )
    assert (
        "Parada solicitada. La confirmacion final llegara por SSE/action_state."
        in execution_body
    )
    assert 'clearRuntimeAction("stop")' not in execution_body
    assert 'eventAction === "stop"' in matcher_body
    assert '["canceled", "emergency_stopped"].includes(phase)' in matcher_body
    assert "identityMatches" in matcher_body
    assert "const cancellationSettled = runtimeStopRequested" in hard_stop_body
    assert "if (!cancellationSettled)" in hard_stop_body
    assert '"canceled", "emergency_stopped"' in terminal_body
    assert terminal_body.index(
        "if (!terminalEventMatchesTrackedAction(state))"
    ) < terminal_body.index("runtimeCancellationPending = null;")
    assert terminal_body.index('"canceled", "emergency_stopped"') < terminal_body.index(
        "speakAssistantResponse(message)"
    )


def test_demo_ui_preserves_runtime_cancel_acknowledgment() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    demo_js = (
        repo_root / "ros2_ws/src/apps/voice_gateway/voice_gateway/static/demo.js"
    ).read_text(encoding="utf-8")
    dialogue_gate_body = demo_js.split(
        "function applyDialogueExecutionGate(dialogue)", 1
    )[1].split("function updateExecution", 1)[0]
    preview_body = demo_js.split("async function previewText(text)", 1)[1].split(
        "async function previewAudio", 1
    )[0]

    assert "dialogue.runtime_cancel_requested" in dialogue_gate_body
    assert (
        'setOperationalState(dispatched ? "executing" : "blocked", message)'
        in dialogue_gate_body
    )
    assert (
        "Solicitud de parada enviada. Espera el estado ROS final antes de continuar."
        in dialogue_gate_body
    )
    assert "dialogue?.runtime_cancel_requested" in preview_body
    assert "speakAssistantResponse(lastSpokenResponse).catch(() => {});" in preview_body


def test_demo_ui_sends_short_cancellation_to_server_while_runtime_is_active() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    demo_js = (
        repo_root / "ros2_ws/src/apps/voice_gateway/voice_gateway/static/demo.js"
    ).read_text(encoding="utf-8")
    short_reply_body = demo_js.split("function maybeHandleShortReply(clean)", 1)[
        1
    ].split("function resolveRepeatRequest", 1)[0]

    assert (
        "if (cancelWords.test(normalized) && !runtimeActionInProgress)"
        in short_reply_body
    )
    assert "discardCandidate();" in short_reply_body


def test_browser_clients_require_explicit_hardware_confirmation_without_counts() -> (
    None
):
    repo_root = Path(__file__).resolve().parents[1]
    static_dir = repo_root / "ros2_ws/src/apps/voice_gateway/voice_gateway/static"
    app_js = (static_dir / "app.js").read_text(encoding="utf-8")
    demo_js = (static_dir / "demo.js").read_text(encoding="utf-8")
    app_send_body = app_js.split("async function sendTextCommand", 1)[1].split(
        "async function sendAudioCommand", 1
    )[0]
    demo_execute_body = demo_js.split("async function executePreview()", 1)[1].split(
        "async function executeImmediateCommand", 1
    )[0]

    for source in (app_js, demo_js):
        assert "function renderHardwareConfirmation" in source
        assert "La confirmacion de hardware ha caducado" in source
        assert "hardware_confirm: true" in source
    assert "hardware_challenge_id: hardwareConfirmation.challengeId" in app_send_body
    assert (
        "hardware_challenge_id: hardwareConfirmation.challengeId" in demo_execute_body
    )
    assert "confirmation_count:" not in app_send_body
    assert "confirmation_count:" not in demo_execute_body
    assert 'hardwareCancelButton.textContent = "Cancelar hardware"' in app_js
    assert 'clearButton.textContent = "Cancelar confirmacion"' in demo_js
    assert "La confirmacion de hardware requiere pulsar el boton" in demo_js


def test_tts_piper_unavailable_reports_clean_fallback(tmp_path: Path) -> None:
    settings = replace(
        get_settings(),
        transcriber_backend="mock",
        use_ros_orchestrator=False,
        command_log_path=tmp_path / "mock_hw" / "command_log.jsonl",
        activity_root=tmp_path / "voice_gateway_activity",
        diagnostics_root=tmp_path / "diagnostics",
        activity_recent_limit=5,
        tts_backend="piper",
        piper_command=str(tmp_path / "missing-piper"),
        piper_model_path=tmp_path / "missing-model.onnx",
    )
    client = TestClient(create_app(settings))

    status = client.get("/api/tts/status")
    assert status.status_code == 200
    assert status.json()["backend"] == "piper"
    assert status.json()["available"] is False

    response = client.post("/api/tts/speak", json={"text": "Hola"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["backend"] == "piper"
    assert payload["spoken"] is False
    assert payload["audio_url"] is None
    assert "piper" in payload["reason"].lower()


def test_hardware_safe_preview_blocks_micro_motion_but_not_as_unknown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE")
    monkeypatch.setenv("TFG_GO2_REAL_MOTION_ENABLE", "0")
    client = build_test_client(tmp_path)

    response = client.post(
        "/api/preview-command",
        json={"text": "robot, avanza 20 centimetros", "source": "lab_test"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["command"]["action"] == "move_forward"
    assert payload["command"]["parameters"]["distance_m"] == 0.2
    assert payload["safety"]["allowed"] is False
    assert "Micro-movimiento reconocido" in payload["safety"]["reason"]


def test_environment_update_endpoint_tracks_discovered_zones(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    before = client.get("/api/environment")
    assert before.status_code == 200
    before_payload = before.json()
    assert before_payload["validated_count"] >= 1

    update = client.post(
        "/api/update-environment",
        json={
            "name": "Estacion Descubierta Amarilla",
            "x_m": 1.55,
            "y_m": 0.95,
            "source": "test_circuit_analyzer",
            "kind": "visual_target",
            "confidence": 0.91,
            "validated": True,
        },
    )
    assert update.status_code == 200
    assert update.json()["accepted"] is True

    after = client.get("/api/environment")
    zones = {item["name"]: item for item in after.json()["known_zones"]}
    assert "estacion_descubierta_amarilla" in zones
    assert zones["estacion_descubierta_amarilla"]["kind"] == "visual_target"


def test_environment_endpoint_loads_generated_interactable_objects(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "SIMULATION")
    client = build_test_client(tmp_path)

    response = client.get("/api/environment")

    assert response.status_code == 200
    zones = {item["name"]: item for item in response.json()["known_zones"]}
    expected = {"bottle_green", "ball_orange", "box_blue", "button_red"}
    assert expected.issubset(zones)
    assert {zones[name]["kind"] for name in expected} == {"interactable_object"}


def test_perception_inventory_endpoint_defaults_to_empty(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    response = client.get("/api/perception/inventory")

    assert response.status_code == 200
    payload = response.json()
    assert payload["topic"] == "/tfg/perception/detections"
    assert payload["inventory"]["available"] is False
    assert payload["inventory"]["detection_count"] == 0


def test_dialogue_inventory_question_without_scan_is_read_only(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    response = client.post(
        "/api/dialogue-turn",
        json={"text": "que ves ahora mismo", "session_id": "inventory-question"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["candidate_action"] == "perception_inventory_report"
    assert payload["command"] is None
    assert payload["blocked"] is False
    assert payload["semantic_frame"]["intent_type"] == "vision_read_only"
    assert payload["semantic_frame"]["perception_required"] is True
    assert payload["semantic_frame"]["object_class"] is None
    options = {item["id"]: item for item in payload["next_step_options"]}
    assert options["explore_environment"]["command_text"] == (
        "robot, explora el laboratorio"
    )
    assert options["explore_environment"]["enabled"] is True


def test_dialogue_show_me_object_prepares_read_only_snapshot(
    tmp_path: Path,
) -> None:
    client = build_test_client(tmp_path)

    response = client.post(
        "/api/dialogue-turn",
        json={"text": "ensename la botella verde", "session_id": "show-bottle"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["object_class"] == "bottle"
    assert payload["candidate_action"] == "photo"
    assert payload["candidate_command_text"] == (
        "robot, saca una foto de la botella verde"
    )
    assert payload["command"]["action"] == "take_snapshot"
    assert payload["safety"]["allowed"] is True
    assert payload["semantic_frame"]["perception_required"] is True
    assert payload["semantic_frame"]["contact_required"] is False


def test_dialogue_contextual_affordance_question_uses_active_object(
    tmp_path: Path,
) -> None:
    client = build_test_client(tmp_path)
    session_id = "contextual-affordance"

    first = client.post(
        "/api/dialogue-turn",
        json={"text": "localiza el balon naranja", "session_id": session_id},
    )
    assert first.status_code == 200
    assert first.json()["object_class"] == "ball"

    response = client.post(
        "/api/dialogue-turn",
        json={"text": "que puedes hacer con eso", "session_id": session_id},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["graph_node"] == "object_affordance_menu"
    assert payload["formal_state"] == "suggesting_affordances"
    assert payload["object_class"] == "ball"
    assert payload["blocked"] is False
    assert "En este escenario puedo navegar" not in payload["spoken_response"]
    option_ids = {item["id"] for item in payload["next_step_options"]}
    assert {"take_snapshot", "push_object", "report_status"} <= option_ids
    assert payload["semantic_frame"]["intent_type"] == "object_interaction"
    assert payload["semantic_frame"]["object_class"] == "ball"


@pytest.mark.parametrize(
    "text",
    (
        "que puedes hacer con la botella verde",
        "opciones para la botella verde",
    ),
)
def test_dialogue_explicit_object_affordance_question_uses_inventory(
    tmp_path: Path, text: str
) -> None:
    client = build_test_client(tmp_path)
    session_id = f"explicit-object-affordance-{text[:8]}"
    client.app.state.perception_inventory_store.update(_localized_dialogue_inventory())

    response = client.post(
        "/api/dialogue-turn",
        json={"text": text, "session_id": session_id},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["graph_node"] == "object_affordance_menu"
    assert payload["formal_state"] == "suggesting_affordances"
    assert payload["blocked"] is False
    assert payload["command"] is None
    assert payload["object_class"] == "bottle"
    assert payload["object_id"] == "bottle_green_1"
    assert payload["candidate_action"] == "object_affordance_menu"
    assert "En este escenario puedo navegar" not in payload["spoken_response"]
    assert "take_snapshot" in payload["object_allowed_actions"]
    assert "push" in payload["object_blocked_actions"]
    option_ids = {item["id"] for item in payload["next_step_options"]}
    assert {"take_snapshot", "report_status"} <= option_ids
    assert payload["semantic_frame"]["intent_type"] == "object_interaction"
    assert payload["semantic_frame"]["object_class"] == "bottle"
    assert (
        payload["semantic_frame"]["execution_contract"]
        == "dialogue_candidate_without_runtime_command"
    )
    semantic_candidate = payload["semantic_interpreter"]["candidate"]
    assert semantic_candidate["intent"] == "ask_capabilities"
    assert semantic_candidate["object"]["class"] == "bottle"
    assert semantic_candidate["object"]["color"] == "green"
    assert semantic_candidate["safety"]["may_publish_ros"] is False

    blocked = client.post(
        "/api/dialogue-turn",
        json={"text": "empujala", "session_id": session_id},
    )

    assert blocked.status_code == 200
    blocked_payload = blocked.json()
    assert blocked_payload["blocked"] is True
    assert blocked_payload["object_class"] == "bottle"
    assert blocked_payload["object_id"] == "bottle_green_1"
    assert blocked_payload["candidate_action"] == "push"


def test_dialogue_explains_seen_object_without_spatial_motion_contract(
    tmp_path: Path,
) -> None:
    client = build_test_client(tmp_path)
    session_id = "visual-only-object-block"
    client.app.state.perception_inventory_store.update(
        {
            "scenario": "lab_discovery",
            "mode": "visual_pose_guess",
            "source": "visual_pose_guess",
            "detections": [
                {
                    "object_id": "bottle_green_visual_1",
                    "label": "Botella verde",
                    "object_class": "bottle",
                    "color": "green",
                    "confidence": 0.93,
                    "x_m": 1.1,
                    "y_m": 0.3,
                    "distance_m": 1.4,
                    "bearing_deg": 15.0,
                }
            ],
        }
    )

    response = client.post(
        "/api/dialogue-turn",
        json={
            "text": "robot, acercate a la botella verde",
            "session_id": session_id,
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["blocked"] is True
    assert payload["execution_ready"] is False
    assert payload["command"] is None
    assert payload["object_id"] == "bottle_green_visual_1"
    assert payload["candidate_action"] == "approach"
    assert "fuente espacial" in payload["reason"]
    assert "veo la botella verde" in payload["spoken_response"].lower()
    assert "foto" in payload["spoken_response"]
    option_ids = {item["id"] for item in payload["next_step_options"]}
    assert {"take_snapshot", "inspect", "explore_environment", "report_status"} <= (
        option_ids
    )
    assert (
        payload["semantic_frame"]["execution_contract"] == "blocked_by_graph_or_safety"
    )


def test_environment_endpoint_merges_perception_inventory(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)
    client.app.state.perception_inventory_store.update(
        {
            "scenario": "lab_discovery",
            "mode": "semantic_discovery_ground_truth",
            "requires_real_perception_replacement": True,
            "detections": [
                {
                    "object_id": "discovery_ball_orange_1",
                    "label": "Pelota naranja descubierta",
                    "object_class": "ball",
                    "color": "orange",
                    "x_m": 1.25,
                    "y_m": 0.8,
                    "distance_m": 1.48,
                    "bearing_deg": 32.0,
                    "confidence": 0.86,
                    "approach_goal": {"x_m": 1.25, "y_m": 0.2, "yaw_deg": 90.0},
                    "affordances": ["approach_object", "take_snapshot", "push_object"],
                },
                {
                    "object_id": "discovery_bottle_green_1",
                    "label": "Botella verde dudosa",
                    "object_class": "bottle",
                    "color": "green",
                    "x_m": -1.1,
                    "y_m": 1.0,
                    "confidence": 0.42,
                    "ambiguous": True,
                },
            ],
        }
    )

    response = client.get("/api/environment")

    assert response.status_code == 200
    payload = response.json()
    zones = {item["name"]: item for item in payload["known_zones"]}
    ball = zones["discovery_ball_orange_1"]
    bottle = zones["discovery_bottle_green_1"]
    assert ball["kind"] == "perceived_object"
    assert ball["validated"] is True
    assert ball["affordances"] == ["approach_object", "take_snapshot", "push_object"]
    assert bottle["validated"] is False
    assert bottle["ambiguous"] is True
    assert payload["perception"]["available"] is True
    assert payload["perception"]["detection_count"] == 2
    assert payload["perception"]["summary"]["classes"] == {"ball": 1, "bottle": 1}
    assert payload["perception"]["requires_real_perception_replacement"] is True


def test_perception_inventory_keeps_ambiguous_localized_objects_valid(
    tmp_path: Path,
) -> None:
    client = build_test_client(tmp_path)
    client.app.state.perception_inventory_store.update(
        {
            "scenario": "lab_discovery",
            "mode": "semantic_discovery_ground_truth",
            "detections": [
                {
                    "object_id": "discovery_ball_blue_1",
                    "object_class": "ball",
                    "color": "blue",
                    "x_m": 0.8,
                    "y_m": 0.4,
                    "distance_m": 1.2,
                    "bearing_deg": 35.0,
                    "confidence": 0.94,
                    "ambiguous": True,
                    "approach_goal": {"x_m": 0.8, "y_m": 0.4, "yaw_deg": 20.0},
                },
                {
                    "object_id": "discovery_ball_blue_2",
                    "object_class": "ball",
                    "color": "blue",
                    "x_m": 1.0,
                    "y_m": -0.5,
                    "distance_m": 1.5,
                    "bearing_deg": -42.0,
                    "confidence": 0.91,
                    "ambiguous": True,
                    "approach_goal": {"x_m": 1.0, "y_m": -0.5, "yaw_deg": -25.0},
                },
            ],
        }
    )

    payload = client.get("/api/perception/inventory").json()["inventory"]

    assert payload["summary"]["ambiguous_count"] == 2
    assert payload["summary"]["validated_count"] == 2
    assert all(item["validated"] is True for item in payload["detections"])


def test_dialogue_disambiguates_duplicate_objects_and_executes_selected_id(
    tmp_path: Path,
) -> None:
    client = build_test_client(tmp_path)
    session_id = "perception-disambiguation"
    client.app.state.perception_inventory_store.update(
        {
            "scenario": "lab_discovery",
            "mode": "semantic_discovery_ground_truth",
            "source": "semantic_discovery_ground_truth",
            "detections": [
                {
                    "object_id": "discovery_ball_blue_1",
                    "label": "Pelota azul izquierda",
                    "object_class": "ball",
                    "color": "blue",
                    "distance_m": 1.2,
                    "bearing_deg": 35.0,
                    "confidence": 0.94,
                    "approach_goal": {"x_m": 0.8, "y_m": 0.4, "yaw_deg": 20.0},
                },
                {
                    "object_id": "discovery_ball_blue_2",
                    "label": "Pelota azul derecha",
                    "object_class": "ball",
                    "color": "blue",
                    "distance_m": 1.5,
                    "bearing_deg": -42.0,
                    "confidence": 0.91,
                    "approach_goal": {"x_m": 1.0, "y_m": -0.5, "yaw_deg": -25.0},
                },
                {
                    "object_id": "discovery_ball_orange_1",
                    "label": "Pelota naranja cercana",
                    "object_class": "ball",
                    "color": "orange",
                    "distance_m": 0.6,
                    "bearing_deg": 4.0,
                    "confidence": 0.96,
                    "approach_goal": {"x_m": 0.2, "y_m": 0.0, "yaw_deg": 0.0},
                },
            ],
        }
    )

    ambiguous = client.post(
        "/api/dialogue-turn",
        json={
            "text": "robot, acercate a la pelota azul",
            "session_id": session_id,
        },
    )

    assert ambiguous.status_code == 200
    ambiguous_payload = ambiguous.json()
    assert ambiguous_payload["graph_node"] == "clarifying_object"
    assert ambiguous_payload["execution_ready"] is False
    assert len(ambiguous_payload["ambiguity_candidates"]) == 2
    client.app.state.dialogue_manager.sync_runtime_state(
        session_id,
        {
            "available": True,
            "action": "explore_environment",
            "phase": "completed",
            "message": "Reconocimiento 360 completado.",
        },
    )

    selected = client.post(
        "/api/dialogue-turn",
        json={"text": "la segunda", "session_id": session_id},
    )

    assert selected.status_code == 200
    selected_payload = selected.json()
    assert selected_payload["object_id"] == "discovery_ball_blue_2"
    assert selected_payload["execution_ready"] is True
    assert selected_payload["command"]["parameters"]["object_id"] == (
        "discovery_ball_blue_2"
    )


def test_dialogue_execute_recovers_selected_object_id_from_durable_session_state(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    expected_object_id = "discovery_ball_orange_1"

    class _ObjectEchoRosClient(_FakeRosClient):
        def submit_text_command(self, **kwargs: object) -> dict[str, object]:
            self.calls.append(dict(kwargs))
            parameters = dict(kwargs.get("parameter_overrides") or {})
            return {
                "transcription": {
                    "backend": "text",
                    "transcript": str(kwargs.get("text") or ""),
                    "language": self.language,
                },
                "command": {
                    "raw_text": str(kwargs.get("text") or ""),
                    "normalized_text": "robot busca pelota naranja descubierta",
                    "action": "find_visual_target",
                    "target": "task",
                    "parameters": parameters,
                    "confidence": None,
                    "requires_confirmation": False,
                    "required_confirmations": 0,
                    "confirmations_provided": 1,
                    "source": str(kwargs.get("source") or "dialogue_handoff"),
                    "matched_rule": None,
                },
                "outcome": {
                    "accepted": True,
                    "executed": True,
                    "requires_confirmation": False,
                    "required_confirmations": 0,
                    "confirmations_provided": 1,
                    "message": "objetivo perceptivo aceptado",
                },
            }

    _ObjectEchoRosClient.instances.clear()
    monkeypatch.setattr("voice_gateway.app.RosOrchestratorClient", _ObjectEchoRosClient)
    settings = replace(
        get_settings(),
        transcriber_backend="mock",
        use_ros_orchestrator=True,
        monitor_ros_perception=False,
        command_log_path=tmp_path / "mock_hw" / "command_log.jsonl",
        activity_root=tmp_path / "voice_gateway_activity",
        diagnostics_root=tmp_path / "diagnostics",
        activity_recent_limit=5,
    )
    client = TestClient(create_app(settings))
    fake_ros = _ObjectEchoRosClient.instances[-1]
    client.app.state.perception_inventory_store.update(
        {
            "scenario": "lab_discovery",
            "mode": "semantic_discovery_ground_truth",
            "source": "semantic_discovery_ground_truth",
            "available": True,
            "detections": [
                {
                    "object_id": "discovery_ball_blue_1",
                    "label": "Pelota azul descubierta",
                    "object_class": "ball",
                    "color": "blue",
                    "distance_m": 1.1,
                    "bearing_deg": -12.0,
                    "confidence": 0.94,
                    "validated": True,
                    "localized": True,
                    "approach_goal": {"x_m": 0.6, "y_m": -0.2, "yaw_deg": -8.0},
                },
                {
                    "object_id": expected_object_id,
                    "label": "Pelota naranja descubierta",
                    "object_class": "ball",
                    "color": "orange",
                    "distance_m": 2.7,
                    "bearing_deg": 31.0,
                    "confidence": 0.817,
                    "validated": True,
                    "localized": True,
                    "approach_goal": {"x_m": -2.05, "y_m": 1.95, "yaw_deg": 90.0},
                },
            ],
        }
    )
    session_id = "smoke-lab-discovery-ordinal"

    ambiguous = client.post(
        "/api/dialogue-turn",
        json={"text": "robot, acercate a la pelota", "session_id": session_id},
    )
    assert ambiguous.status_code == 200
    assert ambiguous.json()["graph_node"] == "clarifying_object"

    selected = client.post(
        "/api/dialogue-turn",
        json={"text": "la segunda", "session_id": session_id},
    )
    selected_payload = selected.json()
    assert selected_payload["object_id"] == expected_object_id

    # Reproduce the smoke failure: durable identity survives but ephemeral
    # parameter overrides are absent when the handoff starts.
    session = client.app.state.dialogue_manager.sessions[session_id]
    session.pending_parameter_overrides = {}

    executed = client.post(
        "/api/dialogue-execute",
        json={
            "session_id": session_id,
            "expected_command_text": selected_payload["candidate_command_text"],
            "explicit_confirm": True,
            "source": "smoke_lab_discovery_hri",
        },
    )

    assert executed.status_code == 200
    parameters = executed.json()["execution"]["command"]["parameters"]
    assert parameters["object_id"] == expected_object_id
    assert parameters["target_name"] == expected_object_id
    assert parameters["perception_validated"] is True
    assert fake_ros.calls[-1]["parameter_overrides"] == parameters


def test_dialogue_clarification_survives_late_non_explore_completion(
    tmp_path: Path,
) -> None:
    # Regresion: la carrera no es solo con explore_environment. La finalizacion
    # tardia de CUALQUIER accion (aqui go_to_pose) entre la pregunta ambigua y
    # "la segunda" no debe perder la desambiguacion.
    client = build_test_client(tmp_path)
    session_id = "perception-disambiguation-race"
    client.app.state.perception_inventory_store.update(
        {
            "scenario": "lab_discovery",
            "mode": "semantic_discovery_ground_truth",
            "source": "semantic_discovery_ground_truth",
            "detections": [
                {
                    "object_id": "discovery_ball_blue_1",
                    "label": "Pelota azul izquierda",
                    "object_class": "ball",
                    "color": "blue",
                    "confidence": 0.94,
                    "approach_goal": {"x_m": 0.8, "y_m": 0.4, "yaw_deg": 20.0},
                },
                {
                    "object_id": "discovery_ball_blue_2",
                    "label": "Pelota azul derecha",
                    "object_class": "ball",
                    "color": "blue",
                    "confidence": 0.91,
                    "approach_goal": {"x_m": 1.0, "y_m": -0.5, "yaw_deg": -25.0},
                },
            ],
        }
    )

    ambiguous = client.post(
        "/api/dialogue-turn",
        json={"text": "robot, acercate a la pelota azul", "session_id": session_id},
    )
    assert ambiguous.status_code == 200
    assert ambiguous.json()["graph_node"] == "clarifying_object"

    # Una accion NO-explore termina justo ahora (la carrera que antes rompia).
    client.app.state.dialogue_manager.sync_runtime_state(
        session_id,
        {
            "available": True,
            "action": "go_to_pose",
            "phase": "completed",
            "message": "Navegacion previa completada.",
        },
    )

    selected = client.post(
        "/api/dialogue-turn",
        json={"text": "la segunda", "session_id": session_id},
    )

    assert selected.status_code == 200
    selected_payload = selected.json()
    assert selected_payload["object_id"] == "discovery_ball_blue_2"
    assert selected_payload["execution_ready"] is True

    executed = client.post(
        "/api/dialogue-execute",
        json={
            "session_id": session_id,
            "expected_command_text": selected_payload["candidate_command_text"],
            "explicit_confirm": True,
        },
    )

    assert executed.status_code == 200
    parameters = executed.json()["execution"]["command"]["parameters"]
    assert parameters["object_id"] == "discovery_ball_blue_2"
    assert parameters["target_name"] == "discovery_ball_blue_2"
    assert parameters["perception_validated"] is True


def test_text_command_rejects_stale_perception_override(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    response = client.post(
        "/api/text-command",
        json={
            "text": "robot, busca la pelota azul",
            "auto_confirm": True,
            "parameter_overrides": {
                "object_id": "object-that-does-not-exist",
                "perception_validated": True,
            },
        },
    )

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "stale_perception_target"


def test_text_command_accepts_exact_ambiguous_perception_override(
    tmp_path: Path,
) -> None:
    client = build_test_client(tmp_path)
    client.app.state.perception_inventory_store.update(
        {
            "scenario": "lab_discovery",
            "mode": "semantic_discovery_ground_truth",
            "detections": [
                {
                    "object_id": "discovery_ball_blue_2",
                    "label": "Pelota azul derecha",
                    "object_class": "ball",
                    "color": "blue",
                    "confidence": 0.91,
                    "validated": True,
                    "ambiguous": True,
                    "approach_goal": {"x_m": 1.0, "y_m": -0.5, "yaw_deg": -25.0},
                }
            ],
        }
    )

    response = client.post(
        "/api/text-command",
        json={
            "text": "robot, busca la pelota azul",
            "auto_confirm": True,
            "parameter_overrides": {"object_id": "discovery_ball_blue_2"},
        },
    )

    assert response.status_code == 200
    parameters = response.json()["command"]["parameters"]
    assert parameters["object_id"] == "discovery_ball_blue_2"
    assert parameters["x_m"] == 1.0
    assert parameters["y_m"] == -0.5


def test_action_contract_examples_are_parseable() -> None:
    parser = RuleIntentParser()

    for item in ACTION_CONTRACT:
        examples = item.get("examples") or []
        assert examples, item["action"]
        parsed = parser.parse(str(examples[0]), source="contract_test")
        assert parsed.action.value == item["action"]


def test_runtime_action_state_endpoint_defaults_to_idle(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    response = client.get("/api/runtime/action-state")

    assert response.status_code == 200
    payload = response.json()
    assert payload["topic"] == "/tfg/hri/action_state"
    assert payload["state"]["schema"] == "tfg.hri.action_state.v1"
    assert payload["state"]["phase"] == "idle"
    assert payload["state"]["can_accept_normal_command"] is True


def test_runtime_action_state_endpoint_reads_store_updates(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)
    client.app.state.runtime_action_store.update(
        {
            "action_id": "sim-000100",
            "action": "go_to_pose",
            "target": "charging_station",
            "phase": "navigating",
            "message": "Objetivo aceptado; Nav2 esta navegando.",
        }
    )

    response = client.get("/api/runtime/action-state")

    assert response.status_code == 200
    state = response.json()["state"]
    assert state["action_id"] == "sim-000100"
    assert state["phase"] == "navigating"
    assert state["can_accept_normal_command"] is False


def test_runtime_motion_safety_endpoint_expires_live_permission(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)
    client.app.state.motion_safety_store.update(
        {
            "schema": "tfg.go2.live-motion-safety.v1",
            "target_mode": "HARDWARE_MICRO_LAB",
            "movement_allowed": True,
            "blocking_reasons": [],
        }
    )

    response = client.get("/api/runtime/motion-safety")

    assert response.status_code == 200
    payload = response.json()
    assert payload["topic"] == "/tfg/go2/motion_safety_state"
    assert payload["available"] is True
    assert payload["state"]["movement_allowed"] is True


def test_runtime_go2_bridge_endpoint_reports_only_fresh_ros_status(
    tmp_path: Path,
) -> None:
    client = build_test_client(tmp_path)
    client.app.state.go2_bridge_store.update(
        {
            "schema": "tfg.go2.command_bridge.status.v1",
            "state": "dispatched_unconfirmed",
            "backend": "sdk2",
            "command_id": "bridge-1",
        }
    )

    response = client.get("/api/runtime/go2-bridge")

    assert response.status_code == 200
    payload = response.json()
    assert payload["topic"] == "/tfg/go2/command_bridge/status"
    assert payload["available"] is True
    assert payload["state"]["state"] == "dispatched_unconfirmed"


def test_runtime_events_route_is_registered(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)
    paths = {getattr(route, "path", "") for route in client.app.routes}

    assert "/api/runtime/events" in paths
    assert "/api/runtime/events-snapshot" in paths


def test_runtime_events_snapshot_returns_buffered_updates(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)
    client.app.state.runtime_action_store.update(
        {
            "action_id": "sim-000101",
            "action": "go_to_charging_station",
            "target": "base",
            "phase": "dispatching",
            "message": "Enviando objetivo a Nav2.",
        }
    )
    client.app.state.runtime_action_store.update(
        {
            "action_id": "sim-000101",
            "action": "go_to_charging_station",
            "target": "base",
            "phase": "completed",
            "message": "Objetivo alcanzado.",
        }
    )

    response = client.get("/api/runtime/events-snapshot")

    assert response.status_code == 200
    payload = response.json()
    assert payload["count"] == 2
    assert [event["state"]["phase"] for event in payload["events"]] == [
        "dispatching",
        "completed",
    ]
