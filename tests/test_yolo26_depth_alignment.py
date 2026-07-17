from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np

from perception_bridge.contracts import BoundingBox2D, CameraIntrinsics, Detection2D
from perception_bridge.yolo26_perception_node import (
    Yolo26PerceptionNode,
    depth_timestamps_synchronized,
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
