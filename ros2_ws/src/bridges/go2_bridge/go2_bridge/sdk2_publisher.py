"""Closed-set Unitree SDK2 publisher for the audited Go2 command envelope."""

from __future__ import annotations

from dataclasses import dataclass
import math
import threading
from typing import Callable, Protocol

from go2_bridge.envelope_translator import (
    BRIDGE_MAX_ANGULAR_RADPS,
    BRIDGE_MAX_LINEAR_MPS,
    HARD_BLOCKED_API,
    AbstractBridgePublisher,
    VendorCommand,
)


SDK2_API_IDS = {
    "Damp": 1001,
    "BalanceStand": 1002,
    "StopMove": 1003,
    "StandUp": 1004,
    "StandDown": 1005,
    "RecoveryStand": 1006,
    "Move": 1008,
}
INITIAL_PHYSICAL_APIS = frozenset({"StopMove", "Move"})


class SportClientLike(Protocol):
    def SetTimeout(self, timeout: float) -> None: ...

    def Init(self) -> None: ...

    def StopMove(self) -> int | None: ...

    def Move(self, vx: float, vy: float, vyaw: float) -> int | None: ...


@dataclass(frozen=True)
class Sdk2ConnectionConfig:
    domain_id: int
    interface: str
    timeout_s: float = 2.0

    def __post_init__(self) -> None:
        if self.domain_id < 0:
            raise ValueError("SDK2 domain_id must be non-negative.")
        if not self.interface.strip():
            raise ValueError("SDK2 network interface must be explicit and non-empty.")
        if not 0.1 <= self.timeout_s <= 5.0:
            raise ValueError("SDK2 timeout must be between 0.1 and 5.0 seconds.")


def _number(parameters: dict[str, object], key: str) -> float:
    value = parameters.get(key, 0.0)
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise ValueError(f"Move parameter {key} must be a finite number.")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"Move parameter {key} must be finite.")
    return result


def validate_sdk2_command(
    command: VendorCommand,
    *,
    allowed_apis: frozenset[str] | set[str] | None = None,
) -> None:
    """Revalidate the exact SDK2 subset independently of the envelope parser."""

    if command.transport != "sport_api":
        raise ValueError("SDK2 bridge only supports Sport API commands.")
    api_name = command.api_name or ""
    if api_name in HARD_BLOCKED_API:
        raise ValueError(f"SDK2 command {api_name} is hard-blocked.")
    expected_api_id = SDK2_API_IDS.get(api_name)
    if expected_api_id is None:
        raise ValueError(f"SDK2 command {api_name!r} is not in the reviewed allowlist.")
    allowed = set(INITIAL_PHYSICAL_APIS if allowed_apis is None else allowed_apis)
    if api_name not in allowed:
        raise ValueError(
            f"SDK2 command {api_name!r} is not enabled for the active physical profile."
        )
    if command.api_id != expected_api_id:
        raise ValueError(
            f"SDK2 command {api_name} requires api_id={expected_api_id}, "
            f"not {command.api_id!r}."
        )
    if command.is_stop != (api_name == "StopMove"):
        raise ValueError("SDK2 StopMove/is_stop identity is inconsistent.")

    if api_name == "Move":
        if command.parameters.get("bounded") is not True:
            raise ValueError("SDK2 Move must be an executor-bounded step.")
        vx = _number(command.parameters, "vx")
        vy = _number(command.parameters, "vy")
        vyaw = _number(command.parameters, "vyaw")
        if abs(vx) > BRIDGE_MAX_LINEAR_MPS or abs(vy) > BRIDGE_MAX_LINEAR_MPS:
            raise ValueError("SDK2 Move exceeds the bridge linear velocity ceiling.")
        if abs(vyaw) > BRIDGE_MAX_ANGULAR_RADPS:
            raise ValueError("SDK2 Move exceeds the bridge angular velocity ceiling.")
    elif command.parameters:
        raise ValueError(f"SDK2 posture command {api_name} must not have parameters.")


class Sdk2BridgePublisher(AbstractBridgePublisher):
    """Publish the reviewed subset through ``unitree_sdk2py.SportClient``.

    Imports and channel initialization happen only in ``connect``. Tests inject a
    fake client and never import SDK2 or open a robot-facing channel.
    """

    def __init__(
        self,
        *,
        client: SportClientLike,
        armed: bool,
        stop_client: SportClientLike | None = None,
        allowed_apis: frozenset[str] | set[str] | None = None,
    ) -> None:
        self._client = client
        self._stop_client = stop_client or client
        self.armed = bool(armed)
        self.allowed_apis = frozenset(
            INITIAL_PHYSICAL_APIS if allowed_apis is None else allowed_apis
        )
        self._stop_lock = threading.Lock()
        self.sent_count = 0

    @classmethod
    def connect(
        cls,
        *,
        config: Sdk2ConnectionConfig,
        armed: bool,
        allowed_apis: frozenset[str] | set[str] | None = None,
        channel_initializer: Callable[[int, str], None] | None = None,
        client_factory: Callable[[], SportClientLike] | None = None,
    ) -> "Sdk2BridgePublisher":
        if not armed:
            raise RuntimeError(
                "SDK2 backend will not initialize unless TFG_GO2_BRIDGE_ARMED=1."
            )
        if channel_initializer is None or client_factory is None:
            from unitree_sdk2py.core.channel import ChannelFactoryInitialize
            from unitree_sdk2py.go2.sport.sport_client import SportClient

            channel_initializer = channel_initializer or ChannelFactoryInitialize
            client_factory = client_factory or SportClient

        channel_initializer(config.domain_id, config.interface)
        client = client_factory()
        client.SetTimeout(config.timeout_s)
        client.Init()
        stop_client = client_factory()
        stop_client.SetTimeout(min(config.timeout_s, 0.5))
        stop_client.Init()
        return cls(
            client=client,
            stop_client=stop_client,
            armed=True,
            allowed_apis=allowed_apis,
        )

    def publish(self, vendor_command: VendorCommand) -> None:
        validate_sdk2_command(vendor_command, allowed_apis=self.allowed_apis)
        api_name = vendor_command.api_name or ""
        if api_name != "StopMove" and not self.armed:
            raise RuntimeError("SDK2 bridge is not armed; movement/posture rejected.")

        if api_name == "Move":
            result = self._client.Move(
                _number(vendor_command.parameters, "vx"),
                _number(vendor_command.parameters, "vy"),
                _number(vendor_command.parameters, "vyaw"),
            )
        else:
            method = getattr(self._client, api_name, None)
            if method is None or not callable(method):
                raise RuntimeError(
                    f"SDK2 SportClient has no callable {api_name} method."
                )
            result = method()

        if result not in (None, 0):
            raise RuntimeError(f"SDK2 {api_name} failed with code {result!r}.")
        self.sent_count += 1

    def publish_priority_stop(self, vendor_command: VendorCommand) -> None:
        validate_sdk2_command(vendor_command, allowed_apis=self.allowed_apis)
        if not vendor_command.is_stop:
            raise ValueError("Priority channel only accepts StopMove.")
        with self._stop_lock:
            result = self._stop_client.StopMove()
        if result not in (None, 0):
            raise RuntimeError(f"SDK2 StopMove failed with code {result!r}.")
        self.sent_count += 1

    def status(self) -> dict[str, object]:
        return {
            "backend": "sdk2",
            "armed": self.armed,
            "transport_initialized": True,
            "robot_state_confirmed": False,
            "connected": None,
            "sent_count": self.sent_count,
            "stop_bypasses_armed": True,
            "allowed_apis": sorted(self.allowed_apis),
        }
