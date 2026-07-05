"""Audit a YOLO26 detection dataset without Ultralytics or network access.

The expected layout is ``images/{train,val,test}`` mirrored by
``labels/{train,val,test}``. Class names and split paths come from a local YOLO
YAML file. The command emits a deterministic JSON report and returns a non-zero
exit code when structural or annotation errors are found.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

import yaml

SPLITS = ("train", "val", "test")
DISCOVERABLE_SPLITS = ("train", "val", "valid", "test")
IMAGE_SUFFIXES = {".bmp", ".jpeg", ".jpg", ".png", ".tif", ".tiff", ".webp"}
YAML_CANDIDATES = ("data.yaml", "data.yml", "dataset.yaml", "dataset.yml")
REPORT_SCHEMA = "tfg.yolo26.dataset-audit.v1"
COLOR_TOKENS = (
    "orange",
    "blue",
    "green",
    "red",
    "yellow",
    "black",
    "white",
    "gray",
    "grey",
    "naranja",
    "azul",
    "verde",
    "rojo",
    "amarillo",
    "gris",
)


@dataclass
class SplitStats:
    image_count: int = 0
    label_count: int = 0
    annotation_count: int = 0
    class_counts: Counter[int] = field(default_factory=Counter)

    def to_dict(self, class_names: list[str]) -> dict[str, object]:
        return {
            "image_count": self.image_count,
            "label_count": self.label_count,
            "annotation_count": self.annotation_count,
            "class_counts": {
                class_names[class_id]: self.class_counts.get(class_id, 0)
                for class_id in range(len(class_names))
            },
        }


@dataclass
class AuditReport:
    dataset: str
    yaml_file: str | None = None
    class_names: list[str] = field(default_factory=list)
    splits: dict[str, SplitStats] = field(default_factory=dict)
    orphan_images: list[str] = field(default_factory=list)
    orphan_labels: list[str] = field(default_factory=list)
    duplicate_images: list[list[str]] = field(default_factory=list)
    split_leakage: list[dict[str, object]] = field(default_factory=list)
    invalid_labels: list[dict[str, object]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    imbalance_ratio: float | None = None

    @property
    def ok(self) -> bool:
        return not self.errors

    def to_dict(self) -> dict[str, object]:
        total_counts: Counter[int] = Counter()
        for stats in self.splits.values():
            total_counts.update(stats.class_counts)
        total_annotations = sum(total_counts.values())
        class_balance = []
        for class_id, name in enumerate(self.class_names):
            count = total_counts.get(class_id, 0)
            fraction = count / total_annotations if total_annotations else 0.0
            class_balance.append(
                {
                    "class_id": class_id,
                    "name": name,
                    "count": count,
                    "fraction": round(fraction, 6),
                }
            )
        color_counts: Counter[str] = Counter()
        for class_id, count in total_counts.items():
            if 0 <= class_id < len(self.class_names):
                color = _color_of(self.class_names[class_id])
                if color:
                    color_counts[color] += count
        return {
            "schema": REPORT_SCHEMA,
            "ok": self.ok,
            "dataset": self.dataset,
            "yaml_file": self.yaml_file,
            "classes": self.class_names,
            "totals": {
                "images": sum(item.image_count for item in self.splits.values()),
                "labels": sum(item.label_count for item in self.splits.values()),
                "annotations": total_annotations,
            },
            "splits": {
                name: self.splits[name].to_dict(self.class_names)
                for name in SPLITS
                if name in self.splits
            },
            "class_balance": class_balance,
            "color_counts": dict(sorted(color_counts.items())),
            "imbalance_ratio": (
                None if self.imbalance_ratio is None else round(self.imbalance_ratio, 6)
            ),
            "orphan_images": sorted(self.orphan_images),
            "orphan_labels": sorted(self.orphan_labels),
            "duplicate_images": [sorted(group) for group in self.duplicate_images],
            "split_leakage": sorted(
                self.split_leakage,
                key=lambda item: (
                    str(item.get("sha256", "")),
                    ",".join(str(loc) for loc in item.get("locations", [])),
                ),
            ),
            "invalid_labels": sorted(
                self.invalid_labels,
                key=lambda item: (str(item["path"]), int(item["line"])),
            ),
            "errors": sorted(self.errors),
            "warnings": sorted(self.warnings),
        }


def _relative(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def _color_of(name: str) -> str | None:
    lowered = name.lower()
    for token in COLOR_TOKENS:
        if token in lowered:
            return token
    return None


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    digest.update(path.read_bytes())
    return digest.hexdigest()


def _find_yaml(root: Path, explicit: Path | None) -> Path | None:
    if explicit is not None:
        candidate = explicit if explicit.is_absolute() else root / explicit
        return candidate
    for name in YAML_CANDIDATES:
        candidate = root / name
        if candidate.is_file():
            return candidate
    return None


def _parse_class_names(raw_names: object) -> list[str]:
    if isinstance(raw_names, list):
        names = raw_names
    elif isinstance(raw_names, dict):
        indexed: dict[int, object] = {}
        for raw_key, value in raw_names.items():
            try:
                key = int(raw_key)
            except (TypeError, ValueError) as exc:
                raise ValueError("YAML names keys must be integer class ids") from exc
            indexed[key] = value
        expected = list(range(len(indexed)))
        if sorted(indexed) != expected:
            raise ValueError("YAML names class ids must be contiguous from zero")
        names = [indexed[index] for index in expected]
    else:
        raise ValueError("YAML names must be a list or an id-to-name mapping")

    if not names or not all(isinstance(name, str) and name.strip() for name in names):
        raise ValueError("YAML names must contain non-empty class names")
    normalized = [str(name).strip() for name in names]
    if len(set(normalized)) != len(normalized):
        raise ValueError("YAML class names must be unique")
    return normalized


def _load_names_file(
    root: Path,
    names_file: Path | None,
    report: AuditReport,
) -> list[str]:
    candidates = [names_file] if names_file is not None else []
    candidates.extend([root / "classes.txt", root / "names.txt"])
    for candidate in candidates:
        if candidate is None:
            continue
        path = candidate if candidate.is_absolute() else root / candidate
        if not path.is_file():
            continue
        try:
            names = [
                line.strip()
                for line in path.read_text(encoding="utf-8-sig").splitlines()
                if line.strip()
            ]
            report.yaml_file = str(path.resolve())
            return _parse_class_names(names)
        except (OSError, ValueError) as exc:
            report.errors.append(f"could not parse class names file: {exc}")
            return []
    report.errors.append("no local dataset YAML or class names file was found")
    return []


def _is_remote_reference(value: str) -> bool:
    lowered = value.strip().lower()
    return "://" in lowered or lowered.startswith(("http:", "https:", "rtsp:"))


def _load_dataset_yaml(
    root: Path,
    yaml_path: Path | None,
    report: AuditReport,
    *,
    required_splits: tuple[str, ...] = SPLITS,
) -> list[str]:
    if yaml_path is None or not yaml_path.is_file():
        report.errors.append("no local dataset YAML file was found")
        return []
    report.yaml_file = str(yaml_path.resolve())
    try:
        payload = yaml.safe_load(yaml_path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        report.errors.append(f"could not parse dataset YAML: {exc}")
        return []
    if not isinstance(payload, dict):
        report.errors.append("dataset YAML root must be a mapping")
        return []

    try:
        class_names = _parse_class_names(payload.get("names"))
    except ValueError as exc:
        report.errors.append(str(exc))
        class_names = []

    declared_count = payload.get("nc")
    if declared_count is not None and class_names:
        try:
            matches = int(declared_count) == len(class_names)
        except (TypeError, ValueError):
            matches = False
        if not matches:
            report.errors.append("YAML nc does not match the number of class names")

    raw_base = payload.get("path", ".")
    if not isinstance(raw_base, str) or _is_remote_reference(raw_base):
        report.errors.append("YAML path must be a local filesystem path")
        dataset_base = root.resolve()
    else:
        base_path = Path(raw_base).expanduser()
        if not base_path.is_absolute():
            base_path = yaml_path.parent / base_path
        dataset_base = base_path.resolve()

    for split in required_splits:
        declared = payload.get(split)
        if not isinstance(declared, str) or not declared.strip():
            report.errors.append(f"YAML split '{split}' must be a local path")
            continue
        if _is_remote_reference(declared):
            report.errors.append(f"YAML split '{split}' must not use a remote source")
            continue
        declared_path = Path(declared).expanduser()
        if not declared_path.is_absolute():
            declared_path = dataset_base / declared_path
        expected = (root / "images" / split).resolve()
        if declared_path.resolve() != expected:
            report.errors.append(f"YAML split '{split}' must reference images/{split}")
    return class_names


def _record_label_issue(
    report: AuditReport,
    label_path: Path,
    root: Path,
    line_number: int,
    reason: str,
) -> None:
    report.invalid_labels.append(
        {
            "path": _relative(label_path, root),
            "line": line_number,
            "reason": reason,
        }
    )


def _parse_label_file(
    label_path: Path,
    root: Path,
    class_count: int,
    report: AuditReport,
) -> Counter[int]:
    counts: Counter[int] = Counter()
    try:
        lines = label_path.read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeError) as exc:
        _record_label_issue(report, label_path, root, 0, f"unreadable label: {exc}")
        return counts

    for line_number, raw_line in enumerate(lines, start=1):
        line = raw_line.strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) != 5:
            _record_label_issue(
                report,
                label_path,
                root,
                line_number,
                "expected: class_id center_x center_y width height",
            )
            continue
        try:
            class_id = int(parts[0])
        except ValueError:
            _record_label_issue(
                report, label_path, root, line_number, "class id is not an integer"
            )
            continue
        if not 0 <= class_id < class_count:
            _record_label_issue(
                report,
                label_path,
                root,
                line_number,
                f"class id {class_id} is outside [0, {class_count - 1}]",
            )
            continue
        try:
            center_x, center_y, width, height = (float(value) for value in parts[1:])
        except ValueError:
            _record_label_issue(
                report, label_path, root, line_number, "coordinates are not numeric"
            )
            continue
        coordinates = (center_x, center_y, width, height)
        if not all(math.isfinite(value) for value in coordinates):
            _record_label_issue(
                report, label_path, root, line_number, "coordinates must be finite"
            )
            continue
        if not (
            0.0 <= center_x <= 1.0
            and 0.0 <= center_y <= 1.0
            and 0.0 < width <= 1.0
            and 0.0 < height <= 1.0
        ):
            _record_label_issue(
                report,
                label_path,
                root,
                line_number,
                "YOLO coordinates must be normalized to [0, 1] with positive size",
            )
            continue
        counts[class_id] += 1
    return counts


def _files_by_stem(paths: Iterable[Path], base: Path) -> dict[str, list[Path]]:
    result: dict[str, list[Path]] = {}
    for path in paths:
        key = path.relative_to(base).with_suffix("").as_posix()
        result.setdefault(key, []).append(path)
    return result


def _image_dir(root: Path, split: str) -> Path:
    return root / "images" if split == "__all__" else root / "images" / split


def _label_dir(root: Path, split: str) -> Path:
    return root / "labels" if split == "__all__" else root / "labels" / split


def _discover_splits(root: Path) -> list[str]:
    images_root = root / "images"
    if not images_root.is_dir():
        return []
    splits = [
        child.name
        for child in sorted(images_root.iterdir())
        if child.is_dir() and child.name in DISCOVERABLE_SPLITS
    ]
    return splits or ["__all__"]


def _iter_images(directory: Path) -> list[Path]:
    if not directory.is_dir():
        return []
    return sorted(
        path
        for path in directory.rglob("*")
        if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES
    )


def _audit_split(
    root: Path,
    split: str,
    class_count: int,
    report: AuditReport,
) -> SplitStats:
    image_dir = _image_dir(root, split)
    label_dir = _label_dir(root, split)
    stats = SplitStats()
    report.splits[split] = stats
    missing = False
    for directory in (image_dir, label_dir):
        if not directory.is_dir():
            report.errors.append(f"missing directory: {_relative(directory, root)}")
            missing = True
    if missing:
        return stats

    images = _iter_images(image_dir)
    labels = sorted(path for path in label_dir.rglob("*.txt") if path.is_file())
    stats.image_count = len(images)
    stats.label_count = len(labels)
    images_by_stem = _files_by_stem(images, image_dir)
    labels_by_stem = _files_by_stem(labels, label_dir)

    for stem in sorted(set(images_by_stem) - set(labels_by_stem)):
        report.orphan_images.extend(
            _relative(path, root) for path in images_by_stem[stem]
        )
    for stem in sorted(set(labels_by_stem) - set(images_by_stem)):
        report.orphan_labels.extend(
            _relative(path, root) for path in labels_by_stem[stem]
        )

    for stem in sorted(set(images_by_stem) & set(labels_by_stem)):
        if len(images_by_stem[stem]) > 1:
            report.errors.append(f"multiple images share label stem '{split}/{stem}'")
        if len(labels_by_stem[stem]) > 1:
            report.errors.append(f"multiple labels share image stem '{split}/{stem}'")
        label_counts = _parse_label_file(
            labels_by_stem[stem][0], root, class_count, report
        )
        stats.class_counts.update(label_counts)
        stats.annotation_count += sum(label_counts.values())

    if not images:
        report.errors.append(f"split '{split}' contains no supported images")
    return stats


def _detect_duplicate_images(
    root: Path,
    splits: Iterable[str],
    report: AuditReport,
) -> None:
    hash_to_locations: dict[str, list[tuple[str, str]]] = {}
    for split in splits:
        for image in _iter_images(_image_dir(root, split)):
            try:
                digest = _sha256(image)
            except OSError as exc:
                report.errors.append(f"could not read image for duplicate check: {exc}")
                continue
            hash_to_locations.setdefault(digest, []).append(
                (split, _relative(image, root))
            )

    for digest, locations in sorted(hash_to_locations.items()):
        if len(locations) <= 1:
            continue
        rel_paths = sorted(path for _split, path in locations)
        report.duplicate_images.append(rel_paths)
        split_names = {split for split, _path in locations}
        if len(split_names) > 1 and split_names != {"__all__"}:
            report.split_leakage.append({"sha256": digest[:12], "locations": rel_paths})

    if report.duplicate_images:
        report.warnings.append(f"{len(report.duplicate_images)} duplicate image groups")
    if report.split_leakage:
        report.errors.append(
            f"split leakage detected in {len(report.split_leakage)} image groups"
        )


def _evaluate_balance(
    report: AuditReport,
    class_count: int,
    warning_ratio: float,
) -> None:
    total_counts: Counter[int] = Counter()
    for stats in report.splits.values():
        total_counts.update(stats.class_counts)
    missing = [
        report.class_names[index]
        for index in range(class_count)
        if not total_counts[index]
    ]
    if missing:
        report.warnings.append("classes without annotations: " + ", ".join(missing))
    positive = [
        total_counts[index] for index in range(class_count) if total_counts[index] > 0
    ]
    if positive:
        report.imbalance_ratio = max(positive) / min(positive)
        if len(positive) > 1 and report.imbalance_ratio > warning_ratio:
            report.warnings.append(
                "class imbalance ratio "
                f"{report.imbalance_ratio:.2f} exceeds {warning_ratio:.2f}"
            )


def audit_dataset(
    dataset: Path,
    *,
    data_yaml: Path | None = None,
    names_file: Path | None = None,
    require_yaml: bool = True,
    required_splits: tuple[str, ...] | None = SPLITS,
    imbalance_warning_ratio: float = 10.0,
) -> AuditReport:
    """Validate a local YOLO detection dataset and return a JSON-ready report."""

    if imbalance_warning_ratio < 1.0:
        raise ValueError("imbalance_warning_ratio must be at least 1.0")
    root = dataset.expanduser().resolve()
    report = AuditReport(dataset=str(root))
    if not root.is_dir():
        report.errors.append(f"dataset directory does not exist: {root}")
        return report

    yaml_path = _find_yaml(root, data_yaml)
    if yaml_path is not None or require_yaml:
        class_names = _load_dataset_yaml(
            root,
            yaml_path,
            report,
            required_splits=required_splits or (),
        )
    else:
        class_names = _load_names_file(root, names_file, report)
    report.class_names = class_names

    splits_to_audit = (
        list(required_splits) if required_splits is not None else _discover_splits(root)
    )
    if not splits_to_audit:
        report.errors.append("no image splits were found under images/")
    for split in splits_to_audit:
        _audit_split(root, split, len(class_names), report)
    _detect_duplicate_images(root, splits_to_audit, report)

    if report.orphan_images:
        report.errors.append(f"{len(report.orphan_images)} images have no label file")
    if report.orphan_labels:
        report.errors.append(f"{len(report.orphan_labels)} labels have no image file")
    if report.invalid_labels:
        report.errors.append(
            f"{len(report.invalid_labels)} invalid YOLO annotation lines"
        )
    if class_names:
        _evaluate_balance(report, len(class_names), imbalance_warning_ratio)
    return report


def report_to_json(report: AuditReport, *, compact: bool = False) -> str:
    return json.dumps(
        report.to_dict(),
        ensure_ascii=False,
        indent=None if compact else 2,
        sort_keys=True,
    )


def report_to_markdown(report: AuditReport) -> str:
    payload = report.to_dict()
    lines = [
        f"# YOLO26 dataset audit: {payload['dataset']}",
        "",
        f"- Schema: {payload['schema']}",
        f"- Status: {'OK' if payload['ok'] else 'ERRORS'}",
        f"- Images: {payload['totals']['images']}",
        f"- Labels: {payload['totals']['labels']}",
        f"- Annotations: {payload['totals']['annotations']}",
        f"- Splits: {', '.join(payload['splits']) or '-'}",
        "",
        "## Classes",
        "",
    ]
    lines.extend(
        f"- {item['name']}: {item['count']} ({item['fraction']:.6f})"
        for item in payload["class_balance"]
    )
    if not payload["class_balance"]:
        lines.append("- (none)")
    lines.extend(["", "## Colors", ""])
    lines.extend(
        f"- {name}: {count}" for name, count in payload["color_counts"].items()
    )
    if not payload["color_counts"]:
        lines.append("- (none detected)")
    lines.extend(["", "## Problems", ""])
    lines.extend(f"- ERROR: {item}" for item in payload["errors"])
    lines.extend(f"- WARN: {item}" for item in payload["warnings"])
    if not payload["errors"] and not payload["warnings"]:
        lines.append("- none")
    return "\n".join(lines) + "\n"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", required=True, type=Path)
    parser.add_argument("--data-yaml", type=Path, default=None)
    parser.add_argument("--names", type=Path, default=None)
    parser.add_argument("--output", "--out", dest="output", type=Path, default=None)
    parser.add_argument("--format", choices=("json", "md", "both"), default="json")
    parser.add_argument("--compact", action="store_true")
    parser.add_argument(
        "--allow-missing-yaml",
        action="store_true",
        help="compatibility mode: load classes.txt/names.txt if no YOLO YAML exists",
    )
    parser.add_argument(
        "--discover-splits",
        action="store_true",
        help="audit discovered images/* splits instead of requiring train/val/test",
    )
    parser.add_argument(
        "--report-only",
        action="store_true",
        help="always exit 0 after writing the report",
    )
    parser.add_argument(
        "--imbalance-warning-ratio",
        type=float,
        default=10.0,
        help="emit a warning when max/min represented class counts exceed this ratio",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        report = audit_dataset(
            args.dataset,
            data_yaml=args.data_yaml,
            names_file=args.names,
            require_yaml=not args.allow_missing_yaml,
            required_splits=None if args.discover_splits else SPLITS,
            imbalance_warning_ratio=args.imbalance_warning_ratio,
        )
    except ValueError as exc:
        build_parser().error(str(exc))
    json_output = report_to_json(report, compact=args.compact) + "\n"
    md_output = report_to_markdown(report)
    if args.output is None:
        if args.format in ("json", "both"):
            print(json_output, end="")
        if args.format in ("md", "both"):
            print(md_output, end="")
    elif args.format == "both":
        args.output.with_suffix(".json").write_text(json_output, encoding="utf-8")
        args.output.with_suffix(".md").write_text(md_output, encoding="utf-8")
    else:
        output = json_output if args.format == "json" else md_output
        args.output.write_text(output, encoding="utf-8")
    return 0 if report.ok or args.report_only else 1


if __name__ == "__main__":
    raise SystemExit(main())
