from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np

from perception_bridge.contracts import BoundingBox2D, CameraIntrinsics, Detection2D
from perception_bridge.yolo26_perception_node import (
    TransformException,
    Yolo26PerceptionNode,
    depth_timestamps_synchronized,
    orbital_base_pose_health_reason,
)


def _transform() -> SimpleNamespace:
    return SimpleNamespace(
        transform=SimpleNamespace(
            translation=SimpleNamespace(x=0.0, y=0.0, z=0.0),
            rotation=SimpleNamespace(x=0.0, y=0.0, z=0.0, w=1.0),
        )
    )


def _node(*, depth_stamp_s: float) -> Yolo26PerceptionNode:
    node = object.__new__(Yolo26PerceptionNode)
    node.depth_aligned = True
    node.latest_depth = np.full((20, 20), 2.0, dtype=np.float32)
    node.latest_depth_stamp_s = depth_stamp_s
    node.intrinsics = CameraIntrinsics(100, 100, 10, 10, 20, 20)
    node.max_image_depth_delta_s = 0.2
    node.target_frame = "map"
    node.base_frame = "base_link"
    node.stand_off_m = 0.55
    node.tf_valid = False
    node._depth_is_fresh = Mock(return_value=True)
    node._lookup_transform = Mock(side_effect=[_transform(), _transform()])
    node._build_localized_observation = Mock(return_value=object())
    return node


def _detection() -> Detection2D:
    return Detection2D("bottle", 0.9, BoundingBox2D(5, 5, 15, 15))


def test_depth_alignment_requires_valid_synchronized_acquisition_timestamps() -> None:
    assert depth_timestamps_synchronized(10.0, 10.2, max_delta_s=0.2)
    assert not depth_timestamps_synchronized(10.0, 10.21, max_delta_s=0.2)
    assert not depth_timestamps_synchronized(0.0, 0.0, max_delta_s=0.2)
    assert not depth_timestamps_synchronized(10.0, None, max_delta_s=0.2)


def test_depth_alignment_rejects_desynchronized_rgb_before_tf_lookup() -> None:
    node = _node(depth_stamp_s=10.3)

    observation = node._localize_depth(_detection(), "camera_color", object(), 10.0)

    assert observation is None
    node._lookup_transform.assert_not_called()


def test_depth_alignment_uses_rgb_acquisition_time_for_all_tf_lookups() -> None:
    node = _node(depth_stamp_s=10.1)
    image_stamp = object()

    observation = node._localize_depth(_detection(), "camera_color", image_stamp, 10.0)

    assert observation is not None
    assert node._lookup_transform.call_args_list == [
        (("map", "camera_color"), {"at_time": image_stamp}),
        (("map", "base_link"), {"at_time": image_stamp}),
    ]


def test_depth_alignment_keeps_map_localization_without_robot_pose() -> None:
    node = _node(depth_stamp_s=10.1)
    node._lookup_transform = Mock(
        side_effect=[_transform(), TransformException("base pose unavailable")]
    )
    image_stamp = object()

    observation = node._localize_depth(_detection(), "camera_color", image_stamp, 10.0)

    assert observation is not None
    assert observation.frame_id == "map"
    assert observation.distance_m is None
    assert observation.bearing_deg is None
    assert observation.approach_goal == {}
    assert observation.robot_pose_ready is False
    assert node.object_frame_tf_valid is True
    assert node.robot_pose_tf_valid is False
    assert node.tf_valid is False


def test_orbital_base_health_is_required_before_a_candidate_frame_can_approach() -> (
    None
):
    node = _node(depth_stamp_s=10.1)
    node.base_frame = "go2_orbital_base"
    node.robot_pose_health_required = True
    node.robot_pose_health_max_age_s = 1.0
    node.robot_pose_health_payload = None
    node.robot_pose_health_received_at_s = None
    node._now_s = Mock(return_value=10.0)
    map_only = object()
    node._build_map_localized_observation = Mock(return_value=map_only)
    image_stamp = object()

    observation = node._localize_depth(_detection(), "camera_color", image_stamp, 10.0)

    assert observation is map_only
    assert node._lookup_transform.call_args_list == [
        (("map", "camera_color"), {"at_time": image_stamp}),
        (("map", "go2_orbital_base"), {"at_time": image_stamp}),
    ]
    assert node.robot_pose_tf_valid is False
    assert node.tf_valid is False


def test_orbital_base_health_contract_rejects_stale_or_wrong_pose_evidence() -> None:
    payload = {
        "schema": "tfg.perception.orbital_base_pose_health.v1",
        "candidate_base_frame": "go2_orbital_base",
        "motion_authority": "none",
        "available": True,
        "fresh": True,
    }

    assert (
        orbital_base_pose_health_reason(
            payload,
            expected_base_frame="go2_orbital_base",
            received_age_s=0.2,
            max_age_s=1.0,
        )
        is None
    )
    assert "otro frame" in str(
        orbital_base_pose_health_reason(
            payload,
            expected_base_frame="base_link",
            received_age_s=0.2,
            max_age_s=1.0,
        )
    )
    assert "no fresco" in str(
        orbital_base_pose_health_reason(
            payload,
            expected_base_frame="go2_orbital_base",
            received_age_s=2.0,
            max_age_s=1.0,
        )
    )
