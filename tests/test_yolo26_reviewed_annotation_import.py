"""Offline contract tests for reviewed YOLO26 annotation import and splitting."""

from __future__ import annotations

import ast
import hashlib
import json
from pathlib import Path

import pytest

from audit_yolo26_dataset import audit_dataset
from capture_yolo26_lab_dataset import build_request, capture_dataset
from import_yolo26_reviewed_annotations import (
    IMPORT_SCHEMA,
    REVIEW_SCHEMA,
    ReviewedAnnotationImportError,
    deterministic_group_splits,
    import_reviewed_annotations,
)
from prepare_yolo26_lab_dataset import prepare_dataset

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config" / "perception" / "yolo26_lab_dataset.yaml"
TOOL = ROOT / "tools" / "import_yolo26_reviewed_annotations.py"
WRAPPER = ROOT / "scripts" / "import_yolo26_reviewed_annotations.sh"
TEMPLATE = ROOT / "config" / "perception" / "templates" / "review_manifest.json"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _capture(tmp_path: Path, *, duplicate: bool = False) -> Path:
    source = tmp_path / "camera"
    source.mkdir()
    for index in range(6):
        content = b"same-frame" if duplicate else f"frame-{index}".encode("ascii")
        (source / f"frame-{index}.jpg").write_bytes(content)
    capture_dir = tmp_path / "capture"
    request = build_request(
        output=capture_dir,
        input_dir=source,
        classes="bottle,cup,ball",
        fps=3.0,
        duration_seconds=2.0,
        session_id="reviewed-import-smoke",
    )
    capture_dataset(request)
    return capture_dir


def _review(capture_dir: Path, root: Path, *, omit_last: bool = False) -> Path:
    review = root / "reviewed"
    labels = review / "labels"
    labels.mkdir(parents=True)
    capture_manifest = capture_dir / "capture_manifest.json"
    frames = json.loads(capture_manifest.read_text(encoding="utf-8"))["frames"]
    decisions: list[dict[str, object]] = []
    for index, frame in enumerate(frames):
        image = frame["path"]
        if omit_last and index == len(frames) - 1:
            continue
        label = labels / f"frame-{index}.txt"
        label.write_text(f"{index % 3} 0.50 0.50 0.20 0.20\n", encoding="utf-8")
        decisions.append(
            {
                "image": image,
                "reviewed": True,
                "decision": "include",
                "label": f"labels/{label.name}",
                "group_id": f"sequence-{index // 2}",
            }
        )
    (review / "review_manifest.json").write_text(
        json.dumps(
            {
                "schema": REVIEW_SCHEMA,
                "capture_manifest_sha256": _sha256(capture_manifest),
                "review_status": "accepted",
                "decisions": decisions,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return review


def test_offline_capture_reviewed_split_and_prepare_smoke(tmp_path: Path) -> None:
    capture_dir = _capture(tmp_path)
    review = _review(capture_dir, tmp_path)
    source = tmp_path / "reviewed-source"

    report = import_reviewed_annotations(CONFIG, capture_dir, review, source)

    assert report["schema"] == IMPORT_SCHEMA
    assert report["review"] == {
        "accepted_images": 6,
        "excluded_images": 0,
        "explicit_decisions": 6,
    }
    assert set(report["splits"]) == {"train", "val", "test"}
    assert all(report["splits"][split]["images"] == 2 for split in report["splits"])
    groups = [entry["group_id"] for entry in report["assignments"]]
    assert all(
        len(
            {
                entry["split"]
                for entry in report["assignments"]
                if entry["group_id"] == group
            }
        )
        == 1
        for group in groups
    )
    assert report["safety"] == {
        "offline_only": True,
        "autolabel_used": False,
        "gui_used": False,
        "network_used": False,
        "model_loaded": False,
        "training_started": False,
    }
    assert (
        json.loads(
            (source / "reviewed_import_manifest.json").read_text(encoding="utf-8")
        )
        == report
    )
    assert audit_dataset(source).ok is True

    prepared = tmp_path / "prepared"
    prepared_report = prepare_dataset(CONFIG, source / "data.yaml", prepared)
    assert prepared_report["splits"]["train"]["selected_images"] == 2
    assert prepared_report["splits"]["val"]["selected_images"] == 2
    assert prepared_report["splits"]["test"]["selected_images"] == 2


def test_import_is_deterministic_and_has_a_hashed_manifest(tmp_path: Path) -> None:
    capture_dir = _capture(tmp_path)
    review = _review(capture_dir, tmp_path)

    first = import_reviewed_annotations(
        CONFIG, capture_dir, review, tmp_path / "source-a"
    )
    second = import_reviewed_annotations(
        CONFIG, capture_dir, review, tmp_path / "source-b"
    )

    assert first["assignments"] == second["assignments"]
    assert (
        first["hashes"]["source_content_sha256"]
        == second["hashes"]["source_content_sha256"]
    )
    assert (
        first["hashes"]["manifest_core_sha256"]
        == second["hashes"]["manifest_core_sha256"]
    )
    assert len(first["hashes"]["reviewed_content_sha256"]) == 64
    core = json.loads(json.dumps(first))
    expected_core_hash = core["hashes"].pop("manifest_core_sha256")
    assert (
        expected_core_hash
        == hashlib.sha256(
            json.dumps(
                core, ensure_ascii=True, sort_keys=True, separators=(",", ":")
            ).encode("utf-8")
        ).hexdigest()
    )


def test_group_splitter_is_seeded_balanced_and_never_splits_a_group() -> None:
    groups = ["seq-a", "seq-b", "seq-c", "seq-d", "seq-e"]

    first = deterministic_group_splits(groups, seed=260619, ratios=(80, 10, 10))
    second = deterministic_group_splits(
        reversed(groups), seed=260619, ratios=(80, 10, 10)
    )

    assert first == second
    assert set(first.values()) == {"train", "val", "test"}
    assert list(first.values()).count("train") == 3
    assert len(first) == len(set(first)) == len(groups)


def test_import_requires_a_decision_for_every_captured_frame(tmp_path: Path) -> None:
    capture_dir = _capture(tmp_path)
    review = _review(capture_dir, tmp_path, omit_last=True)

    with pytest.raises(ReviewedAnnotationImportError, match="every captured image"):
        import_reviewed_annotations(CONFIG, capture_dir, review, tmp_path / "source")


def test_import_rejects_duplicate_reviewed_image_content(tmp_path: Path) -> None:
    capture_dir = _capture(tmp_path, duplicate=True)
    review = _review(capture_dir, tmp_path)

    with pytest.raises(
        ReviewedAnnotationImportError, match="duplicate reviewed image content"
    ):
        import_reviewed_annotations(CONFIG, capture_dir, review, tmp_path / "source")


def test_import_tool_is_offline_and_has_a_review_template() -> None:
    tree = ast.parse(TOOL.read_text(encoding="utf-8"))
    imported_modules = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    } | {
        node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)
    }
    source = TOOL.read_text(encoding="utf-8")
    template = json.loads(TEMPLATE.read_text(encoding="utf-8"))

    assert not any(
        module.startswith(("requests", "urllib", "ultralytics", "cv2"))
        for module in imported_modules
    )
    assert "autolabel" not in source.lower().replace("autolabel_used", "")
    assert "ros" not in imported_modules
    assert "import_yolo26_reviewed_annotations.py" in WRAPPER.read_text(
        encoding="utf-8"
    )
    assert template["schema"] == REVIEW_SCHEMA
    assert template["decisions"][0]["reviewed"] is True
