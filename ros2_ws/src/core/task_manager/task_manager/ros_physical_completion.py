from __future__ import annotations

from collections.abc import Mapping
import json
import threading
from typing import Any

GO2_BRIDGE_STATUS_TOPIC = "/tfg/go2/command_bridge/status"
PHYSICAL_TERMINAL_STATUS_SCHEMA = "tfg.go2.command_bridge.status.v1"
PHYSICAL_TERMINAL_STATUS_SCHEMAS = frozenset({PHYSICAL_TERMINAL_STATUS_SCHEMA})
PHYSICAL_COMPLETION_STATES = (
    "accepted",
    "dispatching",
    "executing",
    "completed",
    "failed",
    "canceled",
)
PHYSICAL_TERMINAL_STATES = frozenset({"completed", "failed", "canceled"})
MAX_PHYSICAL_STATUS_BYTES = 64 * 1024


def load_physical_completion_authority_verifier(
    environment: Mapping[str, str] | None = None,
) -> tuple[object | None, str | None]:
    """Load the bridge-evidence verifier from the existing private keyring."""

    try:
        from go2_bridge.authority import (
            PhysicalCompletionAuthorityVerifier,
            load_authority_keyring_from_env,
        )

        keys = load_authority_keyring_from_env(environment, required=True)
        return PhysicalCompletionAuthorityVerifier(keys), None
    except (ImportError, ValueError) as exc:
        return None, str(exc)


def _reject_duplicate_json_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    payload: dict[str, object] = {}
    for key, value in pairs:
        if key in payload:
            raise ValueError("duplicate JSON key")
        payload[key] = value
    return payload


def _reject_json_constant(value: str) -> object:
    raise ValueError(f"invalid JSON constant: {value}")


def _decode_status_payload(raw: object) -> dict[str, object] | None:
    try:
        raw_bytes = raw if isinstance(raw, bytes) else str(raw or "").encode("utf-8")
    except UnicodeError:
        return None
    if not raw_bytes or len(raw_bytes) > MAX_PHYSICAL_STATUS_BYTES:
        return None
    try:
        payload = json.loads(
            raw_bytes,
            object_pairs_hook=_reject_duplicate_json_keys,
            parse_constant=_reject_json_constant,
        )
    except (ValueError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def canonical_physical_state(payload: dict[str, object]) -> str | None:
    schema = str(payload.get("schema") or "")
    if schema in PHYSICAL_TERMINAL_STATUS_SCHEMAS:
        raw_state = str(payload.get("state") or "").strip().lower()
        if raw_state in {"accepted", "dispatching", "executing"}:
            return raw_state
        if raw_state == "queued":
            return "accepted"
        if raw_state in {
            "step_executed",
            "dispatched_unconfirmed",
            "priority_stop_executing",
            "priority_stop_dispatched",
        }:
            return "executing"
        if raw_state == "completed":
            return "completed"
        if raw_state in {"execution_error", "failed"}:
            return "failed"
        if raw_state in {"canceled", "canceled_by_stop", "interrupted_by_stop"}:
            return "canceled"
    return None


class RosPhysicalCompletionProvider:
    """Read-only ROS completion provider with an isolated ROS context."""

    def __init__(self, authority_verifier: object | None = None) -> None:
        self._lock = threading.RLock()
        self._states: dict[str, dict[str, object]] = {}
        self._highest_sequences: dict[str, int] = {}
        self._authority_verifier = authority_verifier
        self._ready = threading.Event()
        self._stop = threading.Event()
        self._started = False
        self._thread: threading.Thread | None = None
        self.error: str | None = None
        if self._authority_verifier is None:
            self._authority_verifier, self.error = (
                load_physical_completion_authority_verifier()
            )

    def start(self) -> None:
        with self._lock:
            if self._started:
                return
            self._started = True
        self._thread = threading.Thread(
            target=self._run,
            name="task-manager-physical-completion-monitor",
            daemon=True,
        )
        self._thread.start()

    def wait_ready(self, timeout_s: float) -> bool:
        if self._authority_verifier is None:
            self._ready.set()
            return False
        self.start()
        return self._ready.wait(timeout=max(0.0, timeout_s)) and self.error is None

    def command_snapshot(self, command_id: str) -> dict[str, object] | None:
        with self._lock:
            payload = self._states.get(str(command_id))
            return dict(payload) if payload is not None else None

    def reset_command(self, command_id: str) -> dict[str, object] | None:
        with self._lock:
            payload = self._states.pop(str(command_id), None)
            return dict(payload) if payload is not None else None

    def close(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=2.0)

    def _handle_message(self, message: object) -> None:
        payload = _decode_status_payload(getattr(message, "data", ""))
        if payload is None:
            return
        command_id = str(payload.get("command_id") or "").strip()
        incoming_state = canonical_physical_state(payload)
        if not command_id or incoming_state is None:
            return
        if incoming_state in PHYSICAL_TERMINAL_STATES:
            verifier = self._authority_verifier
            if verifier is None:
                return
            try:
                if payload.get("is_stop") is True:
                    return
                identity = verifier.verify(payload)
                if not isinstance(identity, Mapping):
                    return
                producer_id = str(identity.get("producer_id") or "").strip()
                sequence = identity.get("sequence")
                if (
                    not producer_id
                    or isinstance(sequence, bool)
                    or not isinstance(sequence, int)
                    or sequence < 1
                    or identity.get("command_id") != command_id
                    or identity.get("state") != str(payload.get("state") or "")
                ):
                    return
            except Exception:
                return
            with self._lock:
                if sequence <= self._highest_sequences.get(producer_id, 0):
                    return
                self._highest_sequences[producer_id] = sequence
        with self._lock:
            current = self._states.get(command_id)
            current_state = (
                canonical_physical_state(current) if current is not None else None
            )
            if current_state in PHYSICAL_TERMINAL_STATES:
                return
            self._states[command_id] = dict(payload)

    def _run(self) -> None:
        context: Any | None = None
        node: Any | None = None
        executor: Any | None = None
        try:
            import rclpy  # type: ignore
            from rclpy.executors import SingleThreadedExecutor  # type: ignore
            from std_msgs.msg import String  # type: ignore

            context = rclpy.Context()
            rclpy.init(context=context)
            node = rclpy.create_node(
                "task_manager_physical_completion_monitor", context=context
            )
            executor = SingleThreadedExecutor(context=context)
            executor.add_node(node)
            node.create_subscription(
                String, GO2_BRIDGE_STATUS_TOPIC, self._handle_message, 50
            )
            self._ready.set()
            while context.ok() and not self._stop.is_set():
                executor.spin_once(timeout_sec=0.2)
        except Exception as exc:  # pragma: no cover - requires ROS runtime
            self.error = f"physical completion monitor unavailable: {exc}"
            self._ready.set()
        finally:  # pragma: no cover - process-lifetime monitor in ROS runtime
            try:
                if executor is not None and node is not None:
                    executor.remove_node(node)
                if node is not None:
                    node.destroy_node()
                if context is not None and context.ok():
                    rclpy.shutdown(context=context)
            except Exception:
                pass
