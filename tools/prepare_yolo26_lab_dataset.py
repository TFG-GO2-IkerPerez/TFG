"""Prepare a deterministic local YOLO26 dataset for the TFG laboratory.

The tool never downloads data. It filters and remaps a local YOLO detection
dataset into the canonical TFG class order, writes provenance hashes and emits
a machine-readable preparation report.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

import yaml

CANONICAL_CLASSES = (
    "person",
    "bottle",
    "cup",
    "backpack",
    "chair",
    "ball",
    "box",
    "button",
    "cone",
)
IMAGE_SUFFIXES = {".bmp", ".jpeg", ".jpg", ".png", ".tif", ".tiff", ".webp"}
REPORT_SCHEMA = "tfg.yolo26.lab-dataset-preparation.v1"


class DatasetPreparationError(ValueError):
    """Raised when local dataset inputs violate the pipeline contract."""


@dataclass(frozen=True)
class SourceDataset:
    yaml_path: Path
    root: Path
    names: tuple[str, ...]
    split_images: dict[str, Path]


def _is_remote(value: str) -> bool:
    lowered = value.strip().lower()
    return "://" in lowered or lowered.startswith(
        ("http:", "https:", "s3:", "gs:", "roboflow:")
    )


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _stable_tree_hash(entries: Iterable[tuple[str, bytes]]) -> str:
    digest = hashlib.sha256()
    for relative, content in sorted(entries, key=lambda item: item[0]):
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(hashlib.sha256(content).digest())
        digest.update(b"\0")
    return digest.hexdigest()


def compute_prepared_dataset_hash(root: Path) -> str:
    """Hash the canonical prepared dataset payload, excluding its manifest."""

    resolved = root.expanduser().resolve()
    dataset_yaml = resolved / "dataset.yaml"
    if not dataset_yaml.is_file():
        raise DatasetPreparationError(
            f"prepared dataset YAML is missing: {dataset_yaml}"
        )
    entries: list[tuple[str, bytes]] = [("dataset.yaml", dataset_yaml.read_bytes())]
    for directory in (resolved / "images", resolved / "labels"):
        if not directory.is_dir():
            raise DatasetPreparationError(
                f"prepared dataset directory is missing: {directory}"
            )
        entries.extend(
            (path.relative_to(resolved).as_posix(), path.read_bytes())
            for path in directory.rglob("*")
            if path.is_file()
        )
    return _stable_tree_hash(entries)


def _parse_names(raw: object) -> tuple[str, ...]:
    if isinstance(raw, list):
        names = [str(item).strip() for item in raw]
    elif isinstance(raw, dict):
        indexed = {int(key): str(value).strip() for key, value in raw.items()}
        if sorted(indexed) != list(range(len(indexed))):
            raise DatasetPreparationError(
                "source class ids must be contiguous from zero"
            )
        names = [indexed[index] for index in range(len(indexed))]
    else:
        raise DatasetPreparationError("source dataset names must be a list or mapping")
    if not names or any(not name for name in names):
        raise DatasetPreparationError("source dataset class names must be non-empty")
    return tuple(names)


def load_pipeline_config(path: Path) -> dict[str, Any]:
    resolved = path.expanduser().resolve()
    if not resolved.is_file():
        raise DatasetPreparationError(f"pipeline config does not exist: {resolved}")
    try:
        payload = yaml.safe_load(resolved.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        raise DatasetPreparationError(f"cannot parse pipeline config: {exc}") from exc
    if not isinstance(payload, dict):
        raise DatasetPreparationError("pipeline config root must be a mapping")
    classes = tuple(str(item) for item in payload.get("classes", []))
    if classes != CANONICAL_CLASSES:
        raise DatasetPreparationError(
            "pipeline classes must exactly match the canonical TFG order"
        )
    aliases = payload.get("source_aliases")
    if not isinstance(aliases, dict) or aliases.get("sports ball") != "ball":
        raise DatasetPreparationError("source_aliases must map 'sports ball' to 'ball'")
    unknown_targets = {str(value) for value in aliases.values()} - set(classes)
    if unknown_targets:
        raise DatasetPreparationError(
            f"source_aliases contains unknown canonical targets: {sorted(unknown_targets)}"
        )
    governance = payload.get("governance", {}).get("person", {})
    if governance.get("consent_required_for_collection") is not True:
        raise DatasetPreparationError("person collection must require consent")
    if governance.get("minimize_background_and_bystanders") is not True:
        raise DatasetPreparationError("person data minimization must be enabled")
    return payload


def _resolve_local(base: Path, raw: object, field: str) -> Path:
    if not isinstance(raw, str) or not raw.strip():
        raise DatasetPreparationError(f"{field} must be a non-empty local path")
    if _is_remote(raw):
        raise DatasetPreparationError(f"{field} cannot reference a remote resource")
    candidate = Path(raw).expanduser()
    return (candidate if candidate.is_absolute() else base / candidate).resolve()


def load_source_dataset(
    source_yaml: Path, required_splits: Iterable[str]
) -> SourceDataset:
    resolved = source_yaml.expanduser().resolve()
    if not resolved.is_file():
        raise DatasetPreparationError(f"source dataset YAML does not exist: {resolved}")
    try:
        payload = yaml.safe_load(resolved.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        raise DatasetPreparationError(
            f"cannot parse source dataset YAML: {exc}"
        ) from exc
    if not isinstance(payload, dict):
        raise DatasetPreparationError("source dataset YAML root must be a mapping")
    root_raw = payload.get("path", ".")
    root = _resolve_local(resolved.parent, root_raw, "source path")
    names = _parse_names(payload.get("names"))
    split_images: dict[str, Path] = {}
    for split in required_splits:
        split_images[split] = _resolve_local(root, payload.get(split), f"split {split}")
        if not split_images[split].is_dir():
            raise DatasetPreparationError(
                f"source image directory does not exist: {split_images[split]}"
            )
    return SourceDataset(resolved, root, names, split_images)


def _label_directory(image_directory: Path) -> Path:
    parts = list(image_directory.parts)
    indexes = [index for index, part in enumerate(parts) if part.lower() == "images"]
    if not indexes:
        raise DatasetPreparationError(
            f"source split path must contain an 'images' component: {image_directory}"
        )
    parts[indexes[-1]] = "labels"
    return Path(*parts)


def _parse_and_remap_label(
    path: Path,
    source_names: tuple[str, ...],
    aliases: dict[str, str],
    canonical_index: dict[str, int],
) -> list[str]:
    if not path.is_file():
        raise DatasetPreparationError(f"missing source label: {path}")
    remapped: list[str] = []
    for line_number, raw_line in enumerate(
        path.read_text(encoding="utf-8").splitlines(), start=1
    ):
        stripped = raw_line.strip()
        if not stripped:
            continue
        fields = stripped.split()
        if len(fields) != 5:
            raise DatasetPreparationError(
                f"{path}:{line_number}: detection labels require five fields"
            )
        try:
            source_id = int(fields[0])
            coordinates = [float(value) for value in fields[1:]]
        except ValueError as exc:
            raise DatasetPreparationError(
                f"{path}:{line_number}: label contains a non-numeric field"
            ) from exc
        if not 0 <= source_id < len(source_names):
            raise DatasetPreparationError(
                f"{path}:{line_number}: source class id is out of range"
            )
        if any(not 0.0 <= value <= 1.0 for value in coordinates):
            raise DatasetPreparationError(
                f"{path}:{line_number}: coordinates must be normalized to [0, 1]"
            )
        canonical_name = aliases.get(source_names[source_id].strip().lower())
        if canonical_name is None:
            continue
        remapped.append(" ".join([str(canonical_index[canonical_name]), *fields[1:]]))
    return remapped


def _copy_file(source: Path, destination: Path, mode: str) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    if mode == "copy":
        shutil.copy2(source, destination)
    elif mode == "hardlink":
        os.link(source, destination)
    else:
        raise DatasetPreparationError("copy_mode must be 'copy' or 'hardlink'")


def prepare_dataset(
    config_path: Path,
    source_yaml: Path,
    output_root: Path,
    *,
    copy_mode: str | None = None,
) -> dict[str, Any]:
    config_path = config_path.expanduser().resolve()
    config = load_pipeline_config(config_path)
    preparation = config.get("preparation", {})
    required_splits = tuple(
        preparation.get("required_splits", ("train", "val", "test"))
    )
    if required_splits != ("train", "val", "test"):
        raise DatasetPreparationError("required_splits must be [train, val, test]")
    source = load_source_dataset(source_yaml, required_splits)
    output = output_root.expanduser().resolve()
    if output.exists() and any(output.iterdir()):
        raise DatasetPreparationError(f"output directory must be empty: {output}")
    output.mkdir(parents=True, exist_ok=True)

    classes = tuple(config["classes"])
    canonical_index = {name: index for index, name in enumerate(classes)}
    aliases = {
        str(name).strip().lower(): str(target).strip()
        for name, target in config["source_aliases"].items()
    }
    include_empty = bool(preparation.get("include_empty_images", False))
    mode = copy_mode or str(preparation.get("copy_mode", "copy"))
    source_hash_entries: list[tuple[str, bytes]] = []
    output_hash_entries: list[tuple[str, bytes]] = []
    split_report: dict[str, dict[str, Any]] = {}

    for split in required_splits:
        image_root = source.split_images[split]
        label_root = _label_directory(image_root)
        if not label_root.is_dir():
            raise DatasetPreparationError(
                f"source label directory does not exist: {label_root}"
            )
        counts = {name: 0 for name in classes}
        selected = 0
        skipped = 0
        images = sorted(
            path
            for path in image_root.rglob("*")
            if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES
        )
        for image in images:
            relative = image.relative_to(image_root)
            source_label = label_root / relative.with_suffix(".txt")
            remapped = _parse_and_remap_label(
                source_label, source.names, aliases, canonical_index
            )
            if not remapped and not include_empty:
                skipped += 1
                continue
            label_content = ("\n".join(remapped) + ("\n" if remapped else "")).encode(
                "utf-8"
            )
            destination_image = output / "images" / split / relative
            destination_label = output / "labels" / split / relative.with_suffix(".txt")
            _copy_file(image, destination_image, mode)
            destination_label.parent.mkdir(parents=True, exist_ok=True)
            destination_label.write_bytes(label_content)
            image_content = image.read_bytes()
            source_hash_entries.extend(
                (
                    (f"{split}/images/{relative.as_posix()}", image_content),
                    (
                        f"{split}/labels/{relative.with_suffix('.txt').as_posix()}",
                        source_label.read_bytes(),
                    ),
                )
            )
            output_hash_entries.extend(
                (
                    (f"images/{split}/{relative.as_posix()}", image_content),
                    (
                        f"labels/{split}/{relative.with_suffix('.txt').as_posix()}",
                        label_content,
                    ),
                )
            )
            for line in remapped:
                counts[classes[int(line.split()[0])]] += 1
            selected += 1
        split_report[split] = {
            "selected_images": selected,
            "skipped_images": skipped,
            "annotations_by_class": counts,
        }

    dataset_yaml = output / "dataset.yaml"
    dataset_payload = {
        "path": ".",
        "train": "images/train",
        "val": "images/val",
        "test": "images/test",
        "nc": len(classes),
        "names": list(classes),
    }
    dataset_yaml.write_text(
        yaml.safe_dump(dataset_payload, sort_keys=False, allow_unicode=False),
        encoding="utf-8",
    )
    output_hash_entries.append(("dataset.yaml", dataset_yaml.read_bytes()))
    report = {
        "schema": REPORT_SCHEMA,
        "ok": True,
        "pipeline_version": str(config.get("pipeline_version", "unknown")),
        "seed": int(config["seed"]),
        "classes": list(classes),
        "source_yaml": str(source.yaml_path),
        "output_root": str(output),
        "dataset_yaml": str(dataset_yaml),
        "hashes": {
            "config_sha256": _sha256_file(config_path),
            "source_yaml_sha256": _sha256_file(source.yaml_path),
            "source_content_sha256": _stable_tree_hash(source_hash_entries),
            "dataset_sha256": _stable_tree_hash(output_hash_entries),
        },
        "splits": split_report,
        "person_data_governance": config["governance"]["person"],
        "reproduce": {
            "command": [
                sys.executable,
                str(Path(__file__).resolve()),
                "--config",
                str(config_path),
                "--source-yaml",
                str(source.yaml_path),
                "--output",
                str(output),
                "--copy-mode",
                mode,
            ]
        },
    }
    (output / "dataset_manifest.json").write_text(
        json.dumps(report, indent=2, sort_keys=True, ensure_ascii=True) + "\n",
        encoding="utf-8",
    )
    return report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--source-yaml", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--copy-mode", choices=("copy", "hardlink"), default=None)
    parser.add_argument("--report", type=Path, default=None)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        report = prepare_dataset(
            args.config, args.source_yaml, args.output, copy_mode=args.copy_mode
        )
    except (DatasetPreparationError, OSError) as exc:
        print(
            json.dumps({"schema": REPORT_SCHEMA, "ok": False, "error": str(exc)}),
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
