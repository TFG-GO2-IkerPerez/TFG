from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import numpy as np
import pytest

cv2 = pytest.importorskip("cv2")


ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from prepare_orbital_keepin_draft import (  # noqa: E402
    EXPECTED_IMAGE_SIZE,
    MOVEMENT_AUTHORITY,
    DraftError,
    build_draft,
    main,
    write_draft,
)


def _image(path: Path, size: tuple[int, int] = EXPECTED_IMAGE_SIZE) -> Path:
    image = np.zeros((size[1], size[0], 3), dtype=np.uint8)
    image[:, :] = (30, 40, 50)
    assert cv2.imwrite(str(path), image)
    return path


def _corners() -> list[tuple[float, float]]:
    return [(100.0, 650.0), (1180.0, 650.0), (900.0, 300.0), (380.0, 300.0)]


def test_builds_non_authoritative_metric_draft_and_projects_optional_objects(
    tmp_path: Path,
) -> None:
    image = _image(tmp_path / "orbital.png")

    draft, overlay = build_draft(
        image,
        _corners(),
        2.75,
        2.0,
        [
            {"id": "bottle_green_1", "bbox_xyxy": [900, 400, 960, 490]},
            {"id": "ball_orange_1", "center_px": [750, 550]},
        ],
    )

    assert overlay.shape == (720, 1280, 3)
    assert draft["schema"] == "tfg.orbital-keepin-draft.v1"
    assert draft["draft"] is True
    assert draft["localized"] is False
    assert draft["motion_ready"] is False
    assert draft["movement_authority"] == MOVEMENT_AUTHORITY
    assert draft["keep_in"]["width_m"] == 2.75
    assert draft["keep_in"]["depth_m"] == 2.0
    assert draft["objects"][0]["ground_contact_px"] == [930.0, 490.0]
    assert draft["objects"][0]["draft_plane_m"] != [
        round(float(value), 6)
        for value in cv2.perspectiveTransform(
            np.asarray([[[930.0, 445.0]]], dtype=np.float32),
            np.asarray(
                draft["keep_in"]["homography_image_px_to_plane_m"], dtype=np.float32
            ),
        )[0, 0]
    ]
    assert draft["objects"][0]["localized"] is False
    assert draft["objects"][1]["movement_authority"] == MOVEMENT_AUTHORITY


@pytest.mark.parametrize(
    ("corners", "width_m", "depth_m", "error"),
    [
        ([(100, 100), (600, 100), (300, 300), (100, 600)], 2.75, 2.0, "convex"),
        ([(100, 100), (200, 100), (300, 100), (400, 100)], 2.75, 2.0, "convex"),
        ([(100, 650), (380, 300), (900, 300), (1180, 650)], 2.75, 2.0, "ordered"),
        ([(1180, 650), (100, 650), (380, 300), (900, 300)], 2.75, 2.0, "ordered"),
        (_corners(), 0.0, 2.0, "greater than zero"),
        (_corners(), 2.75, -1.0, "greater than zero"),
    ],
)
def test_rejects_invalid_geometry_and_dimensions(
    tmp_path: Path,
    corners: list[tuple[float, float]],
    width_m: float,
    depth_m: float,
    error: str,
) -> None:
    image = _image(tmp_path / "orbital.png")

    with pytest.raises(DraftError, match=error):
        build_draft(image, corners, width_m, depth_m)


def test_rejects_wrong_resolution_and_invalid_object_geometry(tmp_path: Path) -> None:
    wrong_image = _image(tmp_path / "wrong.png", (640, 480))
    with pytest.raises(DraftError, match="1280x720"):
        build_draft(wrong_image, _corners(), 2.75, 2.0)

    image = _image(tmp_path / "orbital.png")
    with pytest.raises(DraftError, match="positive finite extent"):
        build_draft(
            image, _corners(), 2.75, 2.0, [{"id": "bad", "bbox_xyxy": [1, 2, 1, 4]}]
        )


@pytest.mark.parametrize(
    "object_entry",
    [
        {"id": "outside_contact", "ground_contact_px": [20, 20]},
        {"id": "outside_bbox", "bbox_xyxy": [10, 10, 30, 30]},
        # The visual centroid is inside the quadrilateral, but the bottom
        # centre used as the floor contact lies below its front edge.
        {"id": "bbox_contact_outside", "bbox_xyxy": [600, 400, 650, 680]},
    ],
)
def test_rejects_object_ground_contact_outside_keep_in(
    tmp_path: Path, object_entry: dict[str, object]
) -> None:
    image = _image(tmp_path / "orbital.png")

    with pytest.raises(DraftError, match="outside keep-in"):
        build_draft(image, _corners(), 2.75, 2.0, [object_entry])


def test_writes_deterministic_json_and_png(tmp_path: Path) -> None:
    image = _image(tmp_path / "orbital.png")
    draft, overlay = build_draft(image, _corners(), 2.75, 2.0)
    json_path = tmp_path / "draft.json"
    png_path = tmp_path / "draft.png"

    write_draft(draft, overlay, json_path, png_path)

    saved = json.loads(json_path.read_text(encoding="utf-8"))
    assert saved == draft
    assert cv2.imread(str(png_path), cv2.IMREAD_COLOR).shape == (720, 1280, 3)


@pytest.mark.parametrize(
    ("json_name", "png_name", "error"),
    [
        ("draft.json", "draft.json", "distinct"),
        ("draft.txt", "draft.png", "JSON output"),
        ("draft.json", "draft.jpg", "PNG output"),
    ],
)
def test_write_draft_rejects_invalid_output_paths(
    tmp_path: Path, json_name: str, png_name: str, error: str
) -> None:
    image = _image(tmp_path / "orbital.png")
    draft, overlay = build_draft(image, _corners(), 2.75, 2.0)

    with pytest.raises(DraftError, match=error):
        write_draft(draft, overlay, tmp_path / json_name, tmp_path / png_name)


@pytest.mark.parametrize("existing_name", ["draft.json", "draft.png"])
def test_write_draft_rejects_existing_artifacts(
    tmp_path: Path, existing_name: str
) -> None:
    image = _image(tmp_path / "orbital.png")
    draft, overlay = build_draft(image, _corners(), 2.75, 2.0)
    existing = tmp_path / existing_name
    existing.write_bytes(b"existing")

    with pytest.raises(DraftError, match="already exists"):
        write_draft(draft, overlay, tmp_path / "draft.json", tmp_path / "draft.png")
    assert existing.read_bytes() == b"existing"


def test_write_draft_rolls_back_if_second_exclusive_create_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    image = _image(tmp_path / "orbital.png")
    draft, overlay = build_draft(image, _corners(), 2.75, 2.0)
    original_link = os.link
    calls = 0

    def fail_second_link(
        source: str | Path, destination: str | Path, *args, **kwargs
    ) -> None:  # noqa: ANN001
        nonlocal calls
        calls += 1
        if calls == 2:
            raise FileExistsError("simulated concurrent destination")
        original_link(source, destination, *args, **kwargs)

    monkeypatch.setattr(os, "link", fail_second_link)

    with pytest.raises(DraftError, match="artifact pair"):
        write_draft(draft, overlay, tmp_path / "draft.json", tmp_path / "draft.png")

    assert not (tmp_path / "draft.json").exists()
    assert not (tmp_path / "draft.png").exists()
    assert not list(tmp_path.glob(".draft.*"))


def test_rollback_preserves_replacement_of_first_committed_destination(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    image = _image(tmp_path / "orbital.png")
    draft, overlay = build_draft(image, _corners(), 2.75, 2.0)
    json_path = tmp_path / "draft.json"
    png_path = tmp_path / "draft.png"
    original_link = os.link
    calls = 0
    foreign_content = b'{"owner": "concurrent-process"}\n'

    def replace_first_then_fail_second(
        source: str | Path,
        destination: str | Path,
        *args,
        **kwargs,
    ) -> None:  # noqa: ANN001
        nonlocal calls
        calls += 1
        if calls == 2:
            json_path.unlink()
            json_path.write_bytes(foreign_content)
            raise FileExistsError("simulated failure after replacement")
        original_link(source, destination, *args, **kwargs)

    monkeypatch.setattr(os, "link", replace_first_then_fail_second)

    with pytest.raises(DraftError, match="artifact pair"):
        write_draft(draft, overlay, json_path, png_path)

    assert json_path.read_bytes() == foreign_content
    assert not png_path.exists()
    assert not list(tmp_path.glob(".draft.*"))


def test_cli_writes_only_non_authoritative_artifacts(tmp_path: Path) -> None:
    image = _image(tmp_path / "orbital.png")
    objects = tmp_path / "objects.json"
    objects.write_text(
        '[{"id": "ball_blue_1", "center_px": [400, 450]}]', encoding="utf-8"
    )
    output_json = tmp_path / "draft.json"
    output_png = tmp_path / "draft.png"

    result = main(
        [
            "--image",
            str(image),
            "--corner",
            "100,650",
            "--corner",
            "1180,650",
            "--corner",
            "900,300",
            "--corner",
            "380,300",
            "--width-m",
            "2.75",
            "--depth-m",
            "2.00",
            "--objects-json",
            str(objects),
            "--output-json",
            str(output_json),
            "--output-png",
            str(output_png),
        ]
    )

    assert result == 0
    payload = json.loads(output_json.read_text(encoding="utf-8"))
    assert payload["movement_authority"] == MOVEMENT_AUTHORITY
    assert payload["motion_ready"] is False
    assert output_png.is_file()
