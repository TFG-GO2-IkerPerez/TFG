from __future__ import annotations

import math

import pytest

from go2_bridge.envelope_translator import VendorCommand
from go2_bridge.sdk2_publisher import (
    Sdk2BridgePublisher,
    Sdk2ConnectionConfig,
    validate_sdk2_command,
)


class FakeSportClient:
    def __init__(self) -> None:
        self.calls: list[tuple[object, ...]] = []

    def SetTimeout(self, timeout: float) -> None:
        self.calls.append(("SetTimeout", timeout))

    def Init(self) -> None:
        self.calls.append(("Init",))

    def Move(self, vx: float, vy: float, vyaw: float) -> int:
        self.calls.append(("Move", vx, vy, vyaw))
        return 0

    def StopMove(self) -> int:
        self.calls.append(("StopMove",))
        return 0

    def Damp(self) -> int:
        self.calls.append(("Damp",))
        return 0

    def BalanceStand(self) -> int:
        self.calls.append(("BalanceStand",))
        return 0

    def StandUp(self) -> int:
        self.calls.append(("StandUp",))
        return 0

    def StandDown(self) -> int:
        self.calls.append(("StandDown",))
        return 0

    def RecoveryStand(self) -> int:
        self.calls.append(("RecoveryStand",))
        return 0


def _command(
    api_name: str,
    api_id: int,
    *,
    is_stop: bool = False,
    parameters: dict[str, object] | None = None,
) -> VendorCommand:
    return VendorCommand(
        transport="sport_api",
        topic="rt/api/sport/request",
        api_name=api_name,
        api_id=api_id,
        is_stop=is_stop,
        parameters=parameters or {},
    )


def _move(**parameters: object) -> VendorCommand:
    resolved = parameters or {"vx": 0.1, "vy": 0.0, "vyaw": 0.0}
    resolved["bounded"] = True
    return _command(
        "Move",
        1008,
        parameters=resolved,
    )


def _stop() -> VendorCommand:
    return _command("StopMove", 1003, is_stop=True)


def test_connect_uses_explicit_domain_interface_and_initializes_client() -> None:
    initialized: list[tuple[int, str]] = []
    client = FakeSportClient()
    stop_client = FakeSportClient()
    clients = iter((client, stop_client))

    publisher = Sdk2BridgePublisher.connect(
        config=Sdk2ConnectionConfig(domain_id=7, interface="enp2s0", timeout_s=1.5),
        armed=True,
        channel_initializer=lambda domain, interface: initialized.append(
            (domain, interface)
        ),
        client_factory=lambda: next(clients),
    )

    assert initialized == [(7, "enp2s0")]
    assert client.calls == [("SetTimeout", 1.5), ("Init",)]
    assert stop_client.calls == [("SetTimeout", 0.5), ("Init",)]
    assert publisher.status()["connected"] is None
    assert publisher.status()["robot_state_confirmed"] is False


def test_connect_unarmed_never_initializes_channel_or_client() -> None:
    initialized: list[tuple[int, str]] = []
    with pytest.raises(RuntimeError, match="ARMED=1"):
        Sdk2BridgePublisher.connect(
            config=Sdk2ConnectionConfig(domain_id=0, interface="eth0"),
            armed=False,
            channel_initializer=lambda domain, interface: initialized.append(
                (domain, interface)
            ),
            client_factory=FakeSportClient,
        )
    assert initialized == []


def test_unarmed_injected_client_rejects_move_but_keeps_stop_callable() -> None:
    client = FakeSportClient()
    publisher = Sdk2BridgePublisher(client=client, armed=False)

    with pytest.raises(RuntimeError, match="not armed"):
        publisher.publish(_move())
    publisher.publish(_stop())

    assert client.calls == [("StopMove",)]


def test_armed_client_maps_only_initial_move_and_stop_subset() -> None:
    client = FakeSportClient()
    publisher = Sdk2BridgePublisher(client=client, armed=True)

    publisher.publish(_move(vx=0.12, vy=-0.03, vyaw=0.2))
    for api_name, api_id in (
        ("Damp", 1001),
        ("BalanceStand", 1002),
        ("StandUp", 1004),
        ("StandDown", 1005),
        ("RecoveryStand", 1006),
    ):
        with pytest.raises(ValueError, match="active physical profile"):
            publisher.publish(_command(api_name, api_id))

    assert client.calls == [("Move", 0.12, -0.03, 0.2)]


def test_explicit_empty_allowlist_is_deny_all() -> None:
    client = FakeSportClient()
    publisher = Sdk2BridgePublisher(client=client, armed=True, allowed_apis=set())

    with pytest.raises(ValueError, match="active physical profile"):
        publisher.publish(_move())
    with pytest.raises(ValueError, match="active physical profile"):
        publisher.publish(_stop())

    assert client.calls == []


@pytest.mark.parametrize(
    "command, match",
    [
        (_command("Sit", 1009), "reviewed allowlist"),
        (_command("FrontFlip", 1030), "hard-blocked"),
        (_command("Move", 1003), "requires api_id=1008"),
        (_command("Move", 1008, is_stop=True), "identity is inconsistent"),
        (_move(vx=math.nan, vy=0.0, vyaw=0.0), "finite"),
        (_move(vx=1.1, vy=0.0, vyaw=0.0), "linear velocity ceiling"),
        (_move(vx=0.0, vy=0.0, vyaw=1.6), "angular velocity ceiling"),
    ],
)
def test_validation_hard_blocks_unknown_inconsistent_and_unbounded_commands(
    command: VendorCommand, match: str
) -> None:
    with pytest.raises(ValueError, match=match):
        validate_sdk2_command(command)


def test_nonzero_sdk_return_code_is_reported() -> None:
    client = FakeSportClient()
    client.StopMove = lambda: 23  # type: ignore[method-assign]
    publisher = Sdk2BridgePublisher(client=client, armed=True)

    with pytest.raises(RuntimeError, match="code 23"):
        publisher.publish(_stop())
