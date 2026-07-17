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


_ORIGIN = "http://127.0.0.1:8000"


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
        return {
            "transcription": {"backend": "test", "transcript": kwargs["text"]},
            "command": {"action": "report_status", "target": "base", "parameters": {}},
            "outcome": {
                "accepted": True,
                "executed": True,
                "requires_confirmation": False,
            },
        }


@pytest.fixture
def hardware_gateway(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[ASGISyncClient, _CaptureRosClient]:
    _CaptureRosClient.instances.clear()
    signer = OperatorAuthorizationSigner(
        AuthorityKey("session-test", "v1", b"s" * 32),
        utc_clock=lambda: datetime(2026, 7, 14, 10, 0, tzinfo=timezone.utc),
    )
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_MICRO_LAB")
    # Isolate browser/session confirmation from scan-first and physical-motion
    # readiness; this fixture never connects to a robot.
    monkeypatch.setenv("TFG_SCAN_FIRST_REQUIRED", "0")
    monkeypatch.setenv("TFG_GO2_REAL_MOTION_ENABLE", "1")
    monkeypatch.setattr(gateway_app, "RosOrchestratorClient", _CaptureRosClient)
    monkeypatch.setattr(
        gateway_app, "_load_operator_authorization_signer", lambda: (signer, None)
    )
    settings = replace(
        get_settings(),
        transcriber_backend="mock",
        use_ros_orchestrator=True,
        monitor_ros_perception=False,
        allowed_origins=(_ORIGIN,),
        command_log_path=tmp_path / "command_log.jsonl",
        activity_root=tmp_path / "activity",
        diagnostics_root=tmp_path / "diagnostics",
    )
    return (
        ASGISyncClient(gateway_app.create_app(settings), base_url=_ORIGIN),
        _CaptureRosClient.instances[-1],
    )


def _request(
    challenge_id: str | None = None, *, confirm: bool = False
) -> dict[str, object]:
    return {
        "text": "robot, avanza 20 centimetros",
        "source": "hardware-session-test",
        "hardware_challenge_id": challenge_id,
        "hardware_confirm": confirm,
        # Hardware authorization must not derive from either client field.
        "auto_confirm": True,
        "confirmation_count": 999,
    }


def _cookie_header(response) -> str:
    raw_cookie = response.headers.get("set-cookie", "")
    cookie = SimpleCookie()
    cookie.load(raw_cookie)
    morsel = cookie["tfg_hardware_session"]
    assert morsel["httponly"]
    assert morsel["samesite"].lower() == "strict"
    assert morsel["path"] == "/api"
    return f"tfg_hardware_session={morsel.value}"


def _payload(response) -> dict[str, object]:
    assert response.status_code == 200, response.text
    payload = response.json()
    assert isinstance(payload, dict)
    return payload


def _browser_headers(cookie: str, request_token: str) -> dict[str, str]:
    return {
        "Origin": _ORIGIN,
        "Cookie": cookie,
        "X-TFG-Hardware-Token": request_token,
    }


def test_hardware_confirmation_requires_browser_cookie_and_server_token(
    hardware_gateway: tuple[ASGISyncClient, _CaptureRosClient],
) -> None:
    client, ros = hardware_gateway
    created_response = client.post(
        "/api/text-command", json=_request(), headers={"Origin": _ORIGIN}
    )
    created = _payload(created_response)
    confirmation = created["hardware_confirmation"]
    assert confirmation["confirmation_count"] == 0
    assert created["outcome"]["executed"] is False
    assert ros.calls == []

    cookie = _cookie_header(created_response)
    request_token = confirmation["browser_request_token"]
    headers = _browser_headers(cookie, request_token)
    first = _payload(
        client.post(
            "/api/text-command",
            json=_request(confirmation["challenge_id"], confirm=True),
            headers=headers,
        )
    )
    assert first["hardware_confirmation"]["confirmation_count"] == 1
    assert first["outcome"]["executed"] is False
    assert ros.calls == []

    second = _payload(
        client.post(
            "/api/text-command",
            json=_request(confirmation["challenge_id"], confirm=True),
            headers=headers,
        )
    )
    assert second["hardware_confirmation"]["authorized"] is True
    assert second["outcome"]["executed"] is True
    assert len(ros.calls) == 1
    assert ros.calls[0]["confirmation_count"] == 2
    assert ros.calls[0]["auto_confirm"] is False


def test_hardware_confirmation_rejects_untrusted_origin_and_cross_session_replay(
    hardware_gateway: tuple[ASGISyncClient, _CaptureRosClient],
) -> None:
    client, ros = hardware_gateway
    rejected = client.post(
        "/api/text-command",
        json=_request(),
        headers={"Origin": "http://127.0.0.1:9999"},
    )
    assert rejected.status_code == 403
    assert rejected.json()["detail"]["code"] == "untrusted_hardware_origin"

    first_response = client.post(
        "/api/text-command", json=_request(), headers={"Origin": _ORIGIN}
    )
    first = _payload(first_response)
    first_confirmation = first["hardware_confirmation"]

    second_response = client.post(
        "/api/text-command", json=_request(), headers={"Origin": _ORIGIN}
    )
    second = _payload(second_response)
    second_confirmation = second["hardware_confirmation"]
    replay = _payload(
        client.post(
            "/api/text-command",
            json=_request(first_confirmation["challenge_id"], confirm=True),
            headers=_browser_headers(
                _cookie_header(second_response),
                second_confirmation["browser_request_token"],
            ),
        )
    )
    assert replay["hardware_confirmation"]["status"] == "identity_mismatch"
    assert replay["hardware_confirmation"]["authorized"] is False
    assert ros.calls == []
