from __future__ import annotations

import json
import threading
import time
from typing import Any, Callable


MOTION_SAFETY_STATE_TOPIC = "/tfg/go2/motion_safety_state"


class MotionSafetyStateStore:
    def __init__(
        self,
        *,
        max_age_s: float = 1.0,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.max_age_s = float(max_age_s)
        self._clock = clock or time.monotonic
        self._lock = threading.RLock()
        self._state: dict[str, object] = {}
        self._received_at: float | None = None

    def update(self, payload: dict[str, object]) -> None:
        with self._lock:
            self._state = dict(payload)
            self._received_at = self._clock()

    def snapshot(self) -> dict[str, object]:
        with self._lock:
            state = dict(self._state)
            received_at = self._received_at
        age_s = None if received_at is None else max(0.0, self._clock() - received_at)
        fresh = age_s is not None and age_s <= self.max_age_s
        return {
            "available": fresh,
            "fresh": fresh,
            "age_seconds": round(age_s, 3) if age_s is not None else None,
            "max_age_seconds": self.max_age_s,
            "state": state if fresh else {},
            "reason": None if fresh else "motion_safety_state_missing_or_stale",
        }


class MotionSafetyStateMonitor:
    def __init__(
        self,
        store: MotionSafetyStateStore,
        *,
        topic: str = MOTION_SAFETY_STATE_TOPIC,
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
            name="motion-safety-state-monitor",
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
            self.error = f"ROS no disponible para motion_safety_state: {exc}"
            return
        while not self._stop.is_set():
            try:
                self._spin_session()
            except Exception as exc:  # pragma: no cover - depends on DDS runtime
                self.error = f"Monitor motion_safety_state detenido: {exc}"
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
                "voice_gateway_motion_safety_monitor", context=context
            )
            executor = SingleThreadedExecutor(context=context)
            executor.add_node(node)
            node.create_subscription(String, self.topic, self._handle_message, 10)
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
