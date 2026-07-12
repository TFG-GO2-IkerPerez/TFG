from __future__ import annotations

import json
from pathlib import Path

import pytest

from tools.retry_semantic_dev_evaluation import DevRetryError, prepare_retry


def _write(path: Path, value: dict[str, object] | str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(value, str):
        path.write_text(value, encoding="utf-8")
    else:
        path.write_text(json.dumps(value), encoding="utf-8")


def _campaign(tmp_path: Path, *, holdout: bool = False, transient: bool = True) -> Path:
    state = tmp_path / "var/semantic/campaigns/test-v8"
    _write(
        state / "campaign_manifest.json",
        {
            "schema": "tfg.semantic-training-campaign.v1",
            "status": "complete",
            "ok": True,
            "holdout_consumed": holdout,
            "runtime_activated": False,
            "matrix": {"selected_model": None},
        },
    )
    reason = (
        "local_model_request_failed:<urlopen error [Errno 111] Connection refused>"
        if transient
        else "local_candidate_rejected:invented_action"
    )
    failures = [
        {"provider": {"active_backend": "rules_fallback", "fallback": reason}}
        for _ in range(10)
    ]
    _write(
        state / "matrix-dev.json",
        {
            "schema": "tfg.semantic-model-matrix.v1",
            "split": "dev",
            "ok": False,
            "selected_model": None,
            "holdout_consumed": False,
            "models": [
                {
                    "report": {
                        "cases": 20,
                        "backend_counts": {"rules_fallback": 10},
                        "failures": failures,
                    }
                }
            ],
        },
    )
    _write(state / "matrix-dev.log", "failed attempt\n")
    _write(state / "release-controller.json", {"status": "blocked"})
    _write(state / "reports/model__dev.json", {"ok": False})
    return state


def test_retry_archives_transient_dev_evidence_without_consuming_holdout(
    tmp_path: Path,
) -> None:
    state = _campaign(tmp_path)

    result = prepare_retry(repo_root=tmp_path, campaign="test-v8")

    manifest = json.loads((state / "campaign_manifest.json").read_text())
    archive = Path(result["artifacts"][0]["archive"]).parent
    assert manifest["status"] == "retry_pending"
    assert manifest["ok"] is False
    assert manifest["holdout_consumed"] is False
    assert manifest["matrix"] is None
    assert manifest["dev_attempts"][0]["summary"]["transient_local_failures"] == 10
    assert (archive / "matrix-dev.json").is_file()
    assert (archive / "release-controller.json").is_file()
    assert not (state / "matrix-dev.json").exists()
    assert not (state / "release-controller.json").exists()


def test_retry_refuses_any_campaign_that_has_consumed_holdout(tmp_path: Path) -> None:
    _campaign(tmp_path, holdout=True)

    with pytest.raises(DevRetryError, match="holdout was consumed"):
        prepare_retry(repo_root=tmp_path, campaign="test-v8")


def test_retry_refuses_semantic_failures_without_backend_outage(tmp_path: Path) -> None:
    _campaign(tmp_path, transient=False)

    with pytest.raises(DevRetryError, match="backend availability"):
        prepare_retry(repo_root=tmp_path, campaign="test-v8")
