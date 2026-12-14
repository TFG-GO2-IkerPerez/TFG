#!/usr/bin/env python3
"""Prepare a non-authoritative metric draft from a fixed orbital image.

This utility is intentionally offline: it reads one image and optional object
pixels, then writes a homography draft for human calibration review. It never
contacts ROS, publishes messages, or authorizes movement.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sys
import tempfile
from pathlib import Path
from typing import Any, Sequence

import cv2
import numpy as np


SCHEMA = "tfg.orbital-keepin-draft.v1"
EXPECTED_IMAGE_SIZE = (1280, 720)
MOVEMENT_AUTHORITY = "none"


class DraftError(ValueError):
    """Raised when a non-authoritative map draft cannot be constructed."""


def _finite_pair(value: object, field: str) -> tuple[float, float]:
    if (
        not isinstance(value, Sequence)
        or isinstance(value, (str, bytes))
        or len(value) != 2
    ):
        raise DraftError(f"{field} must be a two-element coordinate")
    try:
        x, y = float(value[0]), float(value[1])
    except (TypeError, ValueError) as exc:
        raise DraftError(f"{field} must contain numeric coordinates") from exc
    if not math.isfinite(x) or not math.isfinite(y):
        raise DraftError(f"{field} must contain finite coordinates")
    return x, y


def validate_corners(
    corners_px: Sequence[object], image_size: tuple[int, int]
) -> np.ndarray:
    """Validate FL, FR, BR, BL keep-in corners and return them as float32."""

    if len(corners_px) != 4:
        raise DraftError("exactly four corners are required")
    width, height = image_size
    corners = np.asarray(
        [
            _finite_pair(value, f"corners_px[{index}]")
            for index, value in enumerate(corners_px)
        ],
        dtype=np.float32,
    )
    if np.any(corners[:, 0] < 0) or np.any(corners[:, 0] >= width):
        raise DraftError("all corner x coordinates must be inside the image")
    if np.any(corners[:, 1] < 0) or np.any(corners[:, 1] >= height):
        raise DraftError("all corner y coordinates must be inside the image")
    contour = corners.reshape((-1, 1, 2))
    if not cv2.isContourConvex(contour):
        raise DraftError(
            "keep-in corners must form a convex quadrilateral in boundary order"
        )
    signed_area = float(cv2.contourArea(contour, oriented=True))
    area = abs(signed_area)
    if area < 64.0:
        raise DraftError("keep-in quadrilateral is degenerate")
    # The contract fixes the semantic order to front_left, front_right,
    # back_right, back_left. For image coordinates (positive y downward), the
    # front edge must be below the back edge and the resulting winding is
    # negative. This rejects merely-convex but semantically permuted input.
    front_left, front_right, back_right, back_left = corners
    if (
        front_left[0] >= front_right[0]
        or back_left[0] >= back_right[0]
        or (front_left[1] + front_right[1]) <= (back_left[1] + back_right[1])
        or signed_area >= -1e-6
    ):
        raise DraftError(
            "keep-in corners must be ordered front_left, front_right, back_right, back_left"
        )
    return corners


def validate_dimensions(width_m: float, depth_m: float) -> tuple[float, float]:
    """Validate finite, positive physical dimensions."""

    try:
        width, depth = float(width_m), float(depth_m)
    except (TypeError, ValueError) as exc:
        raise DraftError("width and depth must be numeric") from exc
    if (
        not math.isfinite(width)
        or not math.isfinite(depth)
        or width <= 0.0
        or depth <= 0.0
    ):
        raise DraftError("width and depth must be finite values greater than zero")
    return width, depth


def _image_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _object_ground_contact_px(
    entry: dict[str, Any], image_size: tuple[int, int]
) -> tuple[float, float]:
    """Return a ground-contact pixel, never a bounding-box visual centroid."""

    if "ground_contact_px" in entry:
        ground_contact = _finite_pair(
            entry["ground_contact_px"], "object.ground_contact_px"
        )
    elif "center_px" in entry:
        # Legacy inputs may provide an explicit floor-contact point as
        # ``center_px``. It is not inferred from a bounding-box centre.
        ground_contact = _finite_pair(entry["center_px"], "object.center_px")
    elif "bbox_xyxy" in entry:
        bbox = entry["bbox_xyxy"]
        if (
            not isinstance(bbox, Sequence)
            or isinstance(bbox, (str, bytes))
            or len(bbox) != 4
        ):
            raise DraftError("object.bbox_xyxy must have four numeric coordinates")
        try:
            x1, y1, x2, y2 = (float(value) for value in bbox)
        except (TypeError, ValueError) as exc:
            raise DraftError(
                "object.bbox_xyxy must have four numeric coordinates"
            ) from exc
        if (
            not all(math.isfinite(value) for value in (x1, y1, x2, y2))
            or x2 <= x1
            or y2 <= y1
        ):
            raise DraftError("object.bbox_xyxy must have positive finite extent")
        ground_contact = ((x1 + x2) / 2.0, y2)
    else:
        raise DraftError(
            "each object must contain ground_contact_px, center_px, or bbox_xyxy"
        )
    width, height = image_size
    if not (0.0 <= ground_contact[0] < width and 0.0 <= ground_contact[1] < height):
        raise DraftError("object ground-contact point must be inside the image")
    return ground_contact


def _normalize_objects(
    objects: Sequence[object],
    homography: np.ndarray,
    image_size: tuple[int, int],
    keep_in_polygon: np.ndarray,
) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for index, raw_entry in enumerate(objects):
        if not isinstance(raw_entry, dict):
            raise DraftError(f"objects[{index}] must be an object")
        object_id = raw_entry.get("id")
        if not isinstance(object_id, str) or not object_id.strip():
            raise DraftError(f"objects[{index}].id must be a non-empty string")
        if object_id in seen_ids:
            raise DraftError(f"object id is duplicated: {object_id}")
        seen_ids.add(object_id)
        ground_contact = _object_ground_contact_px(raw_entry, image_size)
        if (
            cv2.pointPolygonTest(
                keep_in_polygon.reshape((-1, 1, 2)), ground_contact, False
            )
            < 0
        ):
            raise DraftError(
                f"object {object_id!r} ground-contact point is outside keep-in"
            )
        projected = cv2.perspectiveTransform(
            np.asarray([[ground_contact]], dtype=np.float32), homography
        )[0, 0]
        normalized.append(
            {
                "id": object_id,
                "ground_contact_px": [
                    round(ground_contact[0], 3),
                    round(ground_contact[1], 3),
                ],
                "draft_plane_m": [
                    round(float(projected[0]), 6),
                    round(float(projected[1]), 6),
                ],
                "draft": True,
                "localized": False,
                "motion_ready": False,
                "movement_authority": MOVEMENT_AUTHORITY,
            }
        )
    return normalized


def build_draft(
    image_path: Path,
    corners_px: Sequence[object],
    width_m: float,
    depth_m: float,
    objects: Sequence[object] = (),
) -> tuple[dict[str, Any], np.ndarray]:
    """Build a deterministic draft and BGR overlay without writing files."""

    image_path = image_path.expanduser().resolve()
    image = cv2.imread(str(image_path), cv2.IMREAD_COLOR)
    if image is None:
        raise DraftError(f"unable to read image: {image_path}")
    image_size = (int(image.shape[1]), int(image.shape[0]))
    if image_size != EXPECTED_IMAGE_SIZE:
        raise DraftError(
            f"image must be {EXPECTED_IMAGE_SIZE[0]}x{EXPECTED_IMAGE_SIZE[1]}, got {image_size[0]}x{image_size[1]}"
        )
    corners = validate_corners(corners_px, image_size)
    width, depth = validate_dimensions(width_m, depth_m)
    plane_corners = np.asarray(
        [[0.0, 0.0], [width, 0.0], [width, depth], [0.0, depth]], dtype=np.float32
    )
    homography = cv2.getPerspectiveTransform(corners, plane_corners)
    if (
        not np.all(np.isfinite(homography))
        or abs(float(np.linalg.det(homography))) < 1e-12
    ):
        raise DraftError("homography is degenerate")
    normalized_objects = _normalize_objects(objects, homography, image_size, corners)
    draft = {
        "schema": SCHEMA,
        "draft": True,
        "localized": False,
        "motion_ready": False,
        "movement_authority": MOVEMENT_AUTHORITY,
        "image": {
            "path": str(image_path),
            "sha256": _image_sha256(image_path),
            "width_px": image_size[0],
            "height_px": image_size[1],
        },
        "keep_in": {
            "corner_order": ["front_left", "front_right", "back_right", "back_left"],
            "corners_px": [
                [round(float(x), 3), round(float(y), 3)] for x, y in corners
            ],
            "plane_corners_m": [
                [round(float(x), 6), round(float(y), 6)] for x, y in plane_corners
            ],
            "width_m": width,
            "depth_m": depth,
            "homography_image_px_to_plane_m": [
                [round(float(value), 12) for value in row]
                for row in homography.tolist()
            ],
            "calibration_status": "draft_requires_metric_validation",
        },
        "objects": normalized_objects,
    }
    overlay = image.copy()
    polygon = np.round(corners).astype(np.int32).reshape((-1, 1, 2))
    cv2.polylines(overlay, [polygon], True, (255, 180, 0), 3, cv2.LINE_AA)
    for label, point in zip(("FL", "FR", "BR", "BL"), corners):
        pixel = tuple(int(round(value)) for value in point)
        cv2.circle(overlay, pixel, 6, (255, 180, 0), -1, cv2.LINE_AA)
        cv2.putText(
            overlay,
            label,
            (pixel[0] + 8, pixel[1] - 8),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (255, 255, 255),
            2,
            cv2.LINE_AA,
        )
    for entry in normalized_objects:
        x, y = (int(round(value)) for value in entry["ground_contact_px"])
        draft_x, draft_y = entry["draft_plane_m"]
        cv2.circle(overlay, (x, y), 6, (0, 255, 255), 2, cv2.LINE_AA)
        cv2.putText(
            overlay,
            f"{entry['id']} ({draft_x:.2f}, {draft_y:.2f}) m",
            (x + 8, y - 8),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.45,
            (0, 255, 255),
            2,
            cv2.LINE_AA,
        )
    cv2.putText(
        overlay,
        "DRAFT ONLY - NO MOVEMENT AUTHORITY",
        (24, 38),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.7,
        (0, 0, 255),
        2,
        cv2.LINE_AA,
    )
    return draft, overlay


def _validate_output_paths(output_json: Path, output_png: Path) -> tuple[Path, Path]:
    output_json = output_json.expanduser().resolve()
    output_png = output_png.expanduser().resolve()
    if output_json == output_png:
        raise DraftError("JSON and PNG output paths must be distinct")
    if output_json.suffix.lower() != ".json":
        raise DraftError("JSON output path must use the .json extension")
    if output_png.suffix.lower() != ".png":
        raise DraftError("PNG output path must use the .png extension")
    existing = [path for path in (output_json, output_png) if path.exists()]
    if existing:
        raise DraftError(f"output artifact already exists: {existing[0]}")
    return output_json, output_png


def _stage_artifact(path: Path, content: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temporary_path = Path(temporary)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
    except Exception:
        temporary_path.unlink(missing_ok=True)
        raise
    return temporary_path


def _remove_if_same_file(path: Path, expected: os.stat_result) -> None:
    """Remove only a destination that still names the inode staged here."""

    try:
        current = path.stat()
    except FileNotFoundError:
        return
    if (current.st_dev, current.st_ino) == (expected.st_dev, expected.st_ino):
        path.unlink()


def _commit_artifact_pair(artifacts: Sequence[tuple[Path, bytes]]) -> None:
    """Create both artifacts exclusively without deleting a peer replacement."""

    staged: list[tuple[Path, Path]] = []
    committed: list[tuple[Path, os.stat_result]] = []
    try:
        for destination, content in artifacts:
            staged.append((destination, _stage_artifact(destination, content)))
        for destination, temporary in staged:
            # A hard link fails if a concurrent writer created the destination,
            # so this cannot overwrite evidence after validation.
            staged_identity = temporary.stat()
            os.link(temporary, destination)
            committed.append((destination, staged_identity))
    except OSError as exc:
        for destination, expected_identity in committed:
            _remove_if_same_file(destination, expected_identity)
        raise DraftError(f"unable to write draft artifact pair: {exc}") from exc
    finally:
        for _destination, temporary in staged:
            temporary.unlink(missing_ok=True)


def write_draft(
    draft: dict[str, Any], overlay: np.ndarray, output_json: Path, output_png: Path
) -> None:
    """Write a fresh deterministic JSON/PNG pair or leave neither artifact."""

    output_json, output_png = _validate_output_paths(output_json, output_png)
    success, encoded = cv2.imencode(".png", overlay)
    if not success:
        raise DraftError("unable to encode overlay PNG")
    _commit_artifact_pair(
        (
            (
                output_json,
                (
                    json.dumps(draft, indent=2, sort_keys=True, ensure_ascii=True)
                    + "\n"
                ).encode("utf-8"),
            ),
            (output_png, encoded.tobytes()),
        )
    )


def _parse_corner(value: str) -> tuple[float, float]:
    try:
        x, y = value.split(",", maxsplit=1)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("corner must have form X,Y") from exc
    try:
        return float(x), float(y)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("corner must contain numeric X,Y") from exc


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True, type=Path)
    parser.add_argument(
        "--corner", action="append", required=True, type=_parse_corner, metavar="X,Y"
    )
    parser.add_argument("--width-m", required=True, type=float)
    parser.add_argument("--depth-m", required=True, type=float)
    parser.add_argument(
        "--objects-json",
        type=Path,
        help=(
            "JSON array of objects with id and ground_contact_px, legacy explicit "
            "center_px, or bbox_xyxy (projected at bottom-centre)."
        ),
    )
    parser.add_argument("--output-json", required=True, type=Path)
    parser.add_argument("--output-png", required=True, type=Path)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        objects: Sequence[object] = ()
        if args.objects_json is not None:
            decoded = json.loads(
                args.objects_json.expanduser().read_text(encoding="utf-8")
            )
            if not isinstance(decoded, list):
                raise DraftError("objects JSON must be an array")
            objects = decoded
        draft, overlay = build_draft(
            args.image, args.corner, args.width_m, args.depth_m, objects
        )
        write_draft(draft, overlay, args.output_json, args.output_png)
    except (DraftError, OSError, json.JSONDecodeError) as exc:
        print(
            json.dumps(
                {"schema": SCHEMA, "ok": False, "error": str(exc)}, sort_keys=True
            ),
            file=sys.stderr,
        )
        return 2
    print(
        json.dumps(
            {
                "schema": SCHEMA,
                "ok": True,
                "output_json": str(args.output_json),
                "output_png": str(args.output_png),
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
