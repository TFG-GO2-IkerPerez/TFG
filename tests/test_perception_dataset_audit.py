"""Tests del auditor offline de datasets de percepcion. Sin red ni descargas."""

from __future__ import annotations

import json
from pathlib import Path

from perception_dataset_audit import (
    audit_dataset,
    main,
    report_to_json,
    report_to_markdown,
)


def _make_dataset(
    root: Path, *, names=("ball_orange", "bottle_green", "box_blue")
) -> None:
    (root / "images" / "train").mkdir(parents=True)
    (root / "labels" / "train").mkdir(parents=True)
    (root / "classes.txt").write_text("\n".join(names) + "\n", encoding="utf-8")
    (root / "images" / "train" / "img1.png").write_bytes(b"image-one")
    (root / "images" / "train" / "img2.png").write_bytes(b"image-two")
    (root / "labels" / "train" / "img1.txt").write_text(
        "0 0.5 0.5 0.2 0.2\n", encoding="utf-8"
    )
    (root / "labels" / "train" / "img2.txt").write_text(
        "1 0.4 0.4 0.1 0.3\n", encoding="utf-8"
    )


def test_clean_dataset_passes(tmp_path: Path) -> None:
    _make_dataset(tmp_path)
    report = audit_dataset(tmp_path)
    payload = report.to_dict()
    assert report.ok is True
    assert payload["schema"] == "tfg.yolo26.dataset-audit.v1"
    assert payload["totals"]["images"] == 2
    assert payload["totals"]["labels"] == 2
    assert payload["class_balance"][0]["count"] == 1
    assert payload["class_balance"][1]["count"] == 1
    assert payload["color_counts"] == {"green": 1, "orange": 1}
    assert payload["orphan_images"] == []


def test_unlabeled_image_is_error(tmp_path: Path) -> None:
    _make_dataset(tmp_path)
    (tmp_path / "images" / "train" / "img3.png").write_bytes(b"image-three")
    report = audit_dataset(tmp_path)
    assert report.ok is False
    assert "images/train/img3.png" in report.orphan_images
    assert any("images have no label file" in err for err in report.errors)


def test_invalid_class_id_is_error(tmp_path: Path) -> None:
    _make_dataset(tmp_path)
    (tmp_path / "labels" / "train" / "img2.txt").write_text(
        "99 0.4 0.4 0.1 0.3\n", encoding="utf-8"
    )
    report = audit_dataset(tmp_path)
    assert report.ok is False
    assert report.invalid_labels
    assert any("invalid YOLO annotation" in err for err in report.errors)


def test_split_leakage_detected(tmp_path: Path) -> None:
    _make_dataset(tmp_path)
    (tmp_path / "images" / "val").mkdir(parents=True)
    (tmp_path / "labels" / "val").mkdir(parents=True)
    # Misma imagen (mismos bytes) en train y val => fuga.
    (tmp_path / "images" / "val" / "img1.png").write_bytes(b"image-one")
    (tmp_path / "labels" / "val" / "img1.txt").write_text(
        "0 0.5 0.5 0.2 0.2\n", encoding="utf-8"
    )
    report = audit_dataset(tmp_path)
    assert report.split_leakage
    assert any("split leakage" in err for err in report.errors)


def test_orphan_label_is_error(tmp_path: Path) -> None:
    _make_dataset(tmp_path)
    (tmp_path / "labels" / "train" / "ghost.txt").write_text(
        "0 0.5 0.5 0.2 0.2\n", encoding="utf-8"
    )
    report = audit_dataset(tmp_path)
    assert "labels/train/ghost.txt" in report.orphan_labels
    assert report.ok is False
    assert any("labels have no image file" in err for err in report.errors)


def test_missing_dataset_is_error(tmp_path: Path) -> None:
    report = audit_dataset(tmp_path / "nope")
    assert report.ok is False


def test_outputs_are_deterministic(tmp_path: Path) -> None:
    _make_dataset(tmp_path)
    a = report_to_json(audit_dataset(tmp_path))
    b = report_to_json(audit_dataset(tmp_path))
    assert a == b
    parsed = json.loads(a)
    assert parsed["schema"] == "tfg.yolo26.dataset-audit.v1"
    md = report_to_markdown(audit_dataset(tmp_path))
    assert "YOLO26 dataset audit" in md
    assert "ball_orange: 1" in md


def test_main_exit_codes(tmp_path: Path, capsys) -> None:
    _make_dataset(tmp_path)
    assert main(["--dataset", str(tmp_path), "--format", "json"]) == 0
    # Introduce un error y comprueba exit 1, salvo --report-only.
    (tmp_path / "images" / "train" / "img3.png").write_bytes(b"x")
    assert main(["--dataset", str(tmp_path), "--format", "json"]) == 1
    assert main(["--dataset", str(tmp_path), "--format", "json", "--report-only"]) == 0
