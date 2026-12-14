"""Pure geometry contracts for an orbital ArUco pose bridge.

This module deliberately has no ROS, OpenCV, NumPy, file-system, or camera
dependencies.  A future runtime node is responsible for detecting tags and
obtaining TF samples; this module only validates the static panel definition,
composes the measured transforms, and decides whether multiple tag estimates
agree enough to publish a ``map -> base`` candidate.

No result from this module authorizes robot motion.  It is an input to the
existing independent perception, freshness, safety, and task-admission gates.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from statistics import median
from typing import Any, Mapping, Sequence


ORBITAL_ARUCO_PANEL_SCHEMA = "tfg.perception.orbital_aruco_panel.v1"
_UNIT_QUATERNION_TOLERANCE = 1e-6
_PLACEHOLDER_TOKENS = frozenset(
    {"todo", "tbd", "placeholder", "replace_me", "change_me", "example"}
)


class OrbitalArucoPoseError(ValueError):
    """Raised when a panel pose input is malformed or insufficiently consistent."""


def _finite_float(value: object, *, name: str) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise OrbitalArucoPoseError(f"{name} must be numeric") from exc
    if not math.isfinite(parsed):
        raise OrbitalArucoPoseError(f"{name} must be finite")
    return parsed


def _fixed_vector(value: object, *, length: int, name: str) -> tuple[float, ...]:
    if not isinstance(value, (list, tuple)) or len(value) != length:
        raise OrbitalArucoPoseError(f"{name} must contain exactly {length} values")
    return tuple(
        _finite_float(item, name=f"{name}[{index}]") for index, item in enumerate(value)
    )


def _required_mapping(value: object, *, name: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise OrbitalArucoPoseError(f"{name} must be an object")
    return value


def _required_frame(value: object, *, name: str) -> str:
    frame = str(value or "").strip()
    normalized = frame.casefold()
    if not frame:
        raise OrbitalArucoPoseError(f"{name} must not be empty")
    if normalized in _PLACEHOLDER_TOKENS or any(
        token in normalized for token in ("<", ">", "todo", "placeholder", "replace_")
    ):
        raise OrbitalArucoPoseError(f"{name} must not be a template or placeholder")
    return frame


def _quaternion_norm(rotation_xyzw: Sequence[float]) -> float:
    return math.sqrt(sum(component * component for component in rotation_xyzw))


def _normalize_quaternion(
    rotation_xyzw: Sequence[float],
) -> tuple[float, float, float, float]:
    norm = _quaternion_norm(rotation_xyzw)
    if not math.isfinite(norm) or norm <= 0.0:
        raise OrbitalArucoPoseError(
            "rotation_xyzw must be a non-zero finite quaternion"
        )
    if abs(norm - 1.0) > _UNIT_QUATERNION_TOLERANCE:
        raise OrbitalArucoPoseError("rotation_xyzw must be a unit quaternion")
    return tuple(component / norm for component in rotation_xyzw)  # type: ignore[return-value]


@dataclass(frozen=True)
class Transform3D:
    """Rigid parent-to-child transform using metres and an XYZW quaternion."""

    translation_m: tuple[float, float, float]
    rotation_xyzw: tuple[float, float, float, float]

    def __post_init__(self) -> None:
        translation = _fixed_vector(self.translation_m, length=3, name="translation_m")
        rotation = _fixed_vector(self.rotation_xyzw, length=4, name="rotation_xyzw")
        object.__setattr__(self, "translation_m", translation)
        object.__setattr__(self, "rotation_xyzw", _normalize_quaternion(rotation))

    @classmethod
    def identity(cls) -> "Transform3D":
        return cls((0.0, 0.0, 0.0), (0.0, 0.0, 0.0, 1.0))


def _quaternion_multiply(
    left: Sequence[float], right: Sequence[float]
) -> tuple[float, float, float, float]:
    lx, ly, lz, lw = left
    rx, ry, rz, rw = right
    return (
        lw * rx + lx * rw + ly * rz - lz * ry,
        lw * ry - lx * rz + ly * rw + lz * rx,
        lw * rz + lx * ry - ly * rx + lz * rw,
        lw * rw - lx * rx - ly * ry - lz * rz,
    )


def _rotate_vector(
    rotation_xyzw: Sequence[float], vector: Sequence[float]
) -> tuple[float, float, float]:
    x, y, z, w = rotation_xyzw
    vx, vy, vz = vector
    # Optimized q * (v, 0) * inverse(q), valid because q is unit length.
    tx = 2.0 * (y * vz - z * vy)
    ty = 2.0 * (z * vx - x * vz)
    tz = 2.0 * (x * vy - y * vx)
    return (
        vx + w * tx + (y * tz - z * ty),
        vy + w * ty + (z * tx - x * tz),
        vz + w * tz + (x * ty - y * tx),
    )


def compose_transforms(
    parent_T_child: Transform3D, child_T_grandchild: Transform3D
) -> Transform3D:
    """Return ``parent_T_grandchild`` for two adjacent rigid transforms."""

    if not isinstance(parent_T_child, Transform3D) or not isinstance(
        child_T_grandchild, Transform3D
    ):
        raise OrbitalArucoPoseError("both transforms must be Transform3D instances")
    rotated = _rotate_vector(
        parent_T_child.rotation_xyzw, child_T_grandchild.translation_m
    )
    translation = tuple(
        parent + child for parent, child in zip(parent_T_child.translation_m, rotated)
    )
    rotation = _quaternion_multiply(
        parent_T_child.rotation_xyzw, child_T_grandchild.rotation_xyzw
    )
    return Transform3D(translation, rotation)


def inverse_transform(transform: Transform3D) -> Transform3D:
    """Return the rigid inverse of ``transform``."""

    if not isinstance(transform, Transform3D):
        raise OrbitalArucoPoseError("transform must be a Transform3D instance")
    x, y, z, w = transform.rotation_xyzw
    inverse_rotation = (-x, -y, -z, w)
    inverse_translation = _rotate_vector(
        inverse_rotation, tuple(-component for component in transform.translation_m)
    )
    return Transform3D(inverse_translation, inverse_rotation)


def _translation_distance_m(left: Transform3D, right: Transform3D) -> float:
    return math.sqrt(
        sum(
            (first - second) ** 2
            for first, second in zip(left.translation_m, right.translation_m)
        )
    )


def _rotation_distance_deg(left: Transform3D, right: Transform3D) -> float:
    dot = abs(
        sum(
            first * second
            for first, second in zip(left.rotation_xyzw, right.rotation_xyzw)
        )
    )
    dot = min(1.0, max(-1.0, dot))
    return math.degrees(2.0 * math.acos(dot))


@dataclass(frozen=True)
class ArucoMarkerCandidate:
    """One independent ``map -> base`` estimate produced by a visible tag."""

    marker_id: int
    map_T_base: Transform3D

    def __post_init__(self) -> None:
        if (
            isinstance(self.marker_id, bool)
            or not isinstance(self.marker_id, int)
            or self.marker_id < 0
        ):
            raise OrbitalArucoPoseError("marker_id must be a non-negative integer")
        if not isinstance(self.map_T_base, Transform3D):
            raise OrbitalArucoPoseError("map_T_base must be a Transform3D instance")

    @classmethod
    def from_chain(
        cls,
        *,
        marker_id: int,
        map_T_camera: Transform3D,
        camera_T_marker: Transform3D,
        marker_T_base: Transform3D,
    ) -> "ArucoMarkerCandidate":
        """Compose ``map -> camera -> marker -> base`` for one marker detection."""

        return cls(
            marker_id=marker_id,
            map_T_base=compose_transforms(
                compose_transforms(map_T_camera, camera_T_marker), marker_T_base
            ),
        )


@dataclass(frozen=True)
class ArucoConsensusMetrics:
    """Metrics retained with a consensus so a runtime can expose its evidence."""

    candidate_count: int
    marker_ids: tuple[int, ...]
    translation_spread_m: float
    rotation_spread_deg: float


@dataclass(frozen=True)
class ArucoPoseConsensus:
    """A bounded-consistency map-to-base estimate, never a motion authorization."""

    map_T_base: Transform3D
    marker_ids: tuple[int, ...]
    metrics: ArucoConsensusMetrics


def _validate_consensus_limits(
    *,
    min_markers: int,
    max_translation_spread_m: float,
    max_rotation_spread_deg: float,
) -> tuple[float, float]:
    if (
        isinstance(min_markers, bool)
        or not isinstance(min_markers, int)
        or min_markers < 1
    ):
        raise OrbitalArucoPoseError("min_markers must be a positive integer")
    translation_limit = _finite_float(
        max_translation_spread_m, name="max_translation_spread_m"
    )
    rotation_limit = _finite_float(
        max_rotation_spread_deg, name="max_rotation_spread_deg"
    )
    if translation_limit < 0.0 or rotation_limit < 0.0:
        raise OrbitalArucoPoseError("consensus spread limits must be non-negative")
    return translation_limit, rotation_limit


def _max_pairwise_spread(
    candidates: Sequence[ArucoMarkerCandidate],
) -> tuple[float, float]:
    translation_spread = 0.0
    rotation_spread = 0.0
    for index, first in enumerate(candidates):
        for second in candidates[index + 1 :]:
            translation_spread = max(
                translation_spread,
                _translation_distance_m(first.map_T_base, second.map_T_base),
            )
            rotation_spread = max(
                rotation_spread,
                _rotation_distance_deg(first.map_T_base, second.map_T_base),
            )
    return translation_spread, rotation_spread


def _medoid_rotation(
    candidates: Sequence[ArucoMarkerCandidate],
) -> tuple[float, float, float, float]:
    def score(candidate: ArucoMarkerCandidate) -> float:
        return sum(
            _rotation_distance_deg(candidate.map_T_base, other.map_T_base)
            for other in candidates
        )

    return min(
        candidates, key=lambda candidate: (score(candidate), candidate.marker_id)
    ).map_T_base.rotation_xyzw


def consensus_map_T_base(
    candidates: Sequence[ArucoMarkerCandidate],
    *,
    min_markers: int = 2,
    max_translation_spread_m: float = 0.08,
    max_rotation_spread_deg: float = 5.0,
) -> ArucoPoseConsensus:
    """Return a conservative multi-marker ``map -> base`` consensus.

    Every supplied candidate must agree with every other candidate.  The
    returned translation is the coordinate-wise median and the rotation is the
    quaternion medoid, preventing a single noisy inlier from biasing the
    output.  A caller may retry with a fresh detection set after any rejection.
    """

    translation_limit, rotation_limit = _validate_consensus_limits(
        min_markers=min_markers,
        max_translation_spread_m=max_translation_spread_m,
        max_rotation_spread_deg=max_rotation_spread_deg,
    )
    values = tuple(candidates)
    if len(values) < min_markers:
        raise OrbitalArucoPoseError(
            f"at least {min_markers} ArUco marker candidates are required; got {len(values)}"
        )
    if not all(isinstance(candidate, ArucoMarkerCandidate) for candidate in values):
        raise OrbitalArucoPoseError(
            "candidates must all be ArucoMarkerCandidate instances"
        )
    marker_ids = tuple(candidate.marker_id for candidate in values)
    if len(set(marker_ids)) != len(marker_ids):
        raise OrbitalArucoPoseError("candidate marker IDs must be unique")

    translation_spread, rotation_spread = _max_pairwise_spread(values)
    if translation_spread > translation_limit:
        raise OrbitalArucoPoseError(
            "ArUco translation spread exceeds the configured consensus limit"
        )
    if rotation_spread > rotation_limit:
        raise OrbitalArucoPoseError(
            "ArUco rotation spread exceeds the configured consensus limit"
        )

    translation = tuple(
        median(candidate.map_T_base.translation_m[axis] for candidate in values)
        for axis in range(3)
    )
    rotation = _medoid_rotation(values)
    accepted_ids = tuple(sorted(marker_ids))
    metrics = ArucoConsensusMetrics(
        candidate_count=len(values),
        marker_ids=accepted_ids,
        translation_spread_m=translation_spread,
        rotation_spread_deg=rotation_spread,
    )
    return ArucoPoseConsensus(Transform3D(translation, rotation), accepted_ids, metrics)


@dataclass(frozen=True)
class ArucoPanelMarker:
    """One physical marker's measured, fixed transform to the Go2 base frame."""

    marker_id: int
    marker_size_m: float
    marker_T_base: Transform3D

    def __post_init__(self) -> None:
        if (
            isinstance(self.marker_id, bool)
            or not isinstance(self.marker_id, int)
            or self.marker_id < 0
        ):
            raise OrbitalArucoPoseError("marker id must be a non-negative integer")
        size = _finite_float(self.marker_size_m, name="marker_size_m")
        if size <= 0.0:
            raise OrbitalArucoPoseError("marker_size_m must be positive")
        if not isinstance(self.marker_T_base, Transform3D):
            raise OrbitalArucoPoseError("marker_T_base must be a Transform3D instance")
        object.__setattr__(self, "marker_size_m", size)


@dataclass(frozen=True)
class OrbitalArucoPanelConfig:
    """Accepted static geometry for an external camera and rigid Go2 tag panel."""

    map_frame: str
    camera_frame: str
    base_frame: str
    markers: tuple[ArucoPanelMarker, ...]
    schema: str = ORBITAL_ARUCO_PANEL_SCHEMA

    def marker_by_id(self, marker_id: int) -> ArucoPanelMarker | None:
        return next(
            (marker for marker in self.markers if marker.marker_id == marker_id), None
        )


def _transform_from_mapping(value: object, *, name: str) -> Transform3D:
    mapping = _required_mapping(value, name=name)
    return Transform3D(
        _fixed_vector(
            mapping.get("translation_m"), length=3, name=f"{name}.translation_m"
        ),
        _fixed_vector(
            mapping.get("rotation_xyzw"), length=4, name=f"{name}.rotation_xyzw"
        ),
    )


def parse_orbital_aruco_panel_config(
    payload: Mapping[str, Any]
) -> OrbitalArucoPanelConfig:
    """Validate an already-loaded JSON/YAML panel configuration fail-closed.

    Parsing files belongs to the caller.  The accepted schema is deliberately
    small so a deployment cannot silently accept a template, disabled panel,
    duplicate tag IDs, missing frames, or unmeasured marker geometry.
    """

    root = _required_mapping(payload, name="panel configuration")
    schema = str(root.get("schema") or "").strip()
    if schema != ORBITAL_ARUCO_PANEL_SCHEMA:
        raise OrbitalArucoPoseError(
            f"panel configuration schema must be {ORBITAL_ARUCO_PANEL_SCHEMA!r}"
        )
    if root.get("enabled") is not True:
        raise OrbitalArucoPoseError("panel configuration must set enabled=true")

    markers_value = root.get("markers")
    if not isinstance(markers_value, list) or not markers_value:
        raise OrbitalArucoPoseError("markers must be a non-empty list")
    markers: list[ArucoPanelMarker] = []
    for index, raw_marker in enumerate(markers_value):
        marker = _required_mapping(raw_marker, name=f"markers[{index}]")
        marker_id = marker.get("id")
        if isinstance(marker_id, bool) or not isinstance(marker_id, int):
            raise OrbitalArucoPoseError(
                f"markers[{index}].id must be a non-negative integer"
            )
        marker_size_m = _finite_float(
            marker.get("marker_size_m"), name=f"markers[{index}].marker_size_m"
        )
        markers.append(
            ArucoPanelMarker(
                marker_id=marker_id,
                marker_size_m=marker_size_m,
                marker_T_base=_transform_from_mapping(
                    marker.get("marker_T_base"), name=f"markers[{index}].marker_T_base"
                ),
            )
        )
    marker_ids = tuple(marker.marker_id for marker in markers)
    if len(set(marker_ids)) != len(marker_ids):
        raise OrbitalArucoPoseError("panel marker IDs must be unique")

    return OrbitalArucoPanelConfig(
        map_frame=_required_frame(root.get("map_frame"), name="map_frame"),
        camera_frame=_required_frame(root.get("camera_frame"), name="camera_frame"),
        base_frame=_required_frame(root.get("base_frame"), name="base_frame"),
        markers=tuple(markers),
    )
