"""Legacy wrapper for the canonical YOLO26 dataset audit CLI.

Use ``tools/audit_yolo26_dataset.py`` for new automation. This module preserves
the older ``perception_dataset_audit`` imports and CLI shape used by existing
docs/tests, while delegating validation to the YOLO26 auditor.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from audit_yolo26_dataset import (
    AuditReport,
    audit_dataset as _audit_yolo26_dataset,
    report_to_json,
    report_to_markdown,
)

LABEL_PARSERS = {"yolo": "audit_yolo26_dataset"}


def audit_dataset(
    root: Path,
    *,
    names_file: Path | None = None,
    label_format: str = "yolo",
) -> AuditReport:
    if label_format != "yolo":
        report = AuditReport(dataset=str(root))
        report.errors.append(f"unsupported label format: {label_format}")
        return report
    return _audit_yolo26_dataset(
        root,
        names_file=names_file,
        require_yaml=False,
        required_splits=None,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--names", type=Path, default=None)
    parser.add_argument("--format", choices=("json", "md", "both"), default="both")
    parser.add_argument("--out", type=Path, default=None, help="output prefix")
    parser.add_argument(
        "--report-only",
        action="store_true",
        help="always exit 0 even when the report contains errors",
    )
    args = parser.parse_args(argv)

    report = audit_dataset(args.dataset, names_file=args.names)
    json_text = report_to_json(report)
    md_text = report_to_markdown(report)

    if args.format in ("json", "both"):
        if args.out:
            args.out.with_suffix(".json").write_text(json_text, encoding="utf-8")
        else:
            print(json_text)
    if args.format in ("md", "both"):
        if args.out:
            args.out.with_suffix(".md").write_text(md_text, encoding="utf-8")
        elif args.format == "md":
            print(md_text)

    return 0 if report.ok or args.report_only else 1


if __name__ == "__main__":
    raise SystemExit(main())
