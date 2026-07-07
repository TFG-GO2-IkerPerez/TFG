from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
CORPUS_PATH = REPO_ROOT / "config/hri/non_expert_utterance_corpus.json"
EVALUATOR_PATH = REPO_ROOT / "tools/evaluate_hri_utterances.py"


def test_non_expert_utterance_corpus_is_well_formed() -> None:
    corpus = json.loads(CORPUS_PATH.read_text(encoding="utf-8"))
    assert corpus["version"] == "2026.07.non-expert-utterance-corpus-v6"
    assert corpus["minimum_pass_rate"] == 1.0
    assert len(corpus["scenarios"]) >= 18
    categories = {scenario["category"] for scenario in corpus["scenarios"]}
    assert {
        "conversation",
        "object_safety",
        "vision_read_only",
        "navigation",
        "contingency",
        "emergency",
        "hardware_safe_lab",
    } <= categories
    for scenario in corpus["scenarios"]:
        assert scenario["id"]
        assert scenario["profile"] in {"SIMULATION", "HARDWARE_SAFE_LAB"}
        assert scenario["turns"]
        for turn in scenario["turns"]:
            assert turn["text"]
            assert turn["expect"]


def test_non_expert_utterance_corpus_passes_offline_router(tmp_path: Path) -> None:
    report_path = tmp_path / "hri_utterance_eval.json"
    env = dict(os.environ)
    result = subprocess.run(
        [
            sys.executable,
            str(EVALUATOR_PATH),
            "--output",
            str(report_path),
            "--min-pass-rate",
            "1.0",
        ],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["external_model"] == "disabled"
    assert report["router"] == "closed_graph_orchestrator"
    assert report["pass_rate"] == 1.0
    assert report["failed_scenarios"] == 0
    summary = report["expectation_summary"]
    assert summary["failed"] == 0
    assert summary["passed"] == summary["total"]
    semantic = summary["by_prefix"]["semantic_interpreter"]
    assert semantic["total"] >= 20
    assert semantic["passed"] == semantic["total"]
