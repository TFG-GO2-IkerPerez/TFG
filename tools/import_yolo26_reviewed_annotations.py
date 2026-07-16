"""Import explicitly reviewed YOLO26 annotations into deterministic local splits.

The tool bridges a read-only capture directory and
``prepare_yolo26_lab_dataset.py``. It intentionally does not annotate images,
open a GUI, load a model, access the network, or train anything. Every captured
frame must have a reviewed include/exclude decision before it can be imported.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import re
import shutil
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

import yaml

from prepare_yolo26_lab_dataset import CANONICAL_CLASSES, load_pipeline_config

CAPTURE_SCHEMA = "tfg.yolo26.lab-capture.v1"
REVIEW_SCHEMA = "tfg.yolo26.reviewed-annotations.v1"
IMPORT_SCHEMA = "tfg.yolo26.reviewed-annotation-import.v1"
SPLITS = ("train", "val", "test")
_GROUP_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,119}$")


class ReviewedAnnotationImportError(ValueError):
    """Raised when reviewed annotations cannot safely become a source dataset."""


@dataclass(frozen=True)
class CapturedFrame:
    image: str
    sha256: str


@dataclass(frozen=True)
class ReviewedDecision:
    image: str
    group_id: str
    label: Path | None
    label_content: bytes | None


def _canonical_json(payload: object) -> bytes:
    return json.dumps(
        payload, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def _sha256_bytes(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _stable_hash(entries: Iterable[tuple[str, bytes]]) -> str:
    digest = hashlib.sha256()
    for relative, content in sorted(entries, key=lambda item: item[0]):
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(hashlib.sha256(content).digest())
        digest.update(b"\0")
    return digest.hexdigest()


def _stable_digest_hash(entries: Iterable[tuple[str, str]]) -> str:
    """Hash a named tree from existing SHA-256 values without loading images."""

    digest = hashlib.sha256()
    for relative, content_sha256 in sorted(entries, key=lambda item: item[0]):
        if len(content_sha256) != 64:
            raise ReviewedAnnotationImportError(
                f"invalid SHA-256 while hashing imported source: {relative}"
            )
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(bytes.fromhex(content_sha256))
        digest.update(b"\0")
    return digest.hexdigest()


def _capture_frames_hash(frames: Iterable[CapturedFrame]) -> str:
    digest = hashlib.sha256()
    for frame in sorted(frames, key=lambda item: item.image):
        digest.update(frame.image.encode("utf-8"))
        digest.update(b"\0")
        digest.update(frame.sha256.encode("ascii"))
        digest.update(b"\0")
    return digest.hexdigest()


def _load_json(path: Path, label: str) -> dict[str, Any]:
    resolved = path.expanduser().resolve()
    if not resolved.is_file():
        raise ReviewedAnnotationImportError(f"{label} does not exist: {resolved}")
    try:
        payload = json.loads(resolved.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ReviewedAnnotationImportError(f"cannot parse {label}: {exc}") from exc
    if not isinstance(payload, dict):
        raise ReviewedAnnotationImportError(f"{label} root must be an object")
    return payload


def _relative_local_path(raw: object, root: Path, field: str) -> Path:
    if not isinstance(raw, str) or not raw.strip():
        raise ReviewedAnnotationImportError(
            f"{field} must be a non-empty relative path"
        )
    candidate = Path(raw)
    if candidate.is_absolute() or ".." in candidate.parts:
        raise ReviewedAnnotationImportError(f"{field} must stay inside its local root")
    resolved = (root / candidate).resolve()
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise ReviewedAnnotationImportError(f"{field} escapes its local root") from exc
    return resolved


def _capture_core_hash(payload: dict[str, Any]) -> str:
    core = copy.deepcopy(payload)
    hashes = core.get("hashes")
    if isinstance(hashes, dict):
        hashes.pop("manifest_core_sha256", None)
    return _sha256_bytes(_canonical_json(core))


def load_capture_frames(
    capture_dir: Path,
) -> tuple[Path, dict[str, Any], dict[str, CapturedFrame]]:
    root = capture_dir.expanduser().resolve()
    manifest_path = root / "capture_manifest.json"
    manifest = _load_json(manifest_path, "capture manifest")
    if manifest.get("schema") != CAPTURE_SCHEMA or manifest.get("ok") is not True:
        raise ReviewedAnnotationImportError(
            "capture manifest is not an accepted local capture"
        )
    hashes = manifest.get("hashes")
    if not isinstance(hashes, dict):
        raise ReviewedAnnotationImportError("capture manifest hashes must be an object")
    if hashes.get("manifest_core_sha256") != _capture_core_hash(manifest):
        raise ReviewedAnnotationImportError("capture manifest core hash does not match")
    raw_frames = manifest.get("frames")
    if not isinstance(raw_frames, list) or not raw_frames:
        raise ReviewedAnnotationImportError(
            "capture manifest must contain captured frames"
        )

    frames: dict[str, CapturedFrame] = {}
    for item in raw_frames:
        if not isinstance(item, dict):
            raise ReviewedAnnotationImportError(
                "capture manifest frame entries must be objects"
            )
        image = str(item.get("path", ""))
        if not image.startswith("images/") or image in frames:
            raise ReviewedAnnotationImportError(
                "capture frame paths must be unique images/* paths"
            )
        expected_sha = str(item.get("sha256", ""))
        if len(expected_sha) != 64:
            raise ReviewedAnnotationImportError(
                "capture frame SHA-256 values must be present"
            )
        image_path = _relative_local_path(image, root, "capture frame path")
        if not image_path.is_file() or _sha256_file(image_path) != expected_sha:
            raise ReviewedAnnotationImportError(
                f"capture frame integrity check failed: {image}"
            )
        frames[image] = CapturedFrame(image=image, sha256=expected_sha)
    if hashes.get("frames_sha256") != _capture_frames_hash(frames.values()):
        raise ReviewedAnnotationImportError("capture frame-set hash does not match")
    return root, manifest, frames


def _normalized_yolo_label(path: Path, class_count: int) -> bytes:
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeError) as exc:
        raise ReviewedAnnotationImportError(
            f"cannot read reviewed label {path}: {exc}"
        ) from exc
    normalized: list[str] = []
    for number, raw in enumerate(lines, start=1):
        fields = raw.split()
        if len(fields) != 5:
            raise ReviewedAnnotationImportError(
                f"{path}:{number}: reviewed labels require five YOLO fields"
            )
        try:
            class_id = int(fields[0])
            coordinates = [float(value) for value in fields[1:]]
        except ValueError as exc:
            raise ReviewedAnnotationImportError(
                f"{path}:{number}: reviewed label contains a non-numeric field"
            ) from exc
        if not 0 <= class_id < class_count:
            raise ReviewedAnnotationImportError(
                f"{path}:{number}: class id is outside the canonical taxonomy"
            )
        center_x, center_y, width, height = coordinates
        if not all(math.isfinite(value) for value in coordinates) or not (
            0.0 <= center_x <= 1.0
            and 0.0 <= center_y <= 1.0
            and 0.0 < width <= 1.0
            and 0.0 < height <= 1.0
        ):
            raise ReviewedAnnotationImportError(
                f"{path}:{number}: YOLO coordinates must be normalized with positive size"
            )
        normalized.append(" ".join([str(class_id), *fields[1:]]))
    if not normalized:
        raise ReviewedAnnotationImportError(f"reviewed include label is empty: {path}")
    return ("\n".join(normalized) + "\n").encode("utf-8")


def load_reviewed_decisions(
    reviewed_labels: Path,
    frames: dict[str, CapturedFrame],
    *,
    capture_manifest_sha256: str,
    class_count: int,
) -> tuple[Path, dict[str, Any], list[ReviewedDecision]]:
    root = reviewed_labels.expanduser().resolve()
    manifest_path = root / "review_manifest.json"
    manifest = _load_json(manifest_path, "review manifest")
    if manifest.get("schema") != REVIEW_SCHEMA:
        raise ReviewedAnnotationImportError(
            f"review manifest schema must be {REVIEW_SCHEMA}"
        )
    if manifest.get("review_status") != "accepted":
        raise ReviewedAnnotationImportError(
            "review manifest must have review_status 'accepted'"
        )
    if manifest.get("capture_manifest_sha256") != capture_manifest_sha256:
        raise ReviewedAnnotationImportError(
            "review manifest does not bind this capture manifest"
        )
    raw_decisions = manifest.get("decisions")
    if not isinstance(raw_decisions, list):
        raise ReviewedAnnotationImportError("review manifest decisions must be a list")

    decisions: list[ReviewedDecision] = []
    seen_images: set[str] = set()
    for item in raw_decisions:
        if not isinstance(item, dict):
            raise ReviewedAnnotationImportError("review decisions must be objects")
        image = str(item.get("image", ""))
        if image not in frames or image in seen_images:
            raise ReviewedAnnotationImportError(
                "each captured image needs exactly one review decision"
            )
        seen_images.add(image)
        if item.get("reviewed") is not True:
            raise ReviewedAnnotationImportError(
                f"review decision is not explicitly reviewed: {image}"
            )
        group_id = str(item.get("group_id", "")).strip()
        if not _GROUP_ID.fullmatch(group_id):
            raise ReviewedAnnotationImportError(
                f"invalid group_id for reviewed image: {image}"
            )
        decision = item.get("decision")
        raw_label = item.get("label")
        if decision == "include":
            label = _relative_local_path(raw_label, root, f"reviewed label for {image}")
            try:
                label.relative_to((root / "labels").resolve())
            except ValueError as exc:
                raise ReviewedAnnotationImportError(
                    f"reviewed label for {image} must be under labels/"
                ) from exc
            if label.suffix.lower() != ".txt" or not label.is_file():
                raise ReviewedAnnotationImportError(
                    f"missing reviewed label for {image}"
                )
            content = _normalized_yolo_label(label, class_count)
        elif decision == "exclude":
            if raw_label not in (None, ""):
                raise ReviewedAnnotationImportError(
                    f"excluded image must not reference a label: {image}"
                )
            label = None
            content = None
        else:
            raise ReviewedAnnotationImportError(
                f"review decision must be include or exclude: {image}"
            )
        decisions.append(
            ReviewedDecision(
                image=image, group_id=group_id, label=label, label_content=content
            )
        )
    if seen_images != set(frames):
        raise ReviewedAnnotationImportError(
            "review manifest must decide every captured image"
        )
    included = [item for item in decisions if item.label_content is not None]
    if not included:
        raise ReviewedAnnotationImportError(
            "review manifest contains no accepted annotations"
        )
    duplicate_images: dict[str, list[str]] = {}
    for item in included:
        duplicate_images.setdefault(frames[item.image].sha256, []).append(item.image)
    duplicates = [paths for paths in duplicate_images.values() if len(paths) > 1]
    if duplicates:
        raise ReviewedAnnotationImportError(
            f"duplicate reviewed image content is not importable: {sorted(duplicates)[0]}"
        )
    return root, manifest, decisions


def _parse_ratios(raw: str) -> tuple[int, int, int]:
    try:
        values = tuple(int(value.strip()) for value in raw.split(","))
    except ValueError as exc:
        raise ReviewedAnnotationImportError(
            "split ratios must be three positive integers"
        ) from exc
    if len(values) != len(SPLITS) or any(value <= 0 for value in values):
        raise ReviewedAnnotationImportError(
            "split ratios must be three positive integers"
        )
    return values  # type: ignore[return-value]


def deterministic_group_splits(
    group_ids: Iterable[str], *, seed: int, ratios: tuple[int, int, int]
) -> dict[str, str]:
    groups = sorted(set(group_ids))
    if len(groups) < len(SPLITS):
        raise ReviewedAnnotationImportError(
            "at least three reviewed groups are required for train, val and test"
        )
    ordered = sorted(
        groups,
        key=lambda group: (_sha256_bytes(f"{seed}\0{group}".encode("utf-8")), group),
    )
    counts = [1, 1, 1]
    for _ in range(len(ordered) - len(SPLITS)):
        target = max(
            range(len(SPLITS)),
            key=lambda index: (ratios[index] / counts[index], ratios[index], -index),
        )
        counts[target] += 1
    result: dict[str, str] = {}
    offset = 0
    for split, count in zip(SPLITS, counts):
        for group in ordered[offset : offset + count]:
            result[group] = split
        offset += count
    return result


def import_reviewed_annotations(
    config_path: Path,
    capture_dir: Path,
    reviewed_labels: Path,
    output_root: Path,
    *,
    ratios: str = "80,10,10",
) -> dict[str, Any]:
    config_path = config_path.expanduser().resolve()
    config = load_pipeline_config(config_path)
    classes = tuple(config["classes"])
    if classes != CANONICAL_CLASSES:
        raise ReviewedAnnotationImportError("pipeline classes must be canonical")
    output = output_root.expanduser().resolve()
    if output.exists():
        raise ReviewedAnnotationImportError(
            f"output path must not already exist: {output}"
        )
    split_ratios = _parse_ratios(ratios)
    capture_root, capture_manifest, frames = load_capture_frames(capture_dir)
    capture_manifest_path = capture_root / "capture_manifest.json"
    review_root, review_manifest, decisions = load_reviewed_decisions(
        reviewed_labels,
        frames,
        capture_manifest_sha256=_sha256_file(capture_manifest_path),
        class_count=len(classes),
    )
    included = [item for item in decisions if item.label_content is not None]
    group_splits = deterministic_group_splits(
        (item.group_id for item in included),
        seed=int(config["seed"]),
        ratios=split_ratios,
    )

    output.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(
        tempfile.mkdtemp(prefix=f".{output.name}.partial-", dir=output.parent)
    )
    try:
        source_entries: list[tuple[str, str]] = []
        split_counts = {
            split: {"images": 0, "annotations": 0, "groups": set()} for split in SPLITS
        }
        imported_items: list[dict[str, str]] = []
        for item in sorted(included, key=lambda value: value.image):
            split = group_splits[item.group_id]
            relative = Path(item.image).relative_to("images")
            source_image = capture_root / item.image
            destination_image = staging / "images" / split / relative
            destination_label = (
                staging / "labels" / split / relative.with_suffix(".txt")
            )
            destination_image.parent.mkdir(parents=True, exist_ok=True)
            destination_label.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source_image, destination_image)
            destination_label.write_bytes(item.label_content or b"")
            source_entries.extend(
                (
                    (
                        f"images/{split}/{relative.as_posix()}",
                        frames[item.image].sha256,
                    ),
                    (
                        f"labels/{split}/{relative.with_suffix('.txt').as_posix()}",
                        _sha256_bytes(item.label_content or b""),
                    ),
                )
            )
            split_counts[split]["images"] += 1
            split_counts[split]["annotations"] += len(
                (item.label_content or b"").splitlines()
            )
            split_counts[split]["groups"].add(item.group_id)
            imported_items.append(
                {"image": item.image, "group_id": item.group_id, "split": split}
            )
        if any(not split_counts[split]["images"] for split in SPLITS):
            raise ReviewedAnnotationImportError(
                "every deterministic split must contain reviewed images"
            )
        dataset_payload = {
            "path": ".",
            "train": "images/train",
            "val": "images/val",
            "test": "images/test",
            "nc": len(classes),
            "names": list(classes),
        }
        dataset_yaml = staging / "data.yaml"
        dataset_yaml.write_text(
            yaml.safe_dump(dataset_payload, sort_keys=False, allow_unicode=False),
            encoding="utf-8",
        )
        source_entries.append(("data.yaml", _sha256_file(dataset_yaml)))
        review_entries = [
            (
                "review_manifest.json",
                (review_root / "review_manifest.json").read_bytes(),
            )
        ]
        review_entries.extend(
            (f"{item.image}.txt", item.label_content or b"") for item in included
        )
        report: dict[str, Any] = {
            "schema": IMPORT_SCHEMA,
            "ok": True,
            "capture_session_id": capture_manifest.get("session_id"),
            "classes": list(classes),
            "seed": int(config["seed"]),
            "split_ratios": dict(zip(SPLITS, split_ratios)),
            "splits": {
                split: {
                    "images": split_counts[split]["images"],
                    "annotations": split_counts[split]["annotations"],
                    "groups": sorted(split_counts[split]["groups"]),
                }
                for split in SPLITS
            },
            "review": {
                "accepted_images": len(included),
                "excluded_images": len(decisions) - len(included),
                "explicit_decisions": len(decisions),
            },
            "assignments": imported_items,
            "artifacts": {
                "source_yaml": "data.yaml",
                "import_manifest": "reviewed_import_manifest.json",
            },
            "hashes": {
                "config_sha256": _sha256_file(config_path),
                "capture_manifest_sha256": _sha256_file(capture_manifest_path),
                "capture_frames_sha256": str(
                    capture_manifest["hashes"]["frames_sha256"]
                ),
                "review_manifest_sha256": _sha256_file(
                    review_root / "review_manifest.json"
                ),
                "reviewed_content_sha256": _stable_hash(review_entries),
                "source_content_sha256": _stable_digest_hash(source_entries),
            },
            "safety": {
                "offline_only": True,
                "autolabel_used": False,
                "gui_used": False,
                "network_used": False,
                "model_loaded": False,
                "training_started": False,
            },
        }
        report["hashes"]["manifest_core_sha256"] = _sha256_bytes(
            _canonical_json(report)
        )
        (staging / "reviewed_import_manifest.json").write_text(
            json.dumps(report, indent=2, sort_keys=True, ensure_ascii=True) + "\n",
            encoding="utf-8",
        )
        staging.replace(output)
        return report
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--capture-dir", required=True, type=Path)
    parser.add_argument("--reviewed-labels", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--split-ratios", default="80,10,10")
    parser.add_argument("--report", type=Path, default=None)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        report = import_reviewed_annotations(
            args.config,
            args.capture_dir,
            args.reviewed_labels,
            args.output,
            ratios=args.split_ratios,
        )
    except (ReviewedAnnotationImportError, OSError, ValueError) as exc:
        print(
            json.dumps(
                {"schema": IMPORT_SCHEMA, "ok": False, "error": str(exc)},
                sort_keys=True,
            ),
            file=sys.stderr,
        )
        return 2
    rendered = json.dumps(report, indent=2, sort_keys=True, ensure_ascii=True) + "\n"
    if args.report is None:
        print(rendered, end="")
    else:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(rendered, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
