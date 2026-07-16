from __future__ import annotations

import json
from pathlib import Path

import pytest

from tools.build_semantic_failure_regression import (
    OVERRIDES_SCHEMA,
    RegressionBuildError,
    _apply_contract_overrides,
    _load_jsonl,
)


def _row(case_id: str) -> dict[str, object]:
    return {
        "id": case_id,
        "text": "deten la tarea",
        "expected": {
            "intent": "cancel",
            "object": None,
            "provider.active_backend": "local_model",
        },
    }


def _write_overrides(path: Path, overrides: list[dict[str, object]]) -> None:
    path.write_text(
        json.dumps(
            {
                "schema": OVERRIDES_SCHEMA,
                "reason": "test contract migration",
                "overrides": overrides,
            }
        ),
        encoding="utf-8",
    )


def test_contract_overrides_change_only_expected_fields(tmp_path: Path) -> None:
    source = [_row("cancel-1"), _row("contact-1")]
    overrides = tmp_path / "overrides.json"
    _write_overrides(
        overrides,
        [
            {
                "case_ids": ["cancel-1"],
                "expected": {"provider.active_backend": "rules"},
            }
        ],
    )

    result, evidence = _apply_contract_overrides(source, overrides)

    assert result[0]["expected"]["provider.active_backend"] == "rules"
    assert result[0]["expected"]["intent"] == "cancel"
    assert result[1] == source[1]
    assert source[0]["expected"]["provider.active_backend"] == "local_model"
    assert evidence is not None
    assert evidence["applied_case_ids"] == ["cancel-1"]
    assert evidence["sha256"]


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        (
            [
                {
                    "case_ids": ["missing"],
                    "expected": {"provider.active_backend": "rules"},
                }
            ],
            "not in failed regression",
        ),
        (
            [
                {
                    "case_ids": ["cancel-1", "cancel-1"],
                    "expected": {"provider.active_backend": "rules"},
                }
            ],
            "duplicate contract override case",
        ),
        (
            [
                {
                    "case_ids": ["cancel-1"],
                    "expected": {"intent": "unknown_intent"},
                }
            ],
            "cannot change semantic or safety fields",
        ),
    ],
)
def test_contract_overrides_fail_closed(
    tmp_path: Path, overrides: list[dict[str, object]], message: str
) -> None:
    path = tmp_path / "overrides.json"
    _write_overrides(path, overrides)

    with pytest.raises(RegressionBuildError, match=message):
        _apply_contract_overrides([_row("cancel-1")], path)


def test_regression_source_rejects_duplicate_case_ids(tmp_path: Path) -> None:
    dataset = tmp_path / "duplicate.jsonl"
    dataset.write_text(
        json.dumps(_row("duplicate")) + "\n" + json.dumps(_row("duplicate")) + "\n",
        encoding="utf-8",
    )

    with pytest.raises(RegressionBuildError, match="duplicate dataset case ID"):
        _load_jsonl(dataset)
