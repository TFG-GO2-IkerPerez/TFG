from __future__ import annotations

import json
import threading
import time
from collections import Counter, deque
from datetime import datetime, timezone
from typing import Any

PERCEPTION_INVENTORY_TOPIC = "/tfg/perception/detections"
PERCEPTION_HEALTH_TOPIC = "/tfg/perception/health"

SPATIAL_VALIDATION_SOURCES: dict[str, str] = {
    "depth_camera_info_tf": "depth_tf",
    "depth_tf": "depth_tf",
    "yolo26_depth_camera_info_tf": "depth_tf",
    "lidar_fusion": "lidar",
    "pointcloud_fusion": "lidar",
    "scan_fusion": "lidar",
    "yolo26_lidar_fusion": "lidar",
    # Sim-only inventory from mock_hw: trusted for Gazebo/lab_discovery, not for real robot.
    "semantic_discovery_ground_truth": "sim_ground_truth",
}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _float_or_none(value: Any) -> float | None:
    try:
        return round(float(value), 3)
    except (TypeError, ValueError):
        return None


def _clamp_confidence(value: Any) -> float:
    try:
        raw = float(value)
    except (TypeError, ValueError):
        raw = 0.0
    return round(max(0.0, min(1.0, raw)), 3)


def _string_list(value: Any) -> list[str] | None:
    if not isinstance(value, (list, tuple)):
        return None
    items = [str(item) for item in value if isinstance(item, str)]
    return items if len(items) == len(value) else None


def _spatial_validation_modality(source: str) -> str | None:
    return SPATIAL_VALIDATION_SOURCES.get((source or "").strip().lower())


def _spatial_validation_record(
    *,
    source: str,
    localized: bool,
    validated: bool,
    motion_target_ready: bool,
) -> dict[str, Any]:
    modality = _spatial_validation_modality(source)
    if not localized:
        status = "not_localized"
        reason = "deteccion 2D: informa, pero no autoriza coordenadas"
    elif modality is None:
        status = "untrusted_spatial_source"
        reason = "la fuente espacial no esta declarada como valida"
    elif not validated:
        status = "not_validated"
        reason = "confianza insuficiente o validacion espacial fallida"
    else:
        status = "validated"
        reason = "fuente espacial fiable y confianza suficiente"
    return {
        "source": source,
        "modality": modality or "none",
        "status": status,
        "motion_target_ready": motion_target_ready,
        "reason": reason,
    }


def normalize_detection(raw: dict[str, Any], *, source: str) -> dict[str, Any]:
    object_id = str(raw.get("object_id") or raw.get("name") or "unknown_object")
    label = str(raw.get("label") or object_id)
    item_source = str(raw.get("source") or source)
    confidence = _clamp_confidence(raw.get("confidence", 0.0))
    ambiguous = bool(raw.get("ambiguous", False))
    x_m = _float_or_none(raw.get("x_m"))
    y_m = _float_or_none(raw.get("y_m"))
    approach_goal = raw.get("approach_goal")
    approach_has_pose = (
        isinstance(approach_goal, dict)
        and _float_or_none(approach_goal.get("x_m")) is not None
        and _float_or_none(approach_goal.get("y_m")) is not None
    )
    localized = (
        bool(raw.get("localized", False))
        or (x_m is not None and y_m is not None)
        or approach_has_pose
    )
    if "validated" in raw:
        candidate_validated = bool(raw.get("validated"))
    else:
        candidate_validated = confidence >= 0.5 and localized
    modality = _spatial_validation_modality(item_source)
    observed_in_current_frame = raw.get("observed_in_current_frame")
    stale = bool(raw.get("stale", False)) or observed_in_current_frame is False
    last_seen_age_s = _float_or_none(raw.get("last_seen_age_s"))
    if last_seen_age_s is not None and last_seen_age_s < 0.0:
        stale = True
    validated = candidate_validated and localized and modality is not None and not stale
    motion_target_ready = localized and validated and modality is not None and not stale
    record: dict[str, Any] = {
        "name": object_id,
        "object_id": object_id,
        "label": label,
        "kind": "perceived_object",
        "source": item_source,
        "confidence": confidence,
        "localized": localized,
        "validated": validated,
        "motion_target_ready": motion_target_ready,
        "spatial_validation": _spatial_validation_record(
            source=item_source,
            localized=localized,
            validated=validated,
            motion_target_ready=motion_target_ready,
        ),
        "ambiguous": ambiguous,
        "stale": stale,
    }
    if observed_in_current_frame is not None:
        record["observed_in_current_frame"] = bool(observed_in_current_frame)
    if last_seen_age_s is not None:
        record["last_seen_age_s"] = last_seen_age_s
    for key in ("captured_at", "last_seen_at"):
        if key in raw:
            value = raw.get(key)
            record[key] = str(value) if value is not None else None
    for key in (
        "object_class",
        "color",
        "risk",
        "approach_goal",
    ):
        if key in raw:
            record[key] = raw[key]
    if "affordances" in raw:
        affordances = _string_list(raw.get("affordances"))
        if affordances is not None:
            record["affordances"] = affordances
    for key in ("distance_m", "bearing_deg"):
        value = _float_or_none(raw.get(key))
        if value is not None:
            record[key] = value
    if x_m is not None:
        record["x_m"] = x_m
    if y_m is not None:
        record["y_m"] = y_m
    return record


def default_perception_inventory() -> dict[str, Any]:
    now = utc_now_iso()
    return {
        "schema": "tfg.perception.inventory.v1",
        "topic": PERCEPTION_INVENTORY_TOPIC,
        "scenario": None,
        "mode": "none",
        "source": "gateway_fallback",
        "updated_at": now,
        "available": False,
        "requires_real_perception_replacement": False,
        "detection_count": 0,
        "detections": [],
        "summary": {
            "classes": {},
            "colors": {},
            "ambiguous_count": 0,
            "validated_count": 0,
            "motion_ready_count": 0,
            "localized_count": 0,
        },
    }


def normalize_inventory(payload: dict[str, Any]) -> dict[str, Any]:
    source = str(payload.get("source") or payload.get("mode") or "ros_topic")
    raw_detections = payload.get("detections", [])
    if not isinstance(raw_detections, list):
        raw_detections = []
    detections = [
        normalize_detection(item, source=source)
        for item in raw_detections
        if isinstance(item, dict)
    ]
    detections.sort(
        key=lambda item: (
            float(item.get("distance_m", 999.0)),
            str(item.get("object_id", "")),
        )
    )
    classes = Counter(str(item.get("object_class") or "unknown") for item in detections)
    colors = Counter(str(item.get("color") or "unknown") for item in detections)
    now = utc_now_iso()
    return {
        **default_perception_inventory(),
        "scenario": payload.get("scenario"),
        "mode": str(payload.get("mode") or "semantic_inventory"),
        "source": source,
        "updated_at": str(payload.get("updated_at") or now),
        "available": True,
        "requires_real_perception_replacement": bool(
            payload.get("requires_real_perception_replacement", False)
        ),
        "detection_count": len(detections),
        "detections": detections,
        "summary": {
            "classes": dict(sorted(classes.items())),
            "colors": dict(sorted(colors.items())),
            "ambiguous_count": sum(
                1 for item in detections if bool(item.get("ambiguous"))
            ),
            "validated_count": sum(
                1 for item in detections if bool(item.get("validated"))
            ),
            "motion_ready_count": sum(
                1 for item in detections if bool(item.get("motion_target_ready"))
            ),
            "localized_count": sum(
                1 for item in detections if bool(item.get("localized"))
            ),
        },
    }


class PerceptionInventoryStore:
    def __init__(self, max_events: int = 200) -> None:
        self._lock = threading.RLock()
        self._inventory = default_perception_inventory()
        self._events: deque[dict[str, Any]] = deque(maxlen=max_events)
        self._counter = 0

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._inventory)

    def update(self, payload: dict[str, Any]) -> dict[str, Any]:
        inventory = normalize_inventory(payload)
        with self._lock:
            self._counter += 1
            event = {
                "id": self._counter,
                "time": utc_now_iso(),
                "type": "perception_inventory",
                "inventory": inventory,
            }
            self._inventory = inventory
            self._events.append(event)
        return dict(event)

    def events_after(self, last_id: int = 0) -> list[dict[str, Any]]:
        with self._lock:
            return [
                dict(event) for event in self._events if int(event["id"]) > int(last_id)
            ]


class PerceptionHealthStore:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._snapshot: dict[str, Any] = {
            "schema": "tfg.perception.health.v1",
            "updated_at": utc_now_iso(),
            "state": "unavailable",
            "motion_target_ready": False,
            "perception_not_ready": True,
            "reasons": ["Sin telemetria de salud de percepcion."],
        }

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._snapshot)

    def update(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._snapshot = dict(payload)
            return dict(self._snapshot)


class PerceptionInventoryMonitor:
    def __init__(
        self,
        store: PerceptionInventoryStore,
        *,
        topic: str = PERCEPTION_INVENTORY_TOPIC,
        node_name: str = "voice_gateway_perception_inventory_monitor",
    ) -> None:
        self.store = store
        self.topic = topic
        self.node_name = node_name
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self.available = False
        self.error: str | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(
            target=self._run, name="perception-inventory-monitor", daemon=True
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
            self.error = f"ROS no disponible para perception inventory: {exc}"
            return
        while not self._stop.is_set():
            try:
                self._spin_session()
            except Exception as exc:  # pragma: no cover - depends on DDS runtime.
                self.error = f"Monitor perception inventory detenido: {exc}"
                self.available = False
            if self._stop.is_set():
                return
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
            node = rclpy.create_node(self.node_name, context=context)
            executor = SingleThreadedExecutor(context=context)
            executor.add_node(node)
            qos = QoSProfile(depth=1)
            qos.reliability = ReliabilityPolicy.RELIABLE
            qos.durability = DurabilityPolicy.TRANSIENT_LOCAL
            node.create_subscription(String, self.topic, self._handle_msg, qos)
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

    def _handle_msg(self, msg: Any) -> None:
        try:
            payload = json.loads(str(msg.data or "{}"))
        except json.JSONDecodeError:
            return
        if isinstance(payload, dict):
            self.store.update(payload)


class PerceptionHealthMonitor(PerceptionInventoryMonitor):
    def __init__(
        self,
        store: PerceptionHealthStore,
        *,
        topic: str = PERCEPTION_HEALTH_TOPIC,
    ) -> None:
        super().__init__(
            store,  # type: ignore[arg-type]
            topic=topic,
            node_name="voice_gateway_perception_health_monitor",
        )

    def _handle_msg(self, msg: Any) -> None:
        try:
            payload = json.loads(str(msg.data or "{}"))
        except json.JSONDecodeError:
            return
        if isinstance(payload, dict):
            self.store.update(payload)
