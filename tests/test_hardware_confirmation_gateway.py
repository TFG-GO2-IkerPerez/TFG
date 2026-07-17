from __future__ import annotations

import json
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

import pytest

pytest.importorskip("fastapi")

import voice_gateway.app as gateway_app  # noqa: E402
from go2_bridge.authority import AuthorityKey  # noqa: E402
from go2_bridge.operator_authorization import (  # noqa: E402
    OperatorAuthorizationSigner,
    OperatorAuthorizationVerifier,
)
from tests.asgi_client import ASGISyncClient  # noqa: E402
from voice_gateway.config import get_settings  # noqa: E402


_SESSION_SECRET = "session-secret-must-not-leave-the-server"
_OPERATOR_SECRET = "operator-secret-must-not-leave-the-server"
_AUTHORIZATION_SECRET = "signed-authorization-must-not-leave-the-server"


class _CaptureOnlyRosClient:
    """In-process stand-in: records gateway handoff and never talks to ROS."""

    instances: list["_CaptureOnlyRosClient"] = []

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
        text = str(kwargs["text"])
        return {
            "transcription": {
                "backend": "capture-only",
                "transcript": text,
                "language": self.language,
            },
            # Avoid making the fake itself leave a long-running action active.
            "command": {
                "action": "report_status",
                "target": "base",
                "parameters": {},
            },
            "outcome": {
                "accepted": True,
                "executed": True,
                "requires_confirmation": False,
                "message": "captured without ROS execution",
            },
        }


@pytest.fixture
def hardware_gateway(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[ASGISyncClient, _CaptureOnlyRosClient, AuthorityKey]:
    _CaptureOnlyRosClient.instances.clear()
    authority_key = AuthorityKey("gateway-test-key", "v1", b"g" * 32)
    now = datetime(2026, 7, 14, 10, 0, tzinfo=timezone.utc)
    signer = OperatorAuthorizationSigner(
        authority_key,
        utc_clock=lambda: now,
        token_factory=lambda: _AUTHORIZATION_SECRET,
    )

    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_MICRO_LAB")
    # This suite isolates the server-owned confirmation protocol. The production
    # default keeps scan-first enabled; discovery gating has its own integration
    # coverage and must not mask the confirmation assertions here.
    monkeypatch.setenv("TFG_SCAN_FIRST_REQUIRED", "0")
    # The ROS client is a capture-only fixture. Enable the synthetic micro-motion
    # path so this suite reaches the server-owned confirmation ledger.
    monkeypatch.setenv("TFG_GO2_REAL_MOTION_ENABLE", "1")
    monkeypatch.setattr(gateway_app, "RosOrchestratorClient", _CaptureOnlyRosClient)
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
        command_log_path=tmp_path / "command_log.jsonl",
        activity_root=tmp_path / "activity",
        diagnostics_root=tmp_path / "diagnostics",
    )
    client = ASGISyncClient(gateway_app.create_app(settings))
    confirmation = client.app.state.hardware_confirmation
    confirmation._session_token = _SESSION_SECRET
    confirmation._operator_token = _OPERATOR_SECRET
    return client, _CaptureOnlyRosClient.instances[-1], authority_key


def _hardware_request(
    *,
    challenge_id: str | None = None,
    confirm: bool = False,
    text: str = "robot, avanza 20 centimetros",
) -> dict[str, object]:
    return {
        "text": text,
        # These client-controlled fields must never bypass hardware confirmation.
        "auto_confirm": True,
        "confirmation_count": 999,
        "hardware_challenge_id": challenge_id,
        "hardware_confirm": confirm,
        "source": "hardware-confirmation-gateway-test",
    }


def _public_json(response) -> dict[str, object]:
    assert response.status_code == 200, response.text
    payload = response.json()
    assert isinstance(payload, dict)
    return payload


def _assert_no_private_material(payload: object) -> None:
    serialized = json.dumps(payload, sort_keys=True)
    for secret in (
        _SESSION_SECRET,
        _OPERATOR_SECRET,
        _AUTHORIZATION_SECRET,
        "gateway-test-key",
    ):
        assert secret not in serialized


def test_hardware_gateway_requires_server_owned_two_clicks_before_ros_dispatch(
    hardware_gateway: tuple[ASGISyncClient, _CaptureOnlyRosClient, AuthorityKey],
) -> None:
    client, ros, authority_key = hardware_gateway

    created = _public_json(client.post("/api/text-command", json=_hardware_request()))
    challenge = created["hardware_confirmation"]
    assert challenge["status"] == "pending"
    assert challenge["confirmation_count"] == 0
    assert created["outcome"]["executed"] is False
    assert ros.calls == []

    first = _public_json(
        client.post(
            "/api/text-command",
            json=_hardware_request(
                challenge_id=challenge["challenge_id"], confirm=True
            ),
        )
    )
    assert first["hardware_confirmation"]["status"] == "pending"
    assert first["hardware_confirmation"]["confirmation_count"] == 1
    assert first["outcome"]["executed"] is False
    assert ros.calls == []

    second = _public_json(
        client.post(
            "/api/text-command",
            json=_hardware_request(
                challenge_id=challenge["challenge_id"], confirm=True
            ),
        )
    )
    assert second["hardware_confirmation"]["status"] == "consumed"
    assert second["hardware_confirmation"]["confirmation_count"] == 2
    assert second["hardware_confirmation"]["authorized"] is True
    assert len(ros.calls) == 1

    dispatch = ros.calls[0]
    assert dispatch["confirmation_count"] == 2
    assert dispatch["auto_confirm"] is False
    authorization = dispatch["operator_authorization"]
    assert isinstance(authorization, dict)
    OperatorAuthorizationVerifier(
        authority_key,
        utc_clock=lambda: datetime(2026, 7, 14, 10, 0, tzinfo=timezone.utc),
    ).verify(
        authorization,
        command_id=str(dispatch["command_id"]),
        action="move_forward",
        target="base",
        parameters={"distance_m": 0.2},
        target_profile="HARDWARE_MICRO_LAB",
    )
    for payload in (created, first, second):
        _assert_no_private_material(payload)


def test_hardware_gateway_rejects_changed_command_profile_and_missing_challenge(
    hardware_gateway: tuple[ASGISyncClient, _CaptureOnlyRosClient, AuthorityKey],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, ros, _ = hardware_gateway

    created = _public_json(client.post("/api/text-command", json=_hardware_request()))
    challenge_id = created["hardware_confirmation"]["challenge_id"]
    changed_command = _public_json(
        client.post(
            "/api/text-command",
            json=_hardware_request(
                challenge_id=challenge_id,
                confirm=True,
                text="robot, gira izquierda 15 grados",
            ),
        )
    )
    assert changed_command["hardware_confirmation"]["status"] == "invalidated"
    assert changed_command["hardware_confirmation"]["authorized"] is False

    profile_challenge = _public_json(
        client.post("/api/text-command", json=_hardware_request())
    )["hardware_confirmation"]["challenge_id"]
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_FULL_LAB")
    changed_profile = _public_json(
        client.post(
            "/api/text-command",
            json=_hardware_request(challenge_id=profile_challenge, confirm=True),
        )
    )
    assert changed_profile["hardware_confirmation"]["status"] == "invalidated"
    assert changed_profile["hardware_confirmation"]["authorized"] is False

    missing = _public_json(
        client.post(
            "/api/text-command",
            json=_hardware_request(challenge_id="missing-challenge", confirm=True),
        )
    )
    assert missing["hardware_confirmation"]["status"] == "unknown"
    assert missing["hardware_confirmation"]["authorized"] is False
    assert ros.calls == []
    for payload in (created, changed_command, changed_profile, missing):
        _assert_no_private_material(payload)


def test_hardware_gateway_rejects_expired_challenge_without_dispatch(
    hardware_gateway: tuple[ASGISyncClient, _CaptureOnlyRosClient, AuthorityKey],
) -> None:
    client, ros, _ = hardware_gateway

    created = _public_json(client.post("/api/text-command", json=_hardware_request()))
    challenge_id = created["hardware_confirmation"]["challenge_id"]
    ledger = client.app.state.hardware_confirmation.ledger
    original_clock = ledger._clock
    ledger._clock = lambda: float(original_clock()) + 60.0

    expired = _public_json(
        client.post(
            "/api/text-command",
            json=_hardware_request(challenge_id=challenge_id, confirm=True),
        )
    )
    assert expired["hardware_confirmation"]["status"] == "expired"
    assert expired["hardware_confirmation"]["authorized"] is False
    assert ros.calls == []
    _assert_no_private_material(expired)


def test_emergency_stop_cancels_pending_hardware_challenge(
    hardware_gateway: tuple[ASGISyncClient, _CaptureOnlyRosClient, AuthorityKey],
) -> None:
    client, ros, _ = hardware_gateway

    created = _public_json(client.post("/api/text-command", json=_hardware_request()))
    challenge_id = created["hardware_confirmation"]["challenge_id"]
    ros.calls.clear()

    emergency = _public_json(client.post("/api/emergency-stop"))
    assert emergency["emergency_stop"]["kind"] == "hard_stop"
    assert ros.zero_twist_calls == 1
    assert len(ros.calls) == 1
    assert ros.calls[0].get("operator_authorization") is None

    canceled = _public_json(
        client.post(
            "/api/text-command",
            json=_hardware_request(challenge_id=challenge_id, confirm=True),
        )
    )
    assert canceled["hardware_confirmation"]["status"] == "canceled"
    assert canceled["hardware_confirmation"]["authorized"] is False
    assert len(ros.calls) == 1
    for payload in (created, emergency, canceled):
        _assert_no_private_material(payload)
