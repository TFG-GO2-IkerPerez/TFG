"""Read-only orbital ArUco bridge for a measured Go2 marker panel.

The node consumes an external RGB camera and ``CameraInfo``, validates several
rigid markers attached to the robot, and publishes only a fresh candidate
``map -> go2_orbital_base`` TF when all visible marker estimates agree.  It has
no Go2 SDK clients, action clients, services, velocity publishers, planners, or
task-manager integration.  A candidate pose remains observation evidence until
a later, explicit lab validation connects it to the independent motion gates.
"""

from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from pathlib import Path
import time
from typing import Any, Mapping, Sequence

from .image_conversion import color_image_to_bgr
from .orbital_aruco_pose import (
    ArucoMarkerCandidate,
    OrbitalArucoPanelConfig,
    OrbitalArucoPoseError,
    Transform3D,
    consensus_map_T_base,
    parse_orbital_aruco_panel_config,
)


ORBITAL_BASE_POSE_HEALTH_TOPIC = "/tfg/perception/orbital_base_pose_health"
_RESERVED_VENDOR_BASE_FRAMES = frozenset({"base", "base_link", "base_footprint"})


def load_orbital_aruco_panel_config(path: str | Path) -> OrbitalArucoPanelConfig:
    """Load a concrete JSON panel geometry; templates and disabled files fail closed."""

    config_path = Path(path).expanduser()
    try:
        raw = json.loads(config_path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise OrbitalArucoPoseError(
            "cannot read orbital ArUco panel configuration"
        ) from exc
    except json.JSONDecodeError as exc:
        raise OrbitalArucoPoseError(
            "orbital ArUco panel configuration is not valid JSON"
        ) from exc
    if not isinstance(raw, Mapping):
        raise OrbitalArucoPoseError(
            "orbital ArUco panel configuration must be an object"
        )
    return parse_orbital_aruco_panel_config(raw)


def validate_output_base_frame(
    frame: str, *, allow_vendor_base_frame: bool = False
) -> str:
    """Reject direct publication into a vendor base frame unless explicitly opted in."""

    normalized = str(frame or "").strip()
    if not normalized:
        raise OrbitalArucoPoseError("orbital base output frame must not be empty")
    if (
        normalized.casefold() in _RESERVED_VENDOR_BASE_FRAMES
        and not allow_vendor_base_frame
    ):
        raise OrbitalArucoPoseError(
            "refusing to publish an unvalidated orbital estimate into a vendor base frame"
        )
    return normalized


def rotation_matrix_to_quaternion(
    rotation: Sequence[Sequence[float]],
) -> tuple[float, float, float, float]:
    """Convert a finite 3x3 rotation matrix to a normalized XYZW quaternion."""

    try:
        matrix = tuple(tuple(float(value) for value in row) for row in rotation)
    except (TypeError, ValueError) as exc:
        raise OrbitalArucoPoseError("ArUco rotation matrix must be numeric") from exc
    if len(matrix) != 3 or any(len(row) != 3 for row in matrix):
        raise OrbitalArucoPoseError("ArUco rotation matrix must be 3x3")
    if not all(math.isfinite(value) for row in matrix for value in row):
        raise OrbitalArucoPoseError("ArUco rotation matrix must be finite")

    m00, m01, m02 = matrix[0]
    m10, m11, m12 = matrix[1]
    m20, m21, m22 = matrix[2]
    trace = m00 + m11 + m22
    if trace > 0.0:
        scale = math.sqrt(trace + 1.0) * 2.0
        qw = 0.25 * scale
        qx = (m21 - m12) / scale
        qy = (m02 - m20) / scale
        qz = (m10 - m01) / scale
    elif m00 > m11 and m00 > m22:
        scale = math.sqrt(max(0.0, 1.0 + m00 - m11 - m22)) * 2.0
        if scale == 0.0:
            raise OrbitalArucoPoseError("ArUco rotation matrix is degenerate")
        qw = (m21 - m12) / scale
        qx = 0.25 * scale
        qy = (m01 + m10) / scale
        qz = (m02 + m20) / scale
    elif m11 > m22:
        scale = math.sqrt(max(0.0, 1.0 + m11 - m00 - m22)) * 2.0
        if scale == 0.0:
            raise OrbitalArucoPoseError("ArUco rotation matrix is degenerate")
        qw = (m02 - m20) / scale
        qx = (m01 + m10) / scale
        qy = 0.25 * scale
        qz = (m12 + m21) / scale
    else:
        scale = math.sqrt(max(0.0, 1.0 + m22 - m00 - m11)) * 2.0
        if scale == 0.0:
            raise OrbitalArucoPoseError("ArUco rotation matrix is degenerate")
        qw = (m10 - m01) / scale
        qx = (m02 + m20) / scale
        qy = (m12 + m21) / scale
        qz = 0.25 * scale
    return Transform3D((0.0, 0.0, 0.0), (qx, qy, qz, qw)).rotation_xyzw


def _health_payload(
    *,
    panel: OrbitalArucoPanelConfig,
    available: bool,
    fresh: bool,
    age_s: float | None,
    reason: str,
    marker_ids: Sequence[int] = (),
    candidate_count: int = 0,
    translation_spread_m: float | None = None,
    rotation_spread_deg: float | None = None,
) -> dict[str, object]:
    """Build a UI-readable health record with an explicit non-actuating scope."""

    return {
        "schema": "tfg.perception.orbital_base_pose_health.v1",
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "available": available,
        "fresh": fresh,
        "age_s": age_s,
        "reason": reason,
        "map_frame": panel.map_frame,
        "camera_frame": panel.camera_frame,
        "candidate_base_frame": panel.base_frame,
        "marker_ids": list(marker_ids),
        "candidate_count": candidate_count,
        "translation_spread_m": translation_spread_m,
        "rotation_spread_deg": rotation_spread_deg,
        "motion_authority": "none",
    }


try:  # pragma: no cover - depends on a ROS desktop host
    import rclpy
    from geometry_msgs.msg import TransformStamped
    from rclpy.duration import Duration
    from rclpy.node import Node
    from rclpy.qos import qos_profile_sensor_data
    from rclpy.time import Time
    from sensor_msgs.msg import CameraInfo, Image
    from std_msgs.msg import String
    from tf2_ros import (
        Buffer,
        TransformBroadcaster,
        TransformException,
        TransformListener,
    )

    _ROS_AVAILABLE = True
except Exception:  # pragma: no cover - supports offline unit tests
    rclpy = None  # type: ignore[assignment]
    Node = object  # type: ignore[assignment,misc]
    CameraInfo = Image = String = TransformStamped = Any  # type: ignore[assignment,misc]
    TransformException = RuntimeError
    _ROS_AVAILABLE = False


class OrbitalArucoBasePoseNode(
    Node
):  # pragma: no cover - requires ROS and a calibrated camera
    """Publish a fresh, consensus-checked non-actuating orbital pose candidate."""

    def __init__(self) -> None:
        if not _ROS_AVAILABLE:
            raise RuntimeError(
                "ROS 2 is unavailable; orbital ArUco pose node cannot start"
            )
        super().__init__("orbital_aruco_base_pose")
        self._declare_parameters()
        config_path = str(self.get_parameter("config.path").value).strip()
        if not config_path:
            raise ValueError(
                "config.path must point to an accepted private ArUco panel JSON"
            )
        self.panel = load_orbital_aruco_panel_config(config_path)
        self.panel = OrbitalArucoPanelConfig(
            map_frame=self.panel.map_frame,
            camera_frame=self.panel.camera_frame,
            base_frame=validate_output_base_frame(
                self.panel.base_frame,
                allow_vendor_base_frame=bool(
                    self.get_parameter("allow_vendor_base_frame").value
                ),
            ),
            markers=self.panel.markers,
        )
        self.min_markers = int(self.get_parameter("consensus.min_markers").value)
        self.max_translation_spread_m = float(
            self.get_parameter("consensus.max_translation_spread_m").value
        )
        self.max_rotation_spread_deg = float(
            self.get_parameter("consensus.max_rotation_spread_deg").value
        )
        self.max_age_s = float(self.get_parameter("freshness.max_age_s").value)
        if self.min_markers < 2:
            raise ValueError("consensus.min_markers must be at least 2")
        if self.max_translation_spread_m <= 0.0 or self.max_rotation_spread_deg <= 0.0:
            raise ValueError("consensus spread limits must be positive")
        if self.max_age_s <= 0.0:
            raise ValueError("freshness.max_age_s must be positive")

        self.cv2, self.numpy = self._load_cv2()
        self._aruco_dictionary, self._aruco_parameters, self._aruco_detector = (
            self._build_aruco_detector()
        )
        self.camera_matrix: Any | None = None
        self.distortion: Any | None = None
        self.last_reason = "waiting for CameraInfo"
        self.last_accepted_monotonic: float | None = None
        self.last_marker_ids: tuple[int, ...] = ()
        self.last_candidate_count = 0
        self.last_translation_spread_m: float | None = None
        self.last_rotation_spread_deg: float | None = None

        self.tf_buffer = Buffer(cache_time=Duration(seconds=5.0))
        self.tf_listener = TransformListener(self.tf_buffer, self)
        self.tf_broadcaster = TransformBroadcaster(self)
        self.health_publisher = self.create_publisher(
            String, ORBITAL_BASE_POSE_HEALTH_TOPIC, 10
        )
        self.camera_info_subscription = self.create_subscription(
            CameraInfo,
            str(self.get_parameter("topics.camera_info").value),
            self._on_camera_info,
            qos_profile_sensor_data,
        )
        self.image_subscription = self.create_subscription(
            Image,
            str(self.get_parameter("topics.image").value),
            self._on_image,
            qos_profile_sensor_data,
        )
        self.health_timer = self.create_timer(0.5, self._publish_health)
        self.get_logger().info(
            "Orbital ArUco pose candidate ready: read-only, no command or navigation publishers."
        )

    def _declare_parameters(self) -> None:
        for name, value in {
            "config.path": "",
            "topics.image": "/tfg/orbital/color/image_raw",
            "topics.camera_info": "/tfg/orbital/color/camera_info",
            "consensus.min_markers": 2,
            "consensus.max_translation_spread_m": 0.08,
            "consensus.max_rotation_spread_deg": 5.0,
            "freshness.max_age_s": 0.75,
            "allow_vendor_base_frame": False,
        }.items():
            self.declare_parameter(name, value)

    @staticmethod
    def _load_cv2() -> tuple[Any, Any]:
        try:
            import cv2
            import numpy as np
        except ImportError as exc:
            raise RuntimeError("OpenCV with ArUco and NumPy are required") from exc
        if not hasattr(cv2, "aruco"):
            raise RuntimeError("OpenCV build does not expose cv2.aruco")
        return cv2, np

    def _build_aruco_detector(self) -> tuple[Any, Any, Any | None]:
        aruco = self.cv2.aruco
        dictionary_id = getattr(aruco, "DICT_4X4_50", None)
        if dictionary_id is None:
            raise RuntimeError("OpenCV ArUco DICT_4X4_50 is unavailable")
        get_dictionary = getattr(aruco, "getPredefinedDictionary", None) or getattr(
            aruco, "Dictionary_get", None
        )
        if get_dictionary is None:
            raise RuntimeError("OpenCV ArUco dictionary API is unavailable")
        dictionary = get_dictionary(dictionary_id)
        parameters = (
            aruco.DetectorParameters()
            if hasattr(aruco, "DetectorParameters")
            else aruco.DetectorParameters_create()
        )
        detector = (
            aruco.ArucoDetector(dictionary, parameters)
            if hasattr(aruco, "ArucoDetector")
            else None
        )
        return dictionary, parameters, detector

    def _on_camera_info(self, msg: Any) -> None:
        frame_id = str(getattr(getattr(msg, "header", None), "frame_id", "")).strip()
        if frame_id != self.panel.camera_frame:
            self.camera_matrix = None
            self.distortion = None
            self.last_reason = (
                "CameraInfo frame does not match the accepted orbital panel"
            )
            return
        try:
            matrix = self.numpy.asarray(
                tuple(float(value) for value in msg.k), dtype=float
            ).reshape(3, 3)
            distortion = self.numpy.asarray(
                tuple(float(value) for value in msg.d), dtype=float
            )
            if (
                not self.numpy.isfinite(matrix).all()
                or matrix[0, 0] <= 0.0
                or matrix[1, 1] <= 0.0
            ):
                raise ValueError("invalid intrinsics")
        except (AttributeError, TypeError, ValueError):
            self.camera_matrix = None
            self.distortion = None
            self.last_reason = "CameraInfo intrinsics are invalid"
            return
        self.camera_matrix = matrix
        self.distortion = distortion
        self.last_reason = "waiting for a fresh image with the rigid marker panel"

    def _detect_markers(self, image_bgr: Any) -> tuple[Any, Any]:
        gray = self.cv2.cvtColor(image_bgr, self.cv2.COLOR_BGR2GRAY)
        if self._aruco_detector is not None:
            corners, ids, _rejected = self._aruco_detector.detectMarkers(gray)
        else:
            corners, ids, _rejected = self.cv2.aruco.detectMarkers(
                gray, self._aruco_dictionary, parameters=self._aruco_parameters
            )
        return corners, ids

    def _camera_T_marker(self, corner: Any, marker_size_m: float) -> Transform3D:
        rvecs, tvecs, _object_points = self.cv2.aruco.estimatePoseSingleMarkers(
            [corner], marker_size_m, self.camera_matrix, self.distortion
        )
        rvec = self.numpy.asarray(rvecs, dtype=float).reshape(-1)
        tvec = self.numpy.asarray(tvecs, dtype=float).reshape(-1)
        if (
            rvec.size < 3
            or tvec.size < 3
            or not self.numpy.isfinite(rvec[:3]).all()
            or not self.numpy.isfinite(tvec[:3]).all()
        ):
            raise OrbitalArucoPoseError("OpenCV returned an invalid ArUco pose")
        rotation_matrix, _jacobian = self.cv2.Rodrigues(rvec[:3])
        return Transform3D(
            tuple(float(value) for value in tvec[:3]),
            rotation_matrix_to_quaternion(rotation_matrix),
        )

    @staticmethod
    def _transform_from_message(transform: Any) -> Transform3D:
        return Transform3D(
            (
                float(transform.transform.translation.x),
                float(transform.transform.translation.y),
                float(transform.transform.translation.z),
            ),
            (
                float(transform.transform.rotation.x),
                float(transform.transform.rotation.y),
                float(transform.transform.rotation.z),
                float(transform.transform.rotation.w),
            ),
        )

    def _map_T_camera(self, stamp: Any) -> Transform3D:
        transform = self.tf_buffer.lookup_transform(
            self.panel.map_frame,
            self.panel.camera_frame,
            stamp,
            timeout=Duration(seconds=0.15),
        )
        return self._transform_from_message(transform)

    def _on_image(self, msg: Any) -> None:
        if self.camera_matrix is None or self.distortion is None:
            return
        frame_id = str(getattr(getattr(msg, "header", None), "frame_id", "")).strip()
        if frame_id != self.panel.camera_frame:
            self.last_reason = "image frame does not match the accepted orbital panel"
            return
        try:
            stamp = Time.from_msg(msg.header.stamp)
            if stamp.nanoseconds <= 0:
                raise ValueError("image has no acquisition timestamp")
            image = color_image_to_bgr(msg)
            corners, ids = self._detect_markers(image)
            if ids is None or not len(corners):
                self.last_reason = "no configured ArUco marker is visible"
                return
            map_T_camera = self._map_T_camera(stamp)
        except (
            AttributeError,
            TypeError,
            ValueError,
            TransformException,
            OrbitalArucoPoseError,
        ) as exc:
            self.last_reason = f"orbital base pose unavailable: {exc}"
            return
        except (
            Exception
        ) as exc:  # noqa: BLE001 - a malformed image must leave a visible fail-closed state
            self.last_reason = (
                f"orbital base pose unavailable: image processing failed: {exc}"
            )
            return

        candidates: list[ArucoMarkerCandidate] = []
        invalid_observations: list[str] = []
        for index, raw_id in enumerate(ids):
            try:
                marker_values = self.numpy.asarray(raw_id, dtype=int).reshape(-1)
                if marker_values.size != 1:
                    invalid_observations.append("invalid marker id shape")
                    continue
                marker = self.panel.marker_by_id(int(marker_values[0]))
                if marker is None:
                    continue
                candidates.append(
                    ArucoMarkerCandidate.from_chain(
                        marker_id=marker.marker_id,
                        map_T_camera=map_T_camera,
                        camera_T_marker=self._camera_T_marker(
                            corners[index], marker.marker_size_m
                        ),
                        marker_T_base=marker.marker_T_base,
                    )
                )
            except (
                Exception
            ) as exc:  # noqa: BLE001 - OpenCV input faults must not kill this read-only node
                invalid_observations.append(str(exc))
                continue
        try:
            consensus = consensus_map_T_base(
                candidates,
                min_markers=self.min_markers,
                max_translation_spread_m=self.max_translation_spread_m,
                max_rotation_spread_deg=self.max_rotation_spread_deg,
            )
        except OrbitalArucoPoseError as exc:
            detail = f"; {invalid_observations[0]}" if invalid_observations else ""
            self.last_reason = f"orbital base pose rejected: {exc}{detail}"
            self.last_candidate_count = len(candidates)
            return

        transform = TransformStamped()
        transform.header.stamp = msg.header.stamp
        transform.header.frame_id = self.panel.map_frame
        transform.child_frame_id = self.panel.base_frame
        transform.transform.translation.x = consensus.map_T_base.translation_m[0]
        transform.transform.translation.y = consensus.map_T_base.translation_m[1]
        transform.transform.translation.z = consensus.map_T_base.translation_m[2]
        transform.transform.rotation.x = consensus.map_T_base.rotation_xyzw[0]
        transform.transform.rotation.y = consensus.map_T_base.rotation_xyzw[1]
        transform.transform.rotation.z = consensus.map_T_base.rotation_xyzw[2]
        transform.transform.rotation.w = consensus.map_T_base.rotation_xyzw[3]
        try:
            self.tf_broadcaster.sendTransform(transform)
        except (
            Exception
        ) as exc:  # noqa: BLE001 - a TF transport fault must preserve a fail-closed health state
            self.last_reason = (
                f"orbital base pose unavailable: TF broadcast failed: {exc}"
            )
            return
        self.last_accepted_monotonic = time.monotonic()
        self.last_marker_ids = consensus.marker_ids
        self.last_candidate_count = consensus.metrics.candidate_count
        self.last_translation_spread_m = consensus.metrics.translation_spread_m
        self.last_rotation_spread_deg = consensus.metrics.rotation_spread_deg
        self.last_reason = "fresh multi-marker orbital pose candidate"

    def _publish_health(self) -> None:
        age_s = (
            None
            if self.last_accepted_monotonic is None
            else max(0.0, time.monotonic() - self.last_accepted_monotonic)
        )
        fresh = age_s is not None and age_s <= self.max_age_s
        payload = _health_payload(
            panel=self.panel,
            available=fresh,
            fresh=fresh,
            age_s=age_s,
            reason=self.last_reason,
            marker_ids=self.last_marker_ids,
            candidate_count=self.last_candidate_count,
            translation_spread_m=self.last_translation_spread_m,
            rotation_spread_deg=self.last_rotation_spread_deg,
        )
        message = String()
        message.data = json.dumps(payload, ensure_ascii=True, sort_keys=True)
        self.health_publisher.publish(message)


def main() -> None:  # pragma: no cover - requires ROS and physical panel
    if not _ROS_AVAILABLE:
        raise RuntimeError("ROS 2 is unavailable; cannot start orbital ArUco pose node")
    rclpy.init(args=None)
    node: OrbitalArucoBasePoseNode | None = None
    try:
        node = OrbitalArucoBasePoseNode()
        rclpy.spin(node)
    finally:
        if node is not None:
            node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()
