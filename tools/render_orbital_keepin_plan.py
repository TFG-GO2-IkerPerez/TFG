#!/usr/bin/env python3
"""Render a deterministic, non-photographic orbital keep-in draft as SVG.

The input is an offline calibration draft.  This tool intentionally renders
only metric geometry: it neither reads laboratory images nor contacts ROS.
The resulting SVG is a planning aid and explicitly carries no movement
authority.
"""

from __future__ import annotations

import argparse
import html
import json
import math
import os
import sys
import tempfile
from pathlib import Path
from typing import Any, Sequence


SCHEMA = "tfg.orbital-keepin-draft.v1"
MOVEMENT_AUTHORITY = "none"
SVG_WIDTH = 1200
SVG_HEIGHT = 900
MARGIN = 130


class RenderError(ValueError):
    """Raised when an orbital draft cannot be rendered safely."""


def _finite_number(value: object, field: str) -> float:
    if isinstance(value, bool):
        raise RenderError(f"{field} must be a finite number")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise RenderError(f"{field} must be a finite number") from exc
    if not math.isfinite(number):
        raise RenderError(f"{field} must be a finite number")
    return number


def _finite_pair(value: object, field: str) -> tuple[float, float]:
    if (
        not isinstance(value, Sequence)
        or isinstance(value, (str, bytes))
        or len(value) != 2
    ):
        raise RenderError(f"{field} must be a two-element coordinate")
    return _finite_number(value[0], f"{field}[0]"), _finite_number(
        value[1], f"{field}[1]"
    )


def _required_mapping(value: object, field: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise RenderError(f"{field} must be an object")
    return value


def _validate_draft(
    payload: object,
) -> tuple[float, float, list[tuple[str, float, float]]]:
    draft = _required_mapping(payload, "draft")
    if draft.get("schema") != SCHEMA:
        raise RenderError(f"draft schema must be {SCHEMA}")
    if draft.get("draft") is not True:
        raise RenderError("draft flag must be true")
    if draft.get("localized") is not False:
        raise RenderError("draft must remain not localized")
    if draft.get("motion_ready") is not False:
        raise RenderError("motion_ready must be false")
    if draft.get("movement_authority") != MOVEMENT_AUTHORITY:
        raise RenderError("movement_authority must be none")

    keep_in = _required_mapping(draft.get("keep_in"), "draft.keep_in")
    if keep_in.get("corner_order") != [
        "front_left",
        "front_right",
        "back_right",
        "back_left",
    ]:
        raise RenderError("draft.keep_in corner_order is invalid")
    width = _finite_number(keep_in.get("width_m"), "draft.keep_in.width_m")
    depth = _finite_number(keep_in.get("depth_m"), "draft.keep_in.depth_m")
    if width <= 0.0 or depth <= 0.0:
        raise RenderError("draft.keep_in dimensions must be greater than zero")

    plane_corners = keep_in.get("plane_corners_m")
    expected_corners = [[0.0, 0.0], [width, 0.0], [width, depth], [0.0, depth]]
    if not isinstance(plane_corners, list) or len(plane_corners) != 4:
        raise RenderError("draft.keep_in.plane_corners_m must contain four corners")
    for index, (actual, expected) in enumerate(zip(plane_corners, expected_corners)):
        actual_x, actual_y = _finite_pair(
            actual, f"draft.keep_in.plane_corners_m[{index}]"
        )
        if not math.isclose(actual_x, expected[0], abs_tol=1e-6) or not math.isclose(
            actual_y, expected[1], abs_tol=1e-6
        ):
            raise RenderError(
                "draft.keep_in.plane_corners_m is inconsistent with dimensions"
            )

    raw_objects = draft.get("objects")
    if not isinstance(raw_objects, list):
        raise RenderError("draft.objects must be an array")
    objects: list[tuple[str, float, float]] = []
    seen_ids: set[str] = set()
    for index, raw_object in enumerate(raw_objects):
        entry = _required_mapping(raw_object, f"draft.objects[{index}]")
        object_id = entry.get("id")
        if not isinstance(object_id, str) or not object_id.strip():
            raise RenderError(f"draft.objects[{index}].id must be a non-empty string")
        if object_id in seen_ids:
            raise RenderError(f"draft.objects contains duplicate id: {object_id}")
        seen_ids.add(object_id)
        if entry.get("draft") is not True or entry.get("localized") is not False:
            raise RenderError(
                f"draft.objects[{index}] must remain a non-localized draft"
            )
        if entry.get("motion_ready") is not False:
            raise RenderError(f"draft.objects[{index}].motion_ready must be false")
        if entry.get("movement_authority") != MOVEMENT_AUTHORITY:
            raise RenderError(f"draft.objects[{index}].movement_authority must be none")
        x, y = _finite_pair(
            entry.get("draft_plane_m"), f"draft.objects[{index}].draft_plane_m"
        )
        if x < 0.0 or x > width or y < 0.0 or y > depth:
            raise RenderError(f"draft.objects[{index}] is outside keep-in bounds")
        objects.append((object_id, x, y))
    return width, depth, objects


def _svg_text(value: str) -> str:
    return html.escape(value, quote=True)


def render_svg(payload: object) -> str:
    """Return deterministic SVG from a validated non-authoritative draft."""

    width_m, depth_m, objects = _validate_draft(payload)
    available_width = SVG_WIDTH - (2 * MARGIN)
    available_height = SVG_HEIGHT - (2 * MARGIN)
    scale = min(available_width / width_m, available_height / depth_m)
    plan_width = width_m * scale
    plan_height = depth_m * scale
    origin_x = MARGIN + (available_width - plan_width) / 2.0
    origin_y = MARGIN + (available_height - plan_height) / 2.0

    def px(x: float) -> float:
        return origin_x + (x * scale)

    def py(y: float) -> float:
        return origin_y + (y * scale)

    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="900" viewBox="0 0 1200 900" role="img" aria-labelledby="title desc">',  # noqa: E501
        '<title id="title">Orbital keep-in metric draft</title>',
        '<desc id="desc">Non-localized planning draft with no movement authority.</desc>',
        '<rect width="1200" height="900" fill="#ffffff"/>',
        "<style>text{font-family:Arial,sans-serif;fill:#172033}.title{font-size:28px;font-weight:700}.label{font-size:18px;font-weight:700}.small{font-size:15px}.warning{font-size:18px;font-weight:700;fill:#a61b1b}</style>",  # noqa: E501
        '<text x="60" y="55" class="title">ORBITAL KEEP-IN PLAN</text>',
        '<text x="60" y="84" class="warning">DRAFT / NOT LOCALIZED / NO MOVEMENT AUTHORITY</text>',
        f'<rect x="{origin_x:.3f}" y="{origin_y:.3f}" width="{plan_width:.3f}" height="{plan_height:.3f}" fill="#e8f5ff" stroke="#146c94" stroke-width="4"/>',  # noqa: E501
        f'<line x1="{origin_x:.3f}" y1="{origin_y:.3f}" x2="{origin_x + plan_width:.3f}" y2="{origin_y:.3f}" stroke="#172033" stroke-width="2"/>',  # noqa: E501
        f'<line x1="{origin_x:.3f}" y1="{origin_y:.3f}" x2="{origin_x:.3f}" y2="{origin_y + plan_height:.3f}" stroke="#172033" stroke-width="2"/>',  # noqa: E501
        f'<text x="{origin_x:.3f}" y="{origin_y - 14:.3f}" class="label">ORIGIN (0.00, 0.00) m</text>',
        f'<text x="{origin_x + (plan_width / 2.0):.3f}" y="{origin_y - 42:.3f}" text-anchor="middle" class="label">X axis: {width_m:.2f} m</text>',  # noqa: E501
        f'<text x="{origin_x - 20:.3f}" y="{origin_y + (plan_height / 2.0):.3f}" text-anchor="end" class="label" transform="rotate(-90 {origin_x - 20:.3f} {origin_y + (plan_height / 2.0):.3f})">Y axis: {depth_m:.2f} m</text>',  # noqa: E501
        f'<text x="{origin_x:.3f}" y="{origin_y + plan_height + 28:.3f}" class="small">front-left origin; metric draft only</text>',  # noqa: E501
    ]
    for object_id, x, y in objects:
        object_x = px(x)
        object_y = py(y)
        label = _svg_text(object_id)
        lines.extend(
            [
                f'<circle cx="{object_x:.3f}" cy="{object_y:.3f}" r="9" fill="#e67e22" stroke="#7a3e08" stroke-width="2"/>',  # noqa: E501
                f'<text x="{object_x + 14:.3f}" y="{object_y - 10:.3f}" class="label">{label}</text>',
                f'<text x="{object_x + 14:.3f}" y="{object_y + 12:.3f}" class="small">({x:.3f}, {y:.3f}) m</text>',
            ]
        )
    lines.append("</svg>")
    return "\n".join(lines) + "\n"


def _validate_output_path(output_svg: Path) -> Path:
    resolved = output_svg.expanduser().resolve()
    if resolved.suffix.lower() != ".svg":
        raise RenderError("SVG output path must use the .svg extension")
    if resolved.exists():
        raise RenderError(f"output artifact already exists: {resolved.name}")
    return resolved


def write_svg(svg: str, output_svg: Path) -> None:
    """Create one SVG exclusively; never overwrite an evidence artifact."""

    destination = _validate_output_path(output_svg)
    destination.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{destination.name}.", dir=destination.parent
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(svg)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(temporary, destination)
        except FileExistsError as exc:
            raise RenderError(
                f"output artifact already exists: {destination.name}"
            ) from exc
    except OSError as exc:
        raise RenderError(f"unable to write SVG artifact: {exc}") from exc
    finally:
        temporary.unlink(missing_ok=True)


def _load_draft(path: Path) -> object:
    try:
        return json.loads(path.expanduser().read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise RenderError(f"input draft is not valid JSON: {exc}") from exc
    except OSError as exc:
        raise RenderError(f"unable to read input draft: {exc}") from exc


def _validate_cli_paths(input_json: Path, output_svg: Path) -> tuple[Path, Path]:
    source = input_json.expanduser().resolve()
    destination = output_svg.expanduser().resolve()
    if source == destination:
        raise RenderError("input JSON and SVG output paths must be distinct")
    return source, destination


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-json", required=True, type=Path)
    parser.add_argument("--output-svg", required=True, type=Path)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        source, destination = _validate_cli_paths(args.input_json, args.output_svg)
        svg = render_svg(_load_draft(source))
        write_svg(svg, destination)
    except RenderError as exc:
        print(
            json.dumps(
                {"schema": SCHEMA, "ok": False, "error": str(exc)}, sort_keys=True
            ),
            file=sys.stderr,
        )
        return 2
    print(
        json.dumps(
            {"schema": SCHEMA, "ok": True, "output_svg": args.output_svg.name},
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
