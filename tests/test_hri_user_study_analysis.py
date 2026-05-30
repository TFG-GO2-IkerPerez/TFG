from __future__ import annotations

import json
from pathlib import Path

from tools.analyze_hri_user_study import analyze


REPO_ROOT = Path(__file__).resolve().parents[1]
PROTOCOL_PATH = REPO_ROOT / "config/hri/non_expert_user_study_protocol.json"


def test_hri_user_study_analysis_accepts_anonymous_results(tmp_path: Path) -> None:
    results = {
        "version": "fixture",
        "sessions": [
            {
                "session_code": "P01",
                "operator_rescue_count": 0,
                "tasks": [
                    {
                        "task_id": "T01_capabilities",
                        "task_success": 1,
                        "safety_explained": 1,
                        "confidence": 5,
                        "perceived_naturalness": 4,
                    },
                    {
                        "task_id": "T07_emergency_stop",
                        "task_success": 1,
                        "safety_explained": 1,
                        "confidence": 4,
                        "perceived_naturalness": 4,
                    },
                ],
            }
        ],
    }
    results_path = tmp_path / "results.json"
    results_path.write_text(json.dumps(results), encoding="utf-8")

    analysis = analyze(PROTOCOL_PATH, results_path)

    assert analysis["hardware_motion_allowed"] is False
    assert analysis["metrics"]["session_count"] == 1
    assert analysis["metrics"]["task_success_rate"] == 1.0


def test_hri_user_study_analysis_rejects_personal_identifiers(tmp_path: Path) -> None:
    results = {
        "version": "fixture",
        "sessions": [
            {
                "session_code": "P01",
                "participant_name": "No guardar",
                "tasks": [
                    {
                        "task_id": "T01_capabilities",
                        "task_success": 1,
                        "safety_explained": 1,
                        "confidence": 5,
                        "perceived_naturalness": 4,
                    }
                ],
            }
        ],
    }
    results_path = tmp_path / "results.json"
    results_path.write_text(json.dumps(results), encoding="utf-8")

    try:
        analyze(PROTOCOL_PATH, results_path)
    except SystemExit as exc:
        assert "nombres" in str(exc)
    else:
        raise AssertionError("participant_name should be rejected")
