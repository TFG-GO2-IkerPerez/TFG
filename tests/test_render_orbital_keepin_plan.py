from __future__ import annotations

import json
import math
import os
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from render_orbital_keepin_plan import (  # noqa: E402
    MOVEMENT_AUTHORITY,
    RenderError,
    main,
    render_svg,
    write_svg,
)


def _draft() -> dict[str, object]:
    return {
        "schema": "tfg.orbital-keepin-draft.v1",
        "draft": True,
        "localized": False,
        "motion_ready": False,
        "movement_authority": MOVEMENT_AUTHORITY,
        "keep_in": {
            "corner_order": ["front_left", "front_right", "back_right", "back_left"],
            "width_m": 2.75,
            "depth_m": 2.0,
            "plane_corners_m": [[0.0, 0.0], [2.75, 0.0], [2.75, 2.0], [0.0, 2.0]],
        },
        "objects": [
            {
                "id": "bottle_green_1",
                "draft": True,
                "localized": False,
                "motion_ready": False,
                "movement_authority": MOVEMENT_AUTHORITY,
                "draft_plane_m": [2.1, 1.1],
            },
            {
                "id": "ball_orange_1",
                "draft": True,
                "localized": False,
                "motion_ready": False,
                "movement_authority": MOVEMENT_AUTHORITY,
                "draft_plane_m": [0.7, 1.5],
            },
        ],
    }


def test_renders_deterministic_non_photographic_metric_plan() -> None:
    first = render_svg(_draft())
    second = render_svg(_draft())

    assert first == second
    assert "DRAFT / NOT LOCALIZED / NO MOVEMENT AUTHORITY" in first
    assert "X axis: 2.75 m" in first
    assert "Y axis: 2.00 m" in first
    assert "bottle_green_1" in first
    assert "(2.100, 1.100) m" in first
    assert "image" not in first.lower()
    assert "person" not in first.lower()
    assert "192.168" not in first
    assert "/home/" not in first


@pytest.mark.parametrize(
    ("mutate", "error"),
    [
        (lambda draft: draft.__setitem__("schema", "wrong"), "schema"),
        (lambda draft: draft.__setitem__("motion_ready", True), "motion_ready"),
        (
            lambda draft: draft.__setitem__("movement_authority", "simulated"),
            "movement_authority",
        ),
        (lambda draft: draft["objects"][0].__setitem__("draft_plane_m", [2.76, 1.0]), "outside"),  # type: ignore[index]
        (lambda draft: draft["objects"][0].__setitem__("draft_plane_m", [math.nan, 1.0]), "finite"),  # type: ignore[index]  # noqa: E501
        (lambda draft: draft["keep_in"].__setitem__("plane_corners_m", [[0, 0], [2, 0], [2, 2], [0, 2]]), "inconsistent"),  # type: ignore[index]  # noqa: E501
    ],
)
def test_rejects_invalid_or_authoritative_input(mutate, error: str) -> None:  # type: ignore[no-untyped-def]
    draft = _draft()
    mutate(draft)
    with pytest.raises(RenderError, match=error):
        render_svg(draft)


def test_rejects_non_finite_dimensions_and_duplicate_ids() -> None:
    draft = _draft()
    draft["keep_in"]["width_m"] = math.inf  # type: ignore[index]
    with pytest.raises(RenderError, match="finite"):
        render_svg(draft)

    duplicate = _draft()
    duplicate["objects"].append(dict(duplicate["objects"][0]))  # type: ignore[index]
    with pytest.raises(RenderError, match="duplicate"):
        render_svg(duplicate)


def test_writes_exclusive_svg_without_absolute_path_disclosure(tmp_path: Path) -> None:
    output = tmp_path / "metric-plan.svg"
    write_svg(render_svg(_draft()), output)
    contents = output.read_text(encoding="utf-8")
    assert output.is_file()
    assert "/tmp/" not in contents

    with pytest.raises(RenderError, match="already exists"):
        write_svg(render_svg(_draft()), output)


@pytest.mark.parametrize("name", ["metric-plan.png", "metric-plan.json"])
def test_rejects_non_svg_output_path(tmp_path: Path, name: str) -> None:
    with pytest.raises(RenderError, match=".svg"):
        write_svg(render_svg(_draft()), tmp_path / name)


def test_exclusive_write_does_not_overwrite_concurrent_destination(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output = tmp_path / "metric-plan.svg"
    original_link = os.link

    def concurrent_create(
        source: str | Path, destination: str | Path, *args, **kwargs
    ) -> None:  # noqa: ANN001
        output.write_text("foreign", encoding="utf-8")
        original_link(source, destination, *args, **kwargs)

    monkeypatch.setattr(os, "link", concurrent_create)
    with pytest.raises(RenderError, match="already exists"):
        write_svg(render_svg(_draft()), output)
    assert output.read_text(encoding="utf-8") == "foreign"
    assert not list(tmp_path.glob(".metric-plan.svg.*"))


def test_cli_writes_svg_and_reports_only_basename(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "draft.json"
    output = tmp_path / "metric-plan.svg"
    source.write_text(json.dumps(_draft()), encoding="utf-8")

    assert main(["--input-json", str(source), "--output-svg", str(output)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report == {
        "schema": "tfg.orbital-keepin-draft.v1",
        "ok": True,
        "output_svg": "metric-plan.svg",
    }
    assert output.is_file()


def test_cli_rejects_identical_input_and_output_paths(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    shared = tmp_path / "shared.svg"
    shared.write_text(json.dumps(_draft()), encoding="utf-8")

    assert main(["--input-json", str(shared), "--output-svg", str(shared)]) == 2
    report = json.loads(capsys.readouterr().err)
    assert report["ok"] is False
    assert "distinct" in report["error"]
