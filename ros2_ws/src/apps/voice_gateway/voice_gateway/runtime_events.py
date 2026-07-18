from __future__ import annotations

import json
import os
import threading
import time
from collections import deque
from datetime import datetime, timezone
from typing import Any, Callable

ACTION_STATE_TOPIC = "/tfg/hri/action_state"
SIM_STATUS_TOPIC = "/tfg/sim_demo/status"
BUSY_PHASES = {
    "accepted",
    "dispatching",
    "observing",
    "navigating",
    "dwell",
    "preempting",
}
INTERACTION_PHASE_ORDER = (
    "interacting",
    "reaching",
    "pushing",
    "pressing",
    "releasing_button",
    "closing_gripper",
    "lifting",
    "holding",
    "lowering",
    "opening_gripper",
    "retracting",
)
INTERACTION_PHASES = set(INTERACTION_PHASE_ORDER)
ACTIVE_PHASES = BUSY_PHASES | INTERACTION_PHASES
TERMINAL_PHASES = {
    "completed",
    "failed",
    "blocked",
    "canceled",
    "emergency_stopped",
    "awaiting_choice",
}
KNOWN_PHASES = ACTIVE_PHASES | TERMINAL_PHASES | {"idle"}
UNCORRELATED_ID_TOKENS = {"", "none", "null", "unknown", "n/a"}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _parsed_utc_timestamp(value: object) -> datetime | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _timestamp_order(incoming: object, current: object) -> int:
    incoming_parsed = _parsed_utc_timestamp(incoming)
    current_parsed = _parsed_utc_timestamp(current)
    if incoming_parsed is not None and current_parsed is not None:
        return (incoming_parsed > current_parsed) - (incoming_parsed < current_parsed)
    incoming_raw = str(incoming or "")
    current_raw = str(current or "")
    return (incoming_raw > current_raw) - (incoming_raw < current_raw)


def _correlation_parts(state: dict[str, Any]) -> tuple[str, str]:
    action_id = str(state.get("action_id") or "").strip()
    command_id = str(state.get("command_id") or "").strip()
    return (
        "" if action_id.lower() in UNCORRELATED_ID_TOKENS else action_id,
        "" if command_id.lower() in UNCORRELATED_ID_TOKENS else command_id,
    )


def _has_correlation_id(state: dict[str, Any]) -> bool:
    return any(_correlation_parts(state))


def _is_hardware_target_mode(target_mode: str) -> bool:
    normalized = str(target_mode or "").strip().upper()
    return normalized == "HARDWARE" or normalized.startswith("HARDWARE_")


def _correlation_relation(incoming: dict[str, Any], current: dict[str, Any]) -> str:
    incoming_action, incoming_command = _correlation_parts(incoming)
    current_action, current_command = _correlation_parts(current)
    if incoming_action and current_action and incoming_action != current_action:
        return "different"
    if incoming_command and current_command and incoming_command != current_command:
        return "different"
    if (incoming_action and incoming_action == current_action) or (
        incoming_command and incoming_command == current_command
    ):
        return "same"
    return "unknown"


def _same_state_from_duplicate_source(
    incoming: dict[str, Any], current: dict[str, Any]
) -> bool:
    incoming_logical = {
        key: value for key, value in incoming.items() if key != "source"
    }
    current_logical = {key: value for key, value in current.items() if key != "source"}
    return incoming_logical == current_logical


_BUSY_PHASE_ORDER = {
    "accepted": 0,
    "dispatching": 1,
    "observing": 2,
    "navigating": 3,
    "dwell": 4,
    "preempting": 5,
}
_ACTIVE_PHASE_ORDER = {
    **_BUSY_PHASE_ORDER,
    **{phase: index for index, phase in enumerate(INTERACTION_PHASE_ORDER, start=6)},
}


def _reject_correlated_regression(
    incoming: dict[str, Any], current: dict[str, Any], *, timestamp_order: int
) -> bool:
    current_phase = str(current.get("phase") or "")
    incoming_phase = str(incoming.get("phase") or "")
    current_ids = _correlation_parts(current)
    relation = _correlation_relation(incoming, current)

    if (
        current_phase in ACTIVE_PHASES
        and any(current_ids)
        and incoming_phase not in ACTIVE_PHASES
        and relation != "same"
    ):
        # An uncorrelated terminal/idle event cannot release an identified action.
        return True

    if relation != "same":
        return False
    if (
        current_phase == "preempting"
        and incoming_phase in ACTIVE_PHASES
        and incoming_phase != "preempting"
    ):
        return True
    if timestamp_order != 0:
        return False
    if current_phase in TERMINAL_PHASES and incoming_phase in ACTIVE_PHASES:
        return True
    if current_phase in ACTIVE_PHASES and incoming_phase in ACTIVE_PHASES:
        return _ACTIVE_PHASE_ORDER.get(incoming_phase, -1) < _ACTIVE_PHASE_ORDER.get(
            current_phase, -1
        )
    return False


def default_action_state() -> dict[str, Any]:
    now = utc_now_iso()
    return {
        "schema": "tfg.hri.action_state.v1",
        "action_id": "none",
        "action": "none",
        "target": "system",
        "phase": "idle",
        "message": "No tengo ninguna tarea activa.",
        "public_message": "No tengo ninguna tarea activa. Dime que quieres hacer.",
        "goal_label": None,
        "nav2_status": None,
        "started_at": now,
        "updated_at": now,
        "can_accept_normal_command": True,
        "allowed_priority_commands": [
            "report_status",
            "stop",
            "emergency_stop",
            "emergency_abort_to_safe_zone",
            "cancel",
            "interrupt",
        ],
        "suggested_next_actions": ["ask_goal", "report_status"],
        "source": "gateway_fallback",
        "available": False,
    }


def normalize_runtime_state(payload: dict[str, Any]) -> dict[str, Any]:
    now = utc_now_iso()
    phase = str(payload.get("phase") or "idle").strip().lower()
    can_accept = bool(payload.get("can_accept_normal_command", True))
    if (
        phase in ACTIVE_PHASES
        or phase == "emergency_stopped"
        or phase not in KNOWN_PHASES
    ):
        can_accept = False
    normalized = {
        **default_action_state(),
        **payload,
        "phase": phase,
        "public_message": str(payload.get("public_message") or ""),
        "updated_at": str(payload.get("updated_at") or now),
        "started_at": str(
            payload.get("started_at") or payload.get("updated_at") or now
        ),
        "can_accept_normal_command": can_accept,
        "allowed_priority_commands": list(
            payload.get("allowed_priority_commands")
            or default_action_state()["allowed_priority_commands"]
        ),
        "suggested_next_actions": list(
            payload.get("suggested_next_actions")
            or default_action_state()["suggested_next_actions"]
        ),
        "available": True,
        "source": str(payload.get("source") or "ros_topic"),
    }
    return normalized


class RuntimeActionStateStore:
    def __init__(
        self,
        max_events: int = 300,
        on_event=None,
        public_response_builder: Callable[[dict[str, Any]], str] | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._state = default_action_state()
        self._events: deque[dict[str, Any]] = deque(maxlen=max_events)
        self._counter = 0
        self._on_event = on_event
        self._public_response_builder = public_response_builder

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._state)

    def update(self, payload: dict[str, Any]) -> dict[str, Any] | None:
        state = normalize_runtime_state(payload)
        if self._public_response_builder is not None:
            try:
                spoken_response = self._public_response_builder(dict(state)).strip()
            except Exception:
                # Dialogue formatting must never interrupt runtime truth ingestion.
                spoken_response = ""
            if spoken_response:
                state["spoken_response"] = spoken_response
        if state["phase"] in TERMINAL_PHASES and not _has_correlation_id(state):
            return None
        with self._lock:
            # Guard de frescura: el action_state embebido en el status (1 Hz)
            # puede llegar DESPUES de un evento directo mas nuevo llevando una
            # fase antigua (p.ej. dispatching tras completed). Un estado con
            # updated_at anterior al actual nunca debe pisar al vigente.
            current_updated = str(self._state.get("updated_at") or "")
            incoming_updated = str(state.get("updated_at") or "")
            if self._state.get("available") and current_updated and incoming_updated:
                timestamp_order = _timestamp_order(incoming_updated, current_updated)
                if timestamp_order < 0:
                    return None
                if _reject_correlated_regression(
                    state, self._state, timestamp_order=timestamp_order
                ):
                    return None
                if timestamp_order == 0 and _same_state_from_duplicate_source(
                    state, self._state
                ):
                    return None
            self._counter += 1
            event = {
                "id": self._counter,
                "time": utc_now_iso(),
                "type": "action_state",
                "state": state,
            }
            self._state = state
            self._events.append(event)
        if self._on_event is not None:
            try:
                self._on_event(dict(state))
            except Exception:  # pragma: no cover - el ledger nunca tumba el stream.
                pass
        return dict(event)

    def events_after(self, last_id: int = 0) -> list[dict[str, Any]]:
        with self._lock:
            return [
                dict(event) for event in self._events if int(event["id"]) > int(last_id)
            ]


class RuntimeActionStateMonitor:
    def __init__(
        self,
        store: RuntimeActionStateStore,
        *,
        topic: str = ACTION_STATE_TOPIC,
        status_topic: str = SIM_STATUS_TOPIC,
        target_mode: str | None = None,
    ) -> None:
        self.store = store
        self.topic = topic
        self.status_topic = status_topic
        self.target_mode = (
            str(
                target_mode
                if target_mode is not None
                else os.getenv("TFG_TARGET_MODE", "SIMULATION")
            )
            .strip()
            .upper()
            or "SIMULATION"
        )
        self.accepts_sim_status = not _is_hardware_target_mode(self.target_mode)
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._node: Any | None = None
        self._init_here = False
        self.available = False
        self.error: str | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(
            target=self._run, name="runtime-action-state-monitor", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=4.0)

    def _run(self) -> None:
        try:
            import rclpy  # type: ignore  # noqa: F401
        except Exception as exc:  # pragma: no cover - depends on ROS env.
            self.error = f"ROS no disponible para action_state: {exc}"
            return
        # El monitor vive en su propio contexto rclpy: asi ningun otro uso de
        # rclpy en el proceso (p.ej. el cliente del servicio HRI, que crea y
        # destruye nodos por peticion) puede corromper su wait set ni tirarlo.
        while not self._stop.is_set():
            try:
                self._spin_session()
            except Exception as exc:  # pragma: no cover - depends on DDS runtime.
                self.error = f"Monitor action_state detenido: {exc}"
                self.available = False
            if self._stop.is_set():
                return
            # Reinicio automatico tras un fallo de sesion DDS.
            time.sleep(2.0)

    def _spin_session(self) -> None:
        import rclpy  # type: ignore
        from rclpy.executors import SingleThreadedExecutor  # type: ignore
        from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy  # type: ignore
        from std_msgs.msg import String  # type: ignore

        context = rclpy.Context()
        rclpy.init(context=context)
        node = None
        executor = None
        try:
            node = rclpy.create_node(
                "voice_gateway_action_state_monitor", context=context
            )
            self._node = node
            executor = SingleThreadedExecutor(context=context)
            executor.add_node(node)
            qos = QoSProfile(depth=1)
            qos.reliability = ReliabilityPolicy.RELIABLE
            qos.durability = DurabilityPolicy.TRANSIENT_LOCAL
            self._register_subscriptions(node, String, qos)
            self.available = True
            self.error = None
            while not self._stop.is_set():
                executor.spin_once(timeout_sec=0.2)
        finally:
            self.available = False
            try:
                if executor is not None and node is not None:
                    executor.remove_node(node)
                if node is not None:
                    node.destroy_node()
            except Exception:
                pass
            self._node = None
            try:
                if context.ok():
                    rclpy.shutdown(context=context)
            except Exception:
                pass

    def _register_subscriptions(self, node: Any, message_type: Any, qos: Any) -> None:
        node.create_subscription(message_type, self.topic, self._handle_action_msg, qos)
        if self.accepts_sim_status:
            node.create_subscription(
                message_type, self.status_topic, self._handle_status_msg, qos
            )

    def _handle_action_msg(self, msg: Any) -> None:
        try:
            payload = json.loads(str(msg.data or "{}"))
        except json.JSONDecodeError:
            return
        if isinstance(payload, dict):
            self.store.update(payload)

    def _handle_status_msg(self, msg: Any) -> None:
        if not self.accepts_sim_status:
            return
        try:
            payload = json.loads(str(msg.data or "{}"))
        except json.JSONDecodeError:
            return
        if not isinstance(payload, dict):
            return
        action_state = payload.get("action_state")
        if isinstance(action_state, dict):
            state = dict(action_state)
            state.setdefault("source", "sim_status.action_state")
            self.store.update(state)
