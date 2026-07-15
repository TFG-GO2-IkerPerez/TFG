from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from http.cookies import SimpleCookie
from pathlib import Path

import pytest

pytest.importorskip("fastapi")

import voice_gateway.app as gateway_app  # noqa: E402
from go2_bridge.authority import AuthorityKey  # noqa: E402
from go2_bridge.operator_authorization import (  # noqa: E402
    OperatorAuthorizationSigner,
)
from tests.asgi_client import ASGISyncClient  # noqa: E402
from voice_gateway.config import get_settings  # noqa: E402


_CONTROL_ORIGIN = "http://127.0.0.1:8010"
_GATEWAY_BASE = "http://127.0.0.1:8000"
_ACTION_BY_TEXT = {
    "robot para": "stop",
    "robot, estado": "report_status",
    "robot, saca una foto": "take_snapshot",
    "robot, aborta a zona segura": "emergency_abort_to_safe_zone",
    "robot, avanza 20 centimetros": "move_forward",
}


class _CaptureRosClient:
    instances: list["_CaptureRosClient"] = []

    def __init__(self, _service_name: str, *, language: str) -> None:
        self.language = language
        self.calls: list[dict[str, object]] = []
        self.instances.append(self)

    def publish_zero_twist(self) -> bool:
        return True

    def submit_text_command(self, **kwargs: object) -> dict[str, object]:
        self.calls.append(dict(kwargs))
        text = str(kwargs["text"])
        action = _ACTION_BY_TEXT.get(text, "unknown")
        return {
            "transcription": {
                "backend": "capture-only",
                "transcript": text,
                "language": self.language,
            },
            "command": {"action": action, "target": "base", "parameters": {}},
            "outcome": {
                "accepted": True,
                "executed": True,
                "requires_confirmation": False,
                "message": "captured without ROS or hardware",
            },
        }


@pytest.fixture
def hardware_gateway(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[ASGISyncClient, _CaptureRosClient]:
    _CaptureRosClient.instances.clear()
    signer = OperatorAuthorizationSigner(
        AuthorityKey("p1-regression", "v1", b"p" * 32),
        utc_clock=lambda: datetime(2026, 7, 14, 12, 0, tzinfo=timezone.utc),
    )
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_MICRO_LAB")
    # The capture-only ROS client exercises the confirmation/ledger flow only;
    # production keeps both gates closed until real lab evidence exists.
    monkeypatch.setenv("TFG_SCAN_FIRST_REQUIRED", "0")
    monkeypatch.setenv("TFG_GO2_REAL_MOTION_ENABLE", "1")
    monkeypatch.setattr(gateway_app, "RosOrchestratorClient", _CaptureRosClient)
    monkeypatch.setattr(
        gateway_app,
        "_load_operator_authorization_signer",
        lambda: (signer, None),
    )
    settings = replace(
        get_settings(),
        transcriber_backend="mock",
        use_ros_orchestrator=True,
        monitor_ros_perception=False,
        allowed_origins=(_CONTROL_ORIGIN,),
        command_log_path=tmp_path / "command_log.jsonl",
        activity_root=tmp_path / "activity",
        diagnostics_root=tmp_path / "diagnostics",
    )
    client = ASGISyncClient(
        gateway_app.create_app(settings),
        base_url=_GATEWAY_BASE,
    )
    return client, _CaptureRosClient.instances[-1]


def _cookie_header(response: object) -> str:
    cookie = SimpleCookie()
    cookie.load(response.headers["set-cookie"])
    morsel = cookie["tfg_hardware_session"]
    assert morsel["httponly"]
    assert morsel["samesite"].lower() == "strict"
    return f"tfg_hardware_session={morsel.value}"


def _browser_headers(cookie: str, request_token: str) -> dict[str, str]:
    return {
        "Origin": _CONTROL_ORIGIN,
        "Cookie": cookie,
        "X-TFG-Hardware-Token": request_token,
    }


@pytest.mark.parametrize(
    ("text", "expected_action"),
    [
        ("robot para", "stop"),
        ("robot, estado", "report_status"),
        ("robot, saca una foto", "take_snapshot"),
        ("robot, aborta a zona segura", "emergency_abort_to_safe_zone"),
    ],
)
def test_hardware_text_commands_without_confirmation_dispatch_immediately(
    hardware_gateway: tuple[ASGISyncClient, _CaptureRosClient],
    text: str,
    expected_action: str,
) -> None:
    client, ros = hardware_gateway
    if expected_action == "stop":
        client.app.state.runtime_action_store.update(
            {
                "action_id": "busy-before-stop",
                "action": "go_to_pose",
                "phase": "navigating",
            }
        )

    response = client.post(
        "/api/text-command",
        json={"text": text, "auto_confirm": True, "source": "p1-text"},
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["command"]["action"] == expected_action
    assert "hardware_confirmation" not in payload
    assert len(ros.calls) == 1
    assert ros.calls[0]["confirmation_count"] == 0
    assert ros.calls[0]["auto_confirm"] is False
    assert ros.calls[0]["operator_authorization"] is None


@pytest.mark.parametrize(
    ("transcript", "expected_action"),
    [
        ("robot para", "stop"),
        ("robot, estado", "report_status"),
    ],
)
def test_hardware_audio_stop_and_status_need_no_confirmation(
    hardware_gateway: tuple[ASGISyncClient, _CaptureRosClient],
    transcript: str,
    expected_action: str,
) -> None:
    client, ros = hardware_gateway
    client.app.state.runtime_action_store.update(
        {
            "action_id": "busy-before-audio-priority",
            "action": "go_to_pose",
            "phase": "navigating",
        }
    )

    response = client.post(
        "/api/audio-command",
        data={"mock_transcript": transcript, "auto_confirm": "true"},
        files={"audio": ("sample.webm", b"fake-audio", "audio/webm")},
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["command"]["action"] == expected_action
    assert "hardware_confirmation" not in payload
    assert len(ros.calls) == 1
    assert ros.calls[0]["confirmation_count"] == 0
    assert ros.calls[0]["operator_authorization"] is None


def test_dialogue_candidate_survives_first_hardware_confirmation_and_two_clicks(
    hardware_gateway: tuple[ASGISyncClient, _CaptureRosClient],
) -> None:
    client, ros = hardware_gateway
    session_id = "p1-dialogue-two-clicks"
    expected = "robot, avanza 20 centimetros"
    preview = client.post(
        "/api/dialogue-turn",
        json={"text": expected, "session_id": session_id},
    )
    assert preview.status_code == 200, preview.text
    assert preview.json()["candidate_command_text"] == expected

    request = {
        "session_id": session_id,
        "expected_command_text": expected,
        "explicit_confirm": True,
        "source": "control_center_confirmed",
    }
    created_response = client.post(
        "/api/dialogue-execute",
        json=request,
        headers={"Origin": _CONTROL_ORIGIN},
    )
    assert created_response.status_code == 200, created_response.text
    created = created_response.json()
    challenge = created["execution"]["hardware_confirmation"]
    assert created["dialogue_handoff"]["candidate_consumed"] is False
    assert created["dialogue_state"]["last_candidate_command_text"] == expected
    assert challenge["confirmation_count"] == 0
    assert ros.calls == []

    headers = _browser_headers(
        _cookie_header(created_response),
        challenge["browser_request_token"],
    )
    confirmation_request = {
        **request,
        "hardware_challenge_id": challenge["challenge_id"],
        "hardware_confirm": True,
    }
    first_response = client.post(
        "/api/dialogue-execute",
        json=confirmation_request,
        headers=headers,
    )
    assert first_response.status_code == 200, first_response.text
    first = first_response.json()
    assert first["execution"]["hardware_confirmation"]["confirmation_count"] == 1
    assert first["dialogue_handoff"]["candidate_consumed"] is False
    assert first["dialogue_state"]["last_candidate_command_text"] == expected
    assert ros.calls == []

    second_response = client.post(
        "/api/dialogue-execute",
        json=confirmation_request,
        headers=headers,
    )
    assert second_response.status_code == 200, second_response.text
    second = second_response.json()
    assert second["execution"]["hardware_confirmation"]["authorized"] is True
    assert second["dialogue_handoff"]["candidate_consumed"] is True
    assert second["dialogue_state"]["last_candidate_command_text"] is None
    assert len(ros.calls) == 1
    assert ros.calls[0]["confirmation_count"] == 2
    assert ros.calls[0]["operator_authorization"] is not None


def test_dialogue_terminal_hardware_rejection_consumes_candidate(
    hardware_gateway: tuple[ASGISyncClient, _CaptureRosClient],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, ros = hardware_gateway
    session_id = "p1-dialogue-terminal-rejection"
    expected = "robot, avanza 20 centimetros"
    preview = client.post(
        "/api/dialogue-turn",
        json={"text": expected, "session_id": session_id},
    )
    assert preview.status_code == 200, preview.text

    request = {
        "session_id": session_id,
        "expected_command_text": expected,
        "explicit_confirm": True,
        "source": "control_center_confirmed",
    }
    created_response = client.post(
        "/api/dialogue-execute",
        json=request,
        headers={"Origin": _CONTROL_ORIGIN},
    )
    assert created_response.status_code == 200, created_response.text
    challenge = created_response.json()["execution"]["hardware_confirmation"]

    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_FULL_LAB")
    rejected_response = client.post(
        "/api/dialogue-execute",
        json={
            **request,
            "hardware_challenge_id": challenge["challenge_id"],
            "hardware_confirm": True,
        },
        headers=_browser_headers(
            _cookie_header(created_response),
            challenge["browser_request_token"],
        ),
    )

    assert rejected_response.status_code == 200, rejected_response.text
    rejected = rejected_response.json()
    assert rejected["execution"]["hardware_confirmation"]["status"] == "invalidated"
    assert rejected["dialogue_handoff"]["candidate_consumed"] is True
    assert rejected["dialogue_state"]["last_candidate_command_text"] is None
    assert ros.calls == []
