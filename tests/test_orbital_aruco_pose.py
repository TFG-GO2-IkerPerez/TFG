"""Unit tests for fail-closed, ROS-free orbital ArUco geometry contracts."""

from __future__ import annotations

import math

import pytest

from perception_bridge.orbital_aruco_pose import (
    ORBITAL_ARUCO_PANEL_SCHEMA,
    ArucoMarkerCandidate,
    OrbitalArucoPoseError,
    Transform3D,
    compose_transforms,
    consensus_map_T_base,
    inverse_transform,
    parse_orbital_aruco_panel_config,
)


def _identity() -> Transform3D:
    return Transform3D.identity()


def _candidate(
    marker_id: int, translation: tuple[float, float, float], yaw_deg: float = 0.0
) -> ArucoMarkerCandidate:
    half_yaw = math.radians(yaw_deg) / 2.0
    return ArucoMarkerCandidate(
        marker_id,
        Transform3D(translation, (0.0, 0.0, math.sin(half_yaw), math.cos(half_yaw))),
    )


def _valid_config() -> dict[str, object]:
    return {
        "schema": ORBITAL_ARUCO_PANEL_SCHEMA,
        "enabled": True,
        "map_frame": "map",
        "camera_frame": "orbital_camera_color_optical_frame",
        "base_frame": "base",
        "markers": [
            {
                "id": 42,
                "marker_size_m": 0.09,
                "marker_T_base": {
                    "translation_m": [0.12, 0.0, 0.18],
                    "rotation_xyzw": [0.0, 0.0, 0.0, 1.0],
                },
            },
            {
                "id": 43,
                "marker_size_m": 0.09,
                "marker_T_base": {
                    "translation_m": [0.12, 0.08, 0.18],
                    "rotation_xyzw": [0.0, 0.0, 0.0, 1.0],
                },
            },
        ],
    }


def test_compose_chain_and_inverse_known_transform() -> None:
    half_turn = math.pi / 4.0
    map_T_camera = Transform3D(
        (1.0, 2.0, 0.0), (0.0, 0.0, math.sin(half_turn), math.cos(half_turn))
    )
    camera_T_marker = Transform3D((1.0, 0.0, 0.0), (0.0, 0.0, 0.0, 1.0))
    marker_T_base = Transform3D((0.0, 0.5, 0.0), (0.0, 0.0, 0.0, 1.0))

    candidate = ArucoMarkerCandidate.from_chain(
        marker_id=7,
        map_T_camera=map_T_camera,
        camera_T_marker=camera_T_marker,
        marker_T_base=marker_T_base,
    )

    assert candidate.map_T_base.translation_m == pytest.approx((0.5, 3.0, 0.0))
    assert compose_transforms(
        candidate.map_T_base, inverse_transform(candidate.map_T_base)
    ).translation_m == pytest.approx((0.0, 0.0, 0.0))
    assert compose_transforms(
        candidate.map_T_base, inverse_transform(candidate.map_T_base)
    ).rotation_xyzw == pytest.approx((0.0, 0.0, 0.0, 1.0))


def test_consensus_uses_multiple_consistent_markers_and_reports_metrics() -> None:
    consensus = consensus_map_T_base(
        (
            _candidate(10, (1.00, 2.00, 0.20), 0.0),
            _candidate(11, (1.02, 2.01, 0.20), 0.8),
            _candidate(12, (0.99, 1.99, 0.21), -0.6),
        ),
        min_markers=3,
        max_translation_spread_m=0.05,
        max_rotation_spread_deg=2.0,
    )

    assert consensus.marker_ids == (10, 11, 12)
    assert consensus.map_T_base.translation_m == pytest.approx((1.0, 2.0, 0.2))
    assert consensus.metrics.candidate_count == 3
    assert consensus.metrics.translation_spread_m < 0.05
    assert consensus.metrics.rotation_spread_deg < 2.0


@pytest.mark.parametrize(
    ("candidates", "kwargs", "match"),
    [
        ((_candidate(1, (0.0, 0.0, 0.0)),), {"min_markers": 2}, "at least 2"),
        (
            (_candidate(1, (0.0, 0.0, 0.0)), _candidate(2, (0.2, 0.0, 0.0))),
            {"max_translation_spread_m": 0.05},
            "translation spread",
        ),
        (
            (_candidate(1, (0.0, 0.0, 0.0), 0.0), _candidate(2, (0.0, 0.0, 0.0), 20.0)),
            {"max_rotation_spread_deg": 5.0},
            "rotation spread",
        ),
    ],
)
def test_consensus_rejects_insufficient_or_inconsistent_evidence(
    candidates: tuple[ArucoMarkerCandidate, ...], kwargs: dict[str, object], match: str
) -> None:
    with pytest.raises(OrbitalArucoPoseError, match=match):
        consensus_map_T_base(candidates, **kwargs)


def test_transform_rejects_non_unit_quaternion() -> None:
    with pytest.raises(OrbitalArucoPoseError, match="unit quaternion"):
        Transform3D((0.0, 0.0, 0.0), (0.0, 0.0, 0.0, 2.0))


def test_parse_panel_config_accepts_explicit_rigid_geometry() -> None:
    parsed = parse_orbital_aruco_panel_config(_valid_config())

    assert parsed.map_frame == "map"
    assert parsed.camera_frame == "orbital_camera_color_optical_frame"
    assert parsed.marker_by_id(43) is not None
    assert parsed.marker_by_id(999) is None


@pytest.mark.parametrize(
    ("mutate", "match"),
    [
        (lambda config: config.update(enabled=False), "enabled=true"),
        (lambda config: config.update(map_frame="TODO"), "template or placeholder"),
        (
            lambda config: config["markers"].append(config["markers"][0].copy()),  # type: ignore[index,union-attr]
            "unique",
        ),
        (
            lambda config: config["markers"][0]["marker_T_base"].update(translation_m=[float("nan"), 0.0, 0.0]),  # type: ignore[index,union-attr]  # noqa: E501
            "finite",
        ),
    ],
)
def test_parse_panel_config_rejects_disabled_templates_duplicates_and_bad_geometry(
    mutate: object, match: str
) -> None:
    config = _valid_config()
    mutate(config)  # type: ignore[operator]
    with pytest.raises(OrbitalArucoPoseError, match=match):
        parse_orbital_aruco_panel_config(config)
