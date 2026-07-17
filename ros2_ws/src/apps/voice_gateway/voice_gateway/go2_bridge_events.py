from __future__ import annotations

import json
import threading
import time
from typing import Any, Callable


GO2_BRIDGE_STATUS_TOPIC = "/tfg/go2/command_bridge/status"


class Go2BridgeStateStore:
    def __init__(
        self,
        *,
        max_age_s: float = 3.0,
        clock: Callable[[], float] | None = None,
        on_event: Callable[[dict[str, object]], None] | None = None,
    ) -> None:
        self.max_age_s = float(max_age_s)
        self._clock = clock or time.monotonic
        self._lock = threading.RLock()
        self._state: dict[str, object] = {}
        self._received_at: float | None = None
        self._commands: dict[str, dict[str, object]] = {}
        self._latest_command: dict[str, object] = {}
        self._on_event = on_event

    def update(self, payload: dict[str, object]) -> None:
        if payload.get("schema") != "tfg.go2.command_bridge.status.v1":
            return
        with self._lock:
            self._state = dict(payload)
            self._received_at = self._clock()
            command_id = str(payload.get("command_id") or "")
            if command_id:
                self._commands[command_id] = dict(payload)
                self._latest_command = dict(payload)
                while len(self._commands) > 50:
                    self._commands.pop(next(iter(self._commands)))
        if self._on_event is not None:
            self._on_event(dict(payload))

    def command_snapshot(self, command_id: str) -> dict[str, object] | None:
        with self._lock:
            payload = self._commands.get(str(command_id))
            return dict(payload) if payload is not None else None

    def snapshot(self) -> dict[str, object]:
        with self._lock:
            state = dict(self._state)
            received_at = self._received_at
            recent_command_count = len(self._commands)
            latest_command = dict(self._latest_command)
        age_s = None if received_at is None else max(0.0, self._clock() - received_at)
        fresh = age_s is not None and age_s <= self.max_age_s
        return {
            "available": fresh,
            "fresh": fresh,
            "age_seconds": round(age_s, 3) if age_s is not None else None,
            "max_age_seconds": self.max_age_s,
            "state": state if fresh else {},
            "reason": None if fresh else "go2_command_bridge_status_missing_or_stale",
            "recent_command_count": recent_command_count,
            "last_command": latest_command,
        }


class Go2BridgeStateMonitor:
    def __init__(
        self,
        store: Go2BridgeStateStore,
        *,
        topic: str = GO2_BRIDGE_STATUS_TOPIC,
    ) -> None:
        self.store = store
        self.topic = topic
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self.available = False
        self.error: str | None = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run,
            name="go2-command-bridge-status-monitor",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=4.0)

    def _run(self) -> None:
        try:
            import rclpy  # type: ignore  # noqa: F401
        except Exception as exc:  # pragma: no cover - depends on ROS environment
            self.error = f"ROS no disponible para command_bridge/status: {exc}"
            return
        while not self._stop.is_set():
            try:
                self._spin_session()
            except Exception as exc:  # pragma: no cover - depends on DDS runtime
                self.error = f"Monitor command_bridge/status detenido: {exc}"
                self.available = False
            if not self._stop.is_set():
                time.sleep(2.0)

    def _spin_session(self) -> None:
        import rclpy  # type: ignore
        from rclpy.executors import SingleThreadedExecutor  # type: ignore
        from std_msgs.msg import String  # type: ignore

        context = rclpy.Context()
        rclpy.init(context=context)
        node = None
        executor = None
        try:
            node = rclpy.create_node(
                "voice_gateway_go2_bridge_monitor", context=context
            )
            executor = SingleThreadedExecutor(context=context)
            executor.add_node(node)
            node.create_subscription(String, self.topic, self._handle_message, 20)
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
            try:
                if context.ok():
                    rclpy.shutdown(context=context)
            except Exception:
                pass

    def _handle_message(self, message: Any) -> None:
        try:
            payload = json.loads(str(message.data or "{}"))
        except json.JSONDecodeError:
            return
        if isinstance(payload, dict):
            self.store.update(payload)
