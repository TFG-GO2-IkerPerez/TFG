from __future__ import annotations

import json
import threading
import time
from collections import deque
from datetime import datetime, timezone
from typing import Any

ACTION_STATE_TOPIC = "/tfg/hri/action_state"
SIM_STATUS_TOPIC = "/tfg/sim_demo/status"
BUSY_PHASES = {"accepted", "dispatching", "navigating", "dwell", "preempting"}
TERMINAL_PHASES = {
    "completed",
    "failed",
    "blocked",
    "canceled",
    "emergency_stopped",
    "awaiting_choice",
}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def default_action_state() -> dict[str, Any]:
    now = utc_now_iso()
    return {
        "schema": "tfg.hri.action_state.v1",
        "action_id": "none",
        "action": "none",
        "target": "system",
        "phase": "idle",
        "message": "Runtime HRI sin accion activa.",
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
    can_accept = bool(
        payload.get("can_accept_normal_command", phase not in BUSY_PHASES)
    )
    if phase == "emergency_stopped":
        can_accept = False
    normalized = {
        **default_action_state(),
        **payload,
        "phase": phase,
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
    def __init__(self, max_events: int = 300, on_event=None) -> None:
        self._lock = threading.RLock()
        self._state = default_action_state()
        self._events: deque[dict[str, Any]] = deque(maxlen=max_events)
        self._counter = 0
        self._on_event = on_event

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._state)

    def update(self, payload: dict[str, Any]) -> dict[str, Any] | None:
        state = normalize_runtime_state(payload)
        with self._lock:
            # Guard de frescura: el action_state embebido en el status (1 Hz)
            # puede llegar DESPUES de un evento directo mas nuevo llevando una
            # fase antigua (p.ej. dispatching tras completed). Un estado con
            # updated_at anterior al actual nunca debe pisar al vigente.
            current_updated = str(self._state.get("updated_at") or "")
            incoming_updated = str(state.get("updated_at") or "")
            if (
                self._state.get("available")
                and current_updated
                and incoming_updated
                and incoming_updated < current_updated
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
    ) -> None:
        self.store = store
        self.topic = topic
        self.status_topic = status_topic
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
            node.create_subscription(String, self.topic, self._handle_action_msg, qos)
            node.create_subscription(
                String, self.status_topic, self._handle_status_msg, qos
            )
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

    def _handle_action_msg(self, msg: Any) -> None:
        try:
            payload = json.loads(str(msg.data or "{}"))
        except json.JSONDecodeError:
            return
        if isinstance(payload, dict):
            self.store.update(payload)

    def _handle_status_msg(self, msg: Any) -> None:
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
