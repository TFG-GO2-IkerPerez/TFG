"""Nodo ROS2 para deteccion YOLO26, localizacion depth+TF y health."""

from __future__ import annotations

import json
import math
from collections import deque
from dataclasses import replace
from datetime import datetime, timezone
from typing import Any

from .backends.mock import MockDetectorBackend
from .color_classifier import estimate_color_bgr
from .contracts import (
    PERCEPTION_INVENTORY_TOPIC,
    CameraIntrinsics,
    LocalizedObservation,
    PerceptionInventory,
    stand_off_for_class,
)
from .health import build_health_snapshot, health_to_json
from .image_conversion import color_image_to_bgr, depth_image_to_meters
from .inventory import build_2d_inventory, build_mixed_inventory
from .lidar_fusion import (
    LaserScanView,
    associate_bbox_with_scan,
    sensor_timestamps_synchronized,
)
from .localization import (
    build_approach_goal,
    median_depth_in_bbox,
    project_pixel_to_camera,
    quaternion_yaw_deg,
    rotate_and_translate_point,
)
from .orbital_calibration import (
    OrbitalCalibration,
    OrbitalCalibrationError,
    calibration_reasons,
    camera_info_fingerprint,
    load_orbital_calibration,
    transform_matches_calibration,
)
from .readiness import PerceptionInputs
from .tracking import LocalizedObjectRegistry
from .visualization import annotate_detections_bgr, bgr_to_ros_image

PERCEPTION_HEALTH_TOPIC = "/tfg/perception/health"
PERCEPTION_ANNOTATED_IMAGE_TOPIC = "/tfg/perception/annotated"
ORBITAL_BASE_POSE_HEALTH_SCHEMA = "tfg.perception.orbital_base_pose_health.v1"


def orbital_base_pose_health_reason(
    payload: object,
    *,
    expected_base_frame: str,
    received_age_s: float | None,
    max_age_s: float,
) -> str | None:
    """Return a fail-closed reason for an orbital base-pose health record."""

    if not isinstance(payload, dict):
        return "sin health de pose orbital"
    if str(payload.get("schema") or "") != ORBITAL_BASE_POSE_HEALTH_SCHEMA:
        return "health de pose orbital con esquema no reconocido"
    if str(payload.get("candidate_base_frame") or "") != expected_base_frame:
        return "health de pose orbital para otro frame de base"
    if payload.get("motion_authority") != "none":
        return "health de pose orbital con autoridad no permitida"
    if payload.get("available") is not True or payload.get("fresh") is not True:
        return "pose orbital no disponible o caducada"
    if (
        received_age_s is None
        or not math.isfinite(received_age_s)
        or received_age_s < 0.0
        or received_age_s > max_age_s
    ):
        return "health de pose orbital no fresco"
    return None


def validate_camera_source_contract(
    *, profile: str, source_mode: str, alias: str, image_topic: str
) -> None:
    """Reject direct launches that invert the orbital/Go2 camera roles."""

    normalized_profile = str(profile).strip().upper()
    normalized_mode = str(source_mode).strip().lower()
    normalized_alias = str(alias).strip().lower()
    normalized_topic = str(image_topic).strip().lower()
    go2_topic = normalized_topic == "/frontvideostream" or normalized_topic.startswith(
        "/go2/front_camera/"
    )
    if normalized_mode == "external_rgbd_map" and (
        go2_topic or "go2" in normalized_alias or "front_camera" in normalized_alias
    ):
        raise ValueError(
            "La camara frontal Go2 no puede declararse como fuente orbital externa."
        )
    if normalized_profile.startswith("HARDWARE") and normalized_mode == "co_located":
        auxiliary_aliases = {
            "go2_auxiliary_camera",
            "go2_front_auxiliary",
            "onboard_go2_auxiliary",
        }
        if normalized_alias not in auxiliary_aliases or not go2_topic:
            raise ValueError(
                "En hardware la camara co-localizada solo puede ser la auxiliar "
                "Go2; la fuente primaria debe ser la camara orbital externa."
            )


try:  # pragma: no cover - depende del host ROS
    import rclpy
    from rclpy.duration import Duration
    from rclpy.node import Node
    from rclpy.qos import (
        DurabilityPolicy,
        QoSProfile,
        ReliabilityPolicy,
        qos_profile_sensor_data,
    )
    from rclpy.time import Time
    from sensor_msgs.msg import CameraInfo, Image, LaserScan
    from std_msgs.msg import String
    from tf2_ros import Buffer, TransformException, TransformListener

    _ROS_AVAILABLE = True
except Exception:  # pragma: no cover - sin ROS en Windows/test
    rclpy = None  # type: ignore[assignment]
    Node = object  # type: ignore[assignment,misc]
    CameraInfo = Image = LaserScan = String = Any  # type: ignore[assignment,misc]
    # Preserve the same fail-closed branch in focused offline tests.
    TransformException = RuntimeError
    _ROS_AVAILABLE = False


class FrameRateLimiter:
    def __init__(self, max_fps: float) -> None:
        if max_fps <= 0.0:
            raise ValueError("max_fps debe ser > 0.")
        self._min_period_s = (1.0 / max_fps) * 0.999
        self._last_time_s: float | None = None

    def should_process(self, now_s: float) -> bool:
        if self._last_time_s is None or now_s - self._last_time_s >= self._min_period_s:
            self._last_time_s = now_s
            return True
        return False


def inventory_qos() -> Any:  # pragma: no cover - requiere rclpy
    qos = QoSProfile(depth=1)
    qos.reliability = ReliabilityPolicy.RELIABLE
    qos.durability = DurabilityPolicy.TRANSIENT_LOCAL
    return qos


def camera_input_qos(
    *, external_rgbd: bool
) -> Any:  # pragma: no cover - requiere rclpy
    """Use the QoS actually offered by the selected camera transport."""

    if not external_rgbd:
        return qos_profile_sensor_data
    qos = QoSProfile(depth=1)
    qos.reliability = ReliabilityPolicy.RELIABLE
    qos.durability = DurabilityPolicy.VOLATILE
    return qos


def inventory_payload_with_freshness(
    inventory: PerceptionInventory,
    *,
    tracked_freshness: dict[str, dict[str, object]],
    captured_at: str,
) -> dict[str, object]:
    """Serializa el inventario sin atribuir frescura global a tracks retenidos."""

    payload = inventory.to_dict()
    detections = payload["detections"]
    assert isinstance(detections, list)
    for detection in detections:
        assert isinstance(detection, dict)
        object_id = str(detection["object_id"])
        freshness = tracked_freshness.get(object_id)
        if freshness is None:
            if bool(detection.get("localized")):
                # Un objeto 3D publicado por este nodo debe provenir del registro.
                # Si se pierde su metadato, no inventar una captura reciente.
                freshness = {
                    "captured_at": None,
                    "last_seen_at": None,
                    "last_seen_age_s": None,
                    "observed_in_current_frame": False,
                    "stale": True,
                }
            else:
                # Las detecciones 2D de este frame no entran en el registro espacial,
                # pero siguen teniendo una marca de captura y edad por objeto.
                freshness = {
                    "captured_at": captured_at,
                    "last_seen_at": captured_at,
                    "last_seen_age_s": 0.0,
                    "observed_in_current_frame": True,
                    "stale": False,
                }
        detection.update(freshness)
        stale = bool(detection.get("stale", False)) or (
            detection.get("observed_in_current_frame") is False
        )
        if stale:
            # A retained track remains useful for reporting, but its prior spatial
            # evidence cannot authorize a new movement decision.
            detection["validated"] = False
        motion_target_ready = bool(detection.get("motion_target_ready")) and not stale
        detection["motion_target_ready"] = motion_target_ready
        spatial_validation = detection.get("spatial_validation")
        if isinstance(spatial_validation, dict):
            spatial_validation["motion_target_ready"] = motion_target_ready
            if stale:
                spatial_validation["status"] = "stale"
                spatial_validation["reason"] = (
                    "objeto no observado en el frame actual; requiere nuevo barrido"
                )

    summary = payload.get("summary")
    if isinstance(summary, dict):
        summary["validated_count"] = sum(
            1 for detection in detections if bool(detection.get("validated"))
        )
        summary["motion_ready_count"] = sum(
            1 for detection in detections if bool(detection.get("motion_target_ready"))
        )
    return payload


def _transform_values(
    transform: Any,
) -> tuple[tuple[float, float, float], tuple[float, float, float, float]]:
    translation = transform.transform.translation
    rotation = transform.transform.rotation
    return (
        (float(translation.x), float(translation.y), float(translation.z)),
        (float(rotation.x), float(rotation.y), float(rotation.z), float(rotation.w)),
    )


def _valid_sensor_timestamp(timestamp_s: float | None) -> bool:
    """Accept only a finite, non-zero acquisition timestamp as fusion evidence."""

    return timestamp_s is not None and math.isfinite(timestamp_s) and timestamp_s > 0.0


def depth_timestamps_synchronized(
    image_stamp_s: float | None,
    depth_stamp_s: float | None,
    *,
    max_delta_s: float,
) -> bool:
    """Return whether RGB and registered depth can safely be fused."""

    if not _valid_sensor_timestamp(image_stamp_s) or not _valid_sensor_timestamp(
        depth_stamp_s
    ):
        return False
    return sensor_timestamps_synchronized(
        image_stamp_s,
        depth_stamp_s,
        max_delta_s=max_delta_s,
    )


class Yolo26PerceptionNode(Node):  # pragma: no cover - requiere ROS
    """Publica inventario semantico y readiness sin autorizar movimiento."""

    def __init__(self) -> None:
        super().__init__("perception_bridge")
        self._declare_parameters()
        self.backend_name = str(self.get_parameter("backend").value).lower()
        self.profile = str(self.get_parameter("deployment_profile").value).upper()
        self.annotated_enabled = bool(
            self.get_parameter("visualization.annotated_enabled").value
        )
        self.target_frame = str(self.get_parameter("frames.target").value)
        self.camera_frame_override = str(self.get_parameter("frames.camera").value)
        self.base_frame = str(self.get_parameter("frames.base").value)
        self.robot_pose_health_topic = str(
            self.get_parameter("robot_pose.health_topic").value
        ).strip()
        self.robot_pose_health_max_age_s = float(
            self.get_parameter("robot_pose.max_health_age_s").value
        )
        self.robot_pose_health_required = bool(
            self.get_parameter("robot_pose.require_health").value
        ) or self.base_frame.strip().casefold().endswith("_orbital_base")
        if self.robot_pose_health_required and not self.robot_pose_health_topic:
            raise ValueError(
                "frames.base orbital exige robot_pose.health_topic de la pose candidata"
            )
        if self.robot_pose_health_required and (
            not math.isfinite(self.robot_pose_health_max_age_s)
            or self.robot_pose_health_max_age_s <= 0.0
        ):
            raise ValueError("robot_pose.max_health_age_s debe ser positivo y finito")
        self.camera_source_mode = (
            str(self.get_parameter("camera.source_mode").value).strip().lower()
        )
        if self.camera_source_mode not in {"co_located", "external_rgbd_map"}:
            raise ValueError(
                "camera.source_mode debe ser co_located o external_rgbd_map."
            )
        self.external_rgbd_mode = self.camera_source_mode == "external_rgbd_map"
        self.camera_alias = str(self.get_parameter("camera.alias").value).strip()
        validate_camera_source_contract(
            profile=self.profile,
            source_mode=self.camera_source_mode,
            alias=self.camera_alias,
            image_topic=str(self.get_parameter("topics.image").value),
        )
        self.map_revision = str(self.get_parameter("camera.map_revision").value).strip()
        self.calibration_manifest_path = str(
            self.get_parameter("camera.calibration_manifest").value
        ).strip()
        self.calibration_max_age_days = float(
            self.get_parameter("camera.calibration_max_age_days").value
        )
        self.calibration_max_reprojection_rmse_px = float(
            self.get_parameter("camera.max_reprojection_rmse_px").value
        )
        self.calibration_max_position_rmse_m = float(
            self.get_parameter("camera.max_position_rmse_m").value
        )
        self.calibration_max_tf_translation_error_m = float(
            self.get_parameter("camera.max_tf_translation_error_m").value
        )
        self.calibration_max_tf_rotation_error_deg = float(
            self.get_parameter("camera.max_tf_rotation_error_deg").value
        )
        self.depth_aligned = bool(self.get_parameter("depth_aligned_to_color").value)
        self.max_image_depth_delta_s = float(
            self.get_parameter("depth.max_image_depth_delta_s").value
        )
        self.stand_off_m = float(self.get_parameter("stand_off_m").value)
        self.min_confidence = float(
            self.get_parameter("readiness.min_confidence").value
        )
        self.max_frame_age_s = float(
            self.get_parameter("readiness.max_frame_age_s").value
        )
        self.min_fps = float(self.get_parameter("readiness.min_fps").value)
        self.min_safe_distance_m = float(
            self.get_parameter("readiness.min_safe_distance_m").value
        )
        self.lidar_enabled = bool(self.get_parameter("lidar.enabled").value)
        self.lidar_calibration_validated = bool(
            self.get_parameter("lidar.calibration_validated").value
        )
        self.lidar_frame_override = str(self.get_parameter("frames.lidar").value)
        self.lidar_camera_to_scan_yaw_rad = math.radians(
            float(self.get_parameter("lidar.camera_to_scan_yaw_deg").value)
        )
        self.lidar_max_scan_age_s = float(
            self.get_parameter("lidar.max_scan_age_s").value
        )
        self.lidar_max_image_scan_delta_s = float(
            self.get_parameter("lidar.max_image_scan_delta_s").value
        )
        if (
            not math.isfinite(self.max_image_depth_delta_s)
            or self.max_image_depth_delta_s < 0.0
            or not math.isfinite(self.lidar_max_scan_age_s)
            or self.lidar_max_scan_age_s <= 0.0
            or not math.isfinite(self.lidar_max_image_scan_delta_s)
            or self.lidar_max_image_scan_delta_s < 0.0
        ):
            raise ValueError("Los umbrales temporales de fusion no son validos.")
        self.lidar_min_window_rad = math.radians(
            float(self.get_parameter("lidar.min_window_deg").value)
        )
        self.lidar_max_window_rad = math.radians(
            float(self.get_parameter("lidar.max_window_deg").value)
        )
        self.lidar_min_samples = int(self.get_parameter("lidar.min_samples").value)
        self.lidar_max_mad_m = float(self.get_parameter("lidar.max_mad_m").value)
        if self.external_rgbd_mode and self.lidar_enabled:
            raise ValueError(
                "La camara externa no puede asociarse al LaserScan del Go2; "
                "usa su depth alineado y deja lidar.enabled=false."
            )

        self.orbital_calibration: OrbitalCalibration | None = None
        self.orbital_calibration_valid = False
        self.orbital_calibration_reasons: tuple[str, ...] = (
            "calibracion externa aun no evaluada",
        )
        if self.external_rgbd_mode:
            try:
                self.orbital_calibration = load_orbital_calibration(
                    self.calibration_manifest_path
                )
            except OrbitalCalibrationError as exc:
                self.orbital_calibration_reasons = (str(exc),)

        self.backend = self._build_backend()
        max_fps = float(self.get_parameter("yolo26.max_fps").value)
        self.rate_limiter = FrameRateLimiter(max_fps)
        self.registry = LocalizedObjectRegistry(
            merge_distance_m=float(
                self.get_parameter("tracking.merge_distance_m").value
            ),
            retention_s=float(self.get_parameter("tracking.retention_s").value),
            max_tracks=int(self.get_parameter("tracking.max_tracks").value),
            min_consecutive_valid_observations=int(
                self.get_parameter("tracking.min_consecutive_valid_observations").value
            ),
            min_observation_span_s=float(
                self.get_parameter("tracking.min_observation_span_s").value
            ),
            max_position_spread_m=float(
                self.get_parameter("tracking.max_position_spread_m").value
            ),
            min_track_confidence=float(
                self.get_parameter("tracking.min_track_confidence").value
            ),
        )
        self.latest_depth: Any | None = None
        self.latest_depth_time_s: float | None = None
        self.latest_depth_stamp: Time | None = None
        self.latest_depth_stamp_s: float | None = None
        self.latest_scan: LaserScanView | None = None
        self.latest_scan_time_s: float | None = None
        self.latest_scan_stamp: Time | None = None
        self.latest_scan_stamp_s: float | None = None
        self.last_image_stamp_s: float | None = None
        self.intrinsics: CameraIntrinsics | None = None
        self.last_frame_time_s: float | None = None
        self.frame_times: deque[float] = deque(maxlen=max(5, int(max_fps * 2)))
        self.last_detection_count = 0
        self.last_max_confidence = 0.0
        self.last_nearest_distance_m: float | None = None
        self.detector_alive = True
        self.object_frame_tf_valid = False
        self.robot_pose_tf_valid = False
        self.tf_valid = False
        self.last_error: str | None = None
        self.last_visualization_error: str | None = None
        self.robot_pose_health_payload: dict[str, object] | None = None
        self.robot_pose_health_received_at_s: float | None = None

        self.tf_buffer = Buffer(cache_time=Duration(seconds=10.0))
        self.tf_listener = TransformListener(self.tf_buffer, self)
        self.inventory_publisher = self.create_publisher(
            String, PERCEPTION_INVENTORY_TOPIC, inventory_qos()
        )
        self.health_publisher = self.create_publisher(
            String, PERCEPTION_HEALTH_TOPIC, inventory_qos()
        )
        self.annotated_publisher = (
            self.create_publisher(
                Image,
                PERCEPTION_ANNOTATED_IMAGE_TOPIC,
                qos_profile_sensor_data,
            )
            if self.annotated_enabled
            else None
        )
        camera_qos = camera_input_qos(external_rgbd=self.external_rgbd_mode)
        self.image_subscription = self.create_subscription(
            Image,
            str(self.get_parameter("topics.image").value),
            self._on_image,
            camera_qos,
        )
        self.depth_subscription = self.create_subscription(
            Image,
            str(self.get_parameter("topics.depth").value),
            self._on_depth,
            camera_qos,
        )
        self.info_subscription = self.create_subscription(
            CameraInfo,
            str(self.get_parameter("topics.camera_info").value),
            self._on_camera_info,
            camera_qos,
        )
        self.robot_pose_health_subscription = (
            self.create_subscription(
                String,
                self.robot_pose_health_topic,
                self._on_robot_pose_health,
                qos_profile_sensor_data,
            )
            if self.robot_pose_health_required
            else None
        )
        self.scan_subscription = (
            self.create_subscription(
                LaserScan,
                str(self.get_parameter("topics.scan").value),
                self._on_scan,
                qos_profile_sensor_data,
            )
            if self.lidar_enabled
            else None
        )
        self.health_timer = self.create_timer(0.5, self._publish_health)
        self.get_logger().info(
            f"Perception bridge listo: backend={self.backend_name}, profile={self.profile}"
        )

    def _declare_parameters(self) -> None:
        defaults = {
            "backend": "yolo26",
            "deployment_profile": "HARDWARE_SAFE_LAB",
            "topics.image": "/tfg/orbital/color/image_raw",
            "topics.depth": "/tfg/orbital/aligned_depth_to_color/image_raw",
            "topics.camera_info": "/tfg/orbital/color/camera_info",
            "topics.scan": "/scan",
            "frames.camera": "",
            "frames.lidar": "",
            "frames.target": "map",
            "frames.base": "base_link",
            "robot_pose.health_topic": "",
            "robot_pose.max_health_age_s": 1.0,
            "robot_pose.require_health": False,
            "camera.source_mode": "external_rgbd_map",
            "camera.alias": "primary_orbital_camera",
            "camera.map_revision": "UNSET",
            "camera.calibration_manifest": "",
            "camera.calibration_max_age_days": 30.0,
            "camera.max_reprojection_rmse_px": 2.0,
            "camera.max_position_rmse_m": 0.10,
            "camera.max_tf_translation_error_m": 0.03,
            "camera.max_tf_rotation_error_deg": 2.0,
            "depth_aligned_to_color": True,
            "depth.max_image_depth_delta_s": 0.2,
            "stand_off_m": 0.55,
            "yolo26.model": "yolo26n",
            "yolo26.weights_path": "",
            "yolo26.device": "cpu",
            "yolo26.imgsz": 640,
            "yolo26.confidence": 0.35,
            "yolo26.iou": 0.5,
            "yolo26.max_fps": 10.0,
            "yolo26.max_detections": 100,
            "visualization.annotated_enabled": True,
            "tracking.merge_distance_m": 0.35,
            "tracking.retention_s": 300.0,
            "tracking.max_tracks": 128,
            "tracking.min_consecutive_valid_observations": 1,
            "tracking.min_observation_span_s": 0.0,
            "tracking.max_position_spread_m": float("inf"),
            "tracking.min_track_confidence": 0.5,
            "lidar.enabled": False,
            "lidar.calibration_validated": False,
            "lidar.camera_to_scan_yaw_deg": 0.0,
            "lidar.max_scan_age_s": 0.5,
            "lidar.max_image_scan_delta_s": 0.2,
            "lidar.min_window_deg": 1.0,
            "lidar.max_window_deg": 6.0,
            "lidar.min_samples": 3,
            "lidar.max_mad_m": 0.25,
            "readiness.max_frame_age_s": 1.5,
            "readiness.min_fps": 4.0,
            "readiness.min_confidence": 0.4,
            "readiness.min_safe_distance_m": 0.35,
        }
        for name, value in defaults.items():
            self.declare_parameter(name, value)

    def _build_backend(self) -> Any:
        if self.backend_name in {"mock", "fake"}:
            if self.profile.startswith("HARDWARE"):
                raise RuntimeError(
                    "El backend mock no esta permitido en perfiles HARDWARE_*."
                )
            return MockDetectorBackend()
        from .backends.ultralytics_yolo26 import (
            UltralyticsYolo26Backend,
            Yolo26Config,
        )

        config = Yolo26Config(
            model=str(self.get_parameter("yolo26.model").value),
            weights_path=str(self.get_parameter("yolo26.weights_path").value) or None,
            device=str(self.get_parameter("yolo26.device").value),
            imgsz=int(self.get_parameter("yolo26.imgsz").value),
            confidence=float(self.get_parameter("yolo26.confidence").value),
            iou=float(self.get_parameter("yolo26.iou").value),
            max_fps=float(self.get_parameter("yolo26.max_fps").value),
            max_detections=int(self.get_parameter("yolo26.max_detections").value),
        )
        backend = UltralyticsYolo26Backend(config)
        backend.load()
        return backend

    def _now_s(self) -> float:
        return self.get_clock().now().nanoseconds / 1e9

    @staticmethod
    def _iso_now() -> str:
        return datetime.now(timezone.utc).replace(microsecond=0).isoformat()

    def _on_robot_pose_health(self, msg: Any) -> None:
        """Accept only the latest well-formed read-only orbital pose health record."""

        try:
            payload = json.loads(str(msg.data))
        except (AttributeError, TypeError, json.JSONDecodeError):
            self.robot_pose_health_payload = None
            self.robot_pose_health_received_at_s = None
            return
        if not isinstance(payload, dict):
            self.robot_pose_health_payload = None
            self.robot_pose_health_received_at_s = None
            return
        self.robot_pose_health_payload = payload
        self.robot_pose_health_received_at_s = self._now_s()

    def _robot_pose_health_reason(self, now_s: float | None = None) -> str | None:
        """Keep candidate base transforms observation-only until their health is fresh."""

        if not getattr(self, "robot_pose_health_required", False):
            return None
        reference_time = self._now_s() if now_s is None else now_s
        received_at = getattr(self, "robot_pose_health_received_at_s", None)
        age_s = None if received_at is None else max(0.0, reference_time - received_at)
        return orbital_base_pose_health_reason(
            getattr(self, "robot_pose_health_payload", None),
            expected_base_frame=str(getattr(self, "base_frame", "")),
            received_age_s=age_s,
            max_age_s=float(getattr(self, "robot_pose_health_max_age_s", 0.0)),
        )

    def _uses_external_rgbd(self) -> bool:
        """Remain compatible with focused tests that construct the node via __new__."""

        return bool(getattr(self, "external_rgbd_mode", False))

    def _on_depth(self, msg: Any) -> None:
        try:
            depth_stamp = Time.from_msg(msg.header.stamp)
            depth_stamp_s = depth_stamp.nanoseconds / 1e9
            if not _valid_sensor_timestamp(depth_stamp_s):
                raise ValueError("depth sin timestamp de adquisicion valido")
            self.latest_depth = depth_image_to_meters(msg)
            self.latest_depth_time_s = self._now_s()
            self.latest_depth_stamp = depth_stamp
            self.latest_depth_stamp_s = depth_stamp_s
        except (AttributeError, TypeError, ValueError) as exc:
            self.latest_depth = None
            self.latest_depth_time_s = None
            self.latest_depth_stamp = None
            self.latest_depth_stamp_s = None
            self.last_error = f"depth invalido: {exc}"

    def _on_camera_info(self, msg: Any) -> None:
        try:
            self.intrinsics = CameraIntrinsics(
                fx=float(msg.k[0]),
                fy=float(msg.k[4]),
                cx=float(msg.k[2]),
                cy=float(msg.k[5]),
                width=int(msg.width),
                height=int(msg.height),
            )
            if not self.intrinsics.is_valid():
                self.intrinsics = None
            if self._uses_external_rgbd():
                self._validate_orbital_camera_info(msg)
        except (AttributeError, IndexError, TypeError, ValueError):
            self.intrinsics = None
            if self._uses_external_rgbd():
                self.orbital_calibration_valid = False
                self.orbital_calibration_reasons = ("CameraInfo invalido",)

    def _validate_orbital_camera_info(self, msg: Any) -> None:
        calibration = self.orbital_calibration
        if calibration is None or self.intrinsics is None:
            self.orbital_calibration_valid = False
            return
        camera_frame = self.camera_frame_override or str(msg.header.frame_id)
        try:
            fingerprint = camera_info_fingerprint(
                width=int(msg.width),
                height=int(msg.height),
                distortion_model=str(msg.distortion_model),
                k=tuple(float(value) for value in msg.k),
                d=tuple(float(value) for value in msg.d),
            )
            reasons = calibration_reasons(
                calibration,
                camera_alias=self.camera_alias,
                camera_frame=camera_frame,
                target_frame=self.target_frame,
                map_revision=self.map_revision,
                image_width=int(msg.width),
                image_height=int(msg.height),
                intrinsics_sha256=fingerprint,
                max_age_days=self.calibration_max_age_days,
                max_reprojection_rmse_px=self.calibration_max_reprojection_rmse_px,
                max_position_rmse_m=self.calibration_max_position_rmse_m,
            )
        except (AttributeError, TypeError, ValueError, OrbitalCalibrationError) as exc:
            reasons = (f"CameraInfo no coincide con calibracion: {exc}",)
        self.orbital_calibration_reasons = reasons
        self.orbital_calibration_valid = not reasons

    def _on_scan(self, msg: Any) -> None:
        frame_id = self.lidar_frame_override or str(msg.header.frame_id)
        try:
            scan_stamp = Time.from_msg(msg.header.stamp)
            scan_stamp_s = scan_stamp.nanoseconds / 1e9
            if not _valid_sensor_timestamp(scan_stamp_s):
                raise ValueError("lidar sin timestamp de adquisicion valido")
            self.latest_scan = LaserScanView(
                ranges_m=tuple(float(value) for value in msg.ranges),
                angle_min_rad=float(msg.angle_min),
                angle_increment_rad=float(msg.angle_increment),
                range_min_m=float(msg.range_min),
                range_max_m=float(msg.range_max),
                frame_id=frame_id,
            )
            self.latest_scan_time_s = self._now_s()
            self.latest_scan_stamp = scan_stamp
            self.latest_scan_stamp_s = scan_stamp_s
        except (AttributeError, TypeError, ValueError) as exc:
            self.latest_scan = None
            self.latest_scan_time_s = None
            self.latest_scan_stamp = None
            self.latest_scan_stamp_s = None
            self.last_error = f"lidar invalido: {exc}"

    def _lookup_transform(self, target: str, source: str, *, at_time: Time) -> Any:
        return self.tf_buffer.lookup_transform(
            target,
            source,
            at_time,
            timeout=Duration(seconds=0.15),
        )

    def _depth_is_fresh(self, now_s: float | None = None) -> bool:
        if self.latest_depth_time_s is None:
            return False
        current = self._now_s() if now_s is None else now_s
        age_s = current - self.latest_depth_time_s
        return 0.0 <= age_s <= self.max_frame_age_s

    def _lidar_is_fresh(self, now_s: float | None = None) -> bool:
        if self.latest_scan_time_s is None:
            return False
        current = self._now_s() if now_s is None else now_s
        age_s = current - self.latest_scan_time_s
        return 0.0 <= age_s <= self.lidar_max_scan_age_s

    def _lidar_timestamps_synchronized(
        self, image_stamp_s: float | None = None
    ) -> bool:
        effective_image_stamp_s = (
            self.last_image_stamp_s if image_stamp_s is None else image_stamp_s
        )
        if not _valid_sensor_timestamp(
            effective_image_stamp_s
        ) or not _valid_sensor_timestamp(self.latest_scan_stamp_s):
            return False
        return sensor_timestamps_synchronized(
            effective_image_stamp_s,
            self.latest_scan_stamp_s,
            max_delta_s=self.lidar_max_image_scan_delta_s,
        )

    def _depth_timestamps_synchronized(
        self, image_stamp_s: float | None = None
    ) -> bool:
        return depth_timestamps_synchronized(
            self.last_image_stamp_s if image_stamp_s is None else image_stamp_s,
            self.latest_depth_stamp_s,
            max_delta_s=self.max_image_depth_delta_s,
        )

    def _depth_pair_delta_s(self) -> float | None:
        if self.last_image_stamp_s is None or self.latest_depth_stamp_s is None:
            return None
        return abs(self.last_image_stamp_s - self.latest_depth_stamp_s)

    def _lidar_pair_delta_s(self) -> float | None:
        if self.last_image_stamp_s is None or self.latest_scan_stamp_s is None:
            return None
        return abs(self.last_image_stamp_s - self.latest_scan_stamp_s)

    def _build_localized_observation(
        self,
        detection: Any,
        *,
        object_x: float,
        object_y: float,
        base_translation: tuple[float, float, float],
        base_rotation: tuple[float, float, float, float],
        source: str,
    ) -> LocalizedObservation:
        robot_x, robot_y = base_translation[:2]
        dx, dy = object_x - robot_x, object_y - robot_y
        distance_m = math.hypot(dx, dy)
        robot_yaw = quaternion_yaw_deg(base_rotation)
        bearing = (math.degrees(math.atan2(dy, dx)) - robot_yaw + 180.0) % 360.0 - 180.0
        self.tf_valid = True
        approach_goal = build_approach_goal(
            robot_x,
            robot_y,
            object_x,
            object_y,
            stand_off_m=max(
                self.stand_off_m, stand_off_for_class(str(detection.object_class))
            ),
        )
        return LocalizedObservation(
            detection=detection,
            x_m=object_x,
            y_m=object_y,
            distance_m=distance_m,
            bearing_deg=bearing,
            frame_id=self.target_frame,
            source=source,
            approach_goal=approach_goal,
        )

    def _build_map_localized_observation(
        self,
        detection: Any,
        *,
        object_x: float,
        object_y: float,
        source: str,
    ) -> LocalizedObservation:
        """Expose a calibrated map observation without turning it into a goal.

        A fixed orbital RGB-D camera can localize an object in ``map`` while the
        Go2 is resting or its odometry is unavailable.  This is useful for the
        semantic inventory and calibration evidence, but it must never create
        an approach goal until a fresh ``map -> base`` transform is available.
        """

        return LocalizedObservation(
            detection=detection,
            x_m=object_x,
            y_m=object_y,
            distance_m=None,
            bearing_deg=None,
            frame_id=self.target_frame,
            source=source,
            approach_goal={},
            robot_pose_ready=False,
        )

    def _localize_depth(
        self,
        detection: Any,
        camera_frame: str,
        image_stamp: Time | None,
        image_stamp_s: float | None,
    ) -> LocalizedObservation | None:
        if (
            not self.depth_aligned
            or self.latest_depth is None
            or self.intrinsics is None
            or not self._depth_is_fresh()
            or image_stamp is None
            or not self._depth_timestamps_synchronized(image_stamp_s)
            or not camera_frame.strip()
            or not self.target_frame.strip()
            or not self.base_frame.strip()
        ):
            return None
        depth_m = median_depth_in_bbox(self.latest_depth, detection.bbox)
        if depth_m is None:
            return None
        u, v = detection.bbox.center
        if self._uses_external_rgbd():
            calibration = self.orbital_calibration
            if (
                calibration is None
                or not self.orbital_calibration_valid
                or camera_frame != calibration.camera_frame
                or not calibration.contains_pixel(u, v)
                or not (calibration.min_depth_m <= depth_m <= calibration.max_depth_m)
            ):
                return None
        point_camera = project_pixel_to_camera(u, v, depth_m, self.intrinsics)
        try:
            camera_tf = self._lookup_transform(
                self.target_frame, camera_frame, at_time=image_stamp
            )
        except TransformException:
            self.object_frame_tf_valid = False
            self.robot_pose_tf_valid = False
            self.tf_valid = False
            return None
        camera_translation, camera_rotation = _transform_values(camera_tf)
        if self._uses_external_rgbd():
            calibration = self.orbital_calibration
            if calibration is None or not transform_matches_calibration(
                calibration,
                translation_m=camera_translation,
                rotation_xyzw=camera_rotation,
                max_translation_error_m=self.calibration_max_tf_translation_error_m,
                max_rotation_error_deg=self.calibration_max_tf_rotation_error_deg,
            ):
                self.object_frame_tf_valid = False
                self.robot_pose_tf_valid = False
                self.tf_valid = False
                self.orbital_calibration_valid = False
                self.orbital_calibration_reasons = (
                    "TF map->camera no coincide con el manifiesto calibrado",
                )
                return None
        try:
            object_x, object_y, _object_z = rotate_and_translate_point(
                point_camera, camera_translation, camera_rotation
            )
        except ValueError:
            self.object_frame_tf_valid = False
            self.robot_pose_tf_valid = False
            self.tf_valid = False
            return None
        self.object_frame_tf_valid = True
        source = (
            "yolo26_external_rgbd_map"
            if self._uses_external_rgbd()
            else "yolo26_depth_camera_info_tf"
        )
        try:
            base_tf = self._lookup_transform(
                self.target_frame, self.base_frame, at_time=image_stamp
            )
        except TransformException:
            self.robot_pose_tf_valid = False
            self.tf_valid = False
            return self._build_map_localized_observation(
                detection,
                object_x=object_x,
                object_y=object_y,
                source=source,
            )
        if self._robot_pose_health_reason() is not None:
            self.robot_pose_tf_valid = False
            self.tf_valid = False
            return self._build_map_localized_observation(
                detection,
                object_x=object_x,
                object_y=object_y,
                source=source,
            )
        base_translation, base_rotation = _transform_values(base_tf)
        self.robot_pose_tf_valid = True
        self.tf_valid = True
        return self._build_localized_observation(
            detection,
            object_x=object_x,
            object_y=object_y,
            base_translation=base_translation,
            base_rotation=base_rotation,
            source=source,
        )

    def _localize_lidar(
        self, detection: Any, image_stamp_s: float | None
    ) -> LocalizedObservation | None:
        if (
            not self.lidar_enabled
            or not self.lidar_calibration_validated
            or self.latest_scan is None
            or self.intrinsics is None
            or not self._lidar_is_fresh()
            or self.latest_scan_stamp is None
            or not self._lidar_timestamps_synchronized(image_stamp_s)
        ):
            return None
        association = associate_bbox_with_scan(
            detection.bbox,
            self.intrinsics,
            self.latest_scan,
            camera_to_scan_yaw_rad=self.lidar_camera_to_scan_yaw_rad,
            min_window_rad=self.lidar_min_window_rad,
            max_window_rad=self.lidar_max_window_rad,
            min_samples=self.lidar_min_samples,
            max_mad_m=self.lidar_max_mad_m,
        )
        if association is None:
            return None
        try:
            scan_tf = self._lookup_transform(
                self.target_frame,
                self.latest_scan.frame_id,
                at_time=self.latest_scan_stamp,
            )
        except TransformException:
            self.object_frame_tf_valid = False
            self.robot_pose_tf_valid = False
            self.tf_valid = False
            return None
        scan_translation, scan_rotation = _transform_values(scan_tf)
        point_scan = (
            association.distance_m * math.cos(association.bearing_rad),
            association.distance_m * math.sin(association.bearing_rad),
            0.0,
        )
        try:
            object_x, object_y, _object_z = rotate_and_translate_point(
                point_scan, scan_translation, scan_rotation
            )
        except ValueError:
            self.object_frame_tf_valid = False
            self.robot_pose_tf_valid = False
            self.tf_valid = False
            return None
        self.object_frame_tf_valid = True
        try:
            base_tf = self._lookup_transform(
                self.target_frame,
                self.base_frame,
                at_time=self.latest_scan_stamp,
            )
        except TransformException:
            self.robot_pose_tf_valid = False
            self.tf_valid = False
            return self._build_map_localized_observation(
                detection,
                object_x=object_x,
                object_y=object_y,
                source="yolo26_lidar_fusion",
            )
        if self._robot_pose_health_reason() is not None:
            self.robot_pose_tf_valid = False
            self.tf_valid = False
            return self._build_map_localized_observation(
                detection,
                object_x=object_x,
                object_y=object_y,
                source="yolo26_lidar_fusion",
            )
        base_translation, base_rotation = _transform_values(base_tf)
        self.robot_pose_tf_valid = True
        self.tf_valid = True
        return self._build_localized_observation(
            detection,
            object_x=object_x,
            object_y=object_y,
            base_translation=base_translation,
            base_rotation=base_rotation,
            source="yolo26_lidar_fusion",
        )

    def _localize(
        self,
        detection: Any,
        camera_frame: str,
        image_stamp: Time | None,
        image_stamp_s: float | None,
    ) -> LocalizedObservation | None:
        depth_observation = self._localize_depth(
            detection, camera_frame, image_stamp, image_stamp_s
        )
        if self._uses_external_rgbd():
            return depth_observation
        return depth_observation or self._localize_lidar(detection, image_stamp_s)

    def _publish_annotated_image(
        self, image: Any, detections: list[Any], source_msg: Any
    ) -> None:
        if self.annotated_publisher is None:
            return
        try:
            annotated = annotate_detections_bgr(image, detections)
            output = bgr_to_ros_image(
                annotated,
                message_type=Image,
                header=source_msg.header,
            )
            self.annotated_publisher.publish(output)
            self.last_visualization_error = None
        except Exception as exc:
            error = f"imagen anotada no disponible: {exc}"
            if error != self.last_visualization_error:
                self.get_logger().warning(error)
            self.last_visualization_error = error

    def _on_image(self, msg: Any) -> None:
        now_s = self._now_s()
        if not self.rate_limiter.should_process(now_s):
            return
        self.last_frame_time_s = now_s
        self.frame_times.append(now_s)
        try:
            image = color_image_to_bgr(msg)
            detections = self.backend.detect(image)
            detections = [
                replace(item, color=item.color or estimate_color_bgr(image, item.bbox))
                for item in detections
            ]
            self.detector_alive = True
            self.last_error = None
        except Exception as exc:
            self.detector_alive = False
            self.last_error = f"deteccion fallida: {exc}"
            self.get_logger().error(self.last_error)
            return

        self._publish_annotated_image(image, detections, msg)
        updated_at = self._iso_now()
        camera_frame = self.camera_frame_override or str(msg.header.frame_id)
        try:
            image_stamp = Time.from_msg(msg.header.stamp)
            image_stamp_s = image_stamp.nanoseconds / 1e9
            if not _valid_sensor_timestamp(image_stamp_s):
                raise ValueError("RGB sin timestamp de adquisicion valido")
            self.last_image_stamp_s = image_stamp_s
        except (AttributeError, TypeError, ValueError):
            image_stamp = None
            self.last_image_stamp_s = None
        localized: list[LocalizedObservation] = []
        unlocalized = []
        for detection in detections:
            observation = self._localize(
                detection, camera_frame, image_stamp, self.last_image_stamp_s
            )
            if observation is None:
                unlocalized.append(detection)
            else:
                localized.append(observation)
        if localized:
            objects = self.registry.update(
                localized, now_s=now_s, captured_at=updated_at
            )
            current_track_cycle: int | None = self.registry.update_cycle
        else:
            objects = self.registry.snapshot(now_s=now_s)
            current_track_cycle = None
        if objects:
            observation_sources = {item.source for item in localized}
            registry_source = (
                f"{next(iter(observation_sources))}_registry"
                if len(observation_sources) == 1
                else "yolo26_spatial_fusion_registry"
            )
            inventory = build_mixed_inventory(
                objects,
                unlocalized,
                updated_at=updated_at,
                source=registry_source,
            )
            distances = [
                item.distance_m for item in objects if item.distance_m is not None
            ]
            self.last_nearest_distance_m = min(distances) if distances else None
        else:
            inventory = build_2d_inventory(
                unlocalized,
                updated_at=updated_at,
                source="yolo26_perception_2d",
            )
            self.last_nearest_distance_m = None
        self.last_detection_count = len(detections)
        self.last_max_confidence = max(
            (item.confidence for item in detections), default=0.0
        )
        out = String()
        out.data = json.dumps(
            inventory_payload_with_freshness(
                inventory,
                tracked_freshness=self.registry.freshness_by_object_id(
                    now_s=now_s,
                    current_cycle=current_track_cycle,
                ),
                captured_at=updated_at,
            ),
            ensure_ascii=False,
            sort_keys=True,
        )
        self.inventory_publisher.publish(out)

    def _current_fps(self) -> float:
        if len(self.frame_times) < 2:
            return 0.0
        elapsed = self.frame_times[-1] - self.frame_times[0]
        return 0.0 if elapsed <= 0.0 else (len(self.frame_times) - 1) / elapsed

    def _publish_health(self) -> None:
        now_s = self._now_s()
        robot_pose_health_reason = self._robot_pose_health_reason(now_s)
        age = (
            None
            if self.last_frame_time_s is None
            else max(0.0, now_s - self.last_frame_time_s)
        )
        depth_age = (
            None
            if self.latest_depth_time_s is None
            else max(0.0, now_s - self.latest_depth_time_s)
        )
        scan_age = (
            None
            if self.latest_scan_time_s is None
            else max(0.0, now_s - self.latest_scan_time_s)
        )
        depth_fresh = self._depth_is_fresh(now_s)
        depth_valid = depth_fresh and self._depth_timestamps_synchronized()
        lidar_valid = (
            self.lidar_enabled
            and self.lidar_calibration_validated
            and self._lidar_is_fresh(now_s)
            and self._lidar_timestamps_synchronized()
        )
        inputs = PerceptionInputs(
            model_loaded=bool(self.backend.is_ready()),
            detector_alive=self.detector_alive,
            last_frame_age_s=age,
            max_frame_age_s=self.max_frame_age_s,
            detection_count=self.last_detection_count,
            fps=self._current_fps(),
            min_fps=self.min_fps,
            max_confidence=self.last_max_confidence,
            min_confidence=self.min_confidence,
            calibration_valid=self.intrinsics is not None
            and (
                (
                    self.depth_aligned
                    and (
                        not self._uses_external_rgbd() or self.orbital_calibration_valid
                    )
                )
                or self.lidar_calibration_validated
            ),
            tf_valid=self.tf_valid,
            depth_valid=depth_valid or lidar_valid,
            nearest_distance_m=self.last_nearest_distance_m,
            min_safe_distance_m=self.min_safe_distance_m,
        )
        snapshot = build_health_snapshot(
            inputs,
            updated_at=self._iso_now(),
            backend_name=getattr(self.backend, "name", self.backend_name),
            profile=self.profile,
        )
        if self.last_error:
            snapshot["last_error"] = self.last_error
        identity = getattr(self.backend, "identity", None)
        snapshot["model_identity"] = (
            identity()
            if callable(identity)
            else {
                "model_profile": getattr(self.backend, "name", self.backend_name),
                "weights_filename": None,
                "weights_sha256": None,
                "device": None,
                "image_size": None,
            }
        )
        snapshot["visualization"] = {
            "annotated_enabled": self.annotated_enabled,
            "annotated_topic": (
                str(
                    getattr(
                        self.annotated_publisher,
                        "topic_name",
                        PERCEPTION_ANNOTATED_IMAGE_TOPIC,
                    )
                )
                if self.annotated_publisher is not None
                else None
            ),
            "last_error": self.last_visualization_error,
        }
        snapshot["temporal_stability_gate"] = {
            "required": self.registry.temporal_stability_required,
            "min_consecutive_valid_observations": (
                self.registry.min_consecutive_valid_observations
            ),
            "min_observation_span_s": self.registry.min_observation_span_s,
            "max_position_spread_m": self.registry.max_position_spread_m,
            "min_track_confidence": self.registry.min_track_confidence,
        }
        snapshot["spatial_sources"] = {
            "depth": {
                "source_mode": self.camera_source_mode,
                "aligned": self.depth_aligned,
                "fresh": depth_fresh,
                "age_seconds": depth_age,
                "image_depth_delta_seconds": self._depth_pair_delta_s(),
                "timestamps_synchronized": self._depth_timestamps_synchronized(),
                "external_calibration_valid": self.orbital_calibration_valid,
                "external_calibration_reasons": list(self.orbital_calibration_reasons),
                "object_frame_tf_valid": self.object_frame_tf_valid,
                "robot_pose_tf_valid": self.robot_pose_tf_valid,
                "robot_pose_health_required": self.robot_pose_health_required,
                "robot_pose_health_ready": robot_pose_health_reason is None,
                "robot_pose_health_reason": robot_pose_health_reason,
                "robot_pose_health_topic": (
                    self.robot_pose_health_topic
                    if self.robot_pose_health_required
                    else None
                ),
                "approach_goals_available": self.tf_valid,
                "camera_alias": (
                    self.camera_alias if self._uses_external_rgbd() else None
                ),
                "frame_id": (
                    self.orbital_calibration.camera_frame
                    if self._uses_external_rgbd()
                    and self.orbital_calibration is not None
                    else self.camera_frame_override or None
                ),
                "map_revision": (
                    self.map_revision if self._uses_external_rgbd() else None
                ),
            },
            "lidar": {
                "enabled": self.lidar_enabled,
                "calibration_validated": self.lidar_calibration_validated,
                "fresh": lidar_valid,
                "age_seconds": scan_age,
                "image_scan_delta_seconds": self._lidar_pair_delta_s(),
                "timestamps_synchronized": self._lidar_timestamps_synchronized(),
                "frame_id": self.latest_scan.frame_id if self.latest_scan else None,
            },
        }
        out = String()
        out.data = health_to_json(snapshot)
        self.health_publisher.publish(out)


def main(args: Any = None) -> None:  # pragma: no cover - requiere ROS
    if not _ROS_AVAILABLE:
        raise RuntimeError("rclpy no esta disponible. Este nodo requiere ROS 2.")
    rclpy.init(args=args)
    node = Yolo26PerceptionNode()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":  # pragma: no cover
    main()
