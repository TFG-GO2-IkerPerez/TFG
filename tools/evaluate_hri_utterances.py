#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from collections import Counter
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CORPUS = REPO_ROOT / "config" / "hri" / "non_expert_utterance_corpus.json"
PYTHON_PATHS = (
    REPO_ROOT / "ros2_ws/src/apps/voice_gateway",
    REPO_ROOT / "ros2_ws/src/core/intent_parser",
    REPO_ROOT / "ros2_ws/src/core/safety_supervisor",
    REPO_ROOT / "ros2_ws/src/core/task_manager",
    REPO_ROOT / "ros2_ws/src/bridges/perception_bridge",
    REPO_ROOT / "ros2_ws/src/mocks/mock_hw",
)

for path in reversed(PYTHON_PATHS):
    path_text = str(path)
    if path_text not in sys.path:
        sys.path.insert(0, path_text)
repo_text = str(REPO_ROOT)
if repo_text not in sys.path:
    sys.path.insert(0, repo_text)

from tools.asgi_sync_client import ASGISyncClient as TestClient  # noqa: E402
from voice_gateway.app import create_app  # noqa: E402
from voice_gateway.config import get_settings  # noqa: E402


def nested_value(payload: dict[str, Any], path: str) -> Any:
    current: Any = payload
    for part in path.split("."):
        if not isinstance(current, dict) or part not in current:
            return None
        current = current[part]
    return current


def build_client(profile: str, scratch: Path) -> TestClient:
    os.environ["TFG_TARGET_MODE"] = (
        "HARDWARE" if profile == "HARDWARE_SAFE_LAB" else "SIMULATION"
    )
    os.environ["TFG_GO2_REAL_MOTION_ENABLE"] = "0"
    settings = replace(
        get_settings(),
        transcriber_backend="mock",
        use_ros_orchestrator=False,
        command_log_path=scratch / "command_log.jsonl",
        activity_root=scratch / "activity",
        diagnostics_root=scratch / "diagnostics",
    )
    return TestClient(create_app(settings))


def evaluate(corpus_path: Path) -> dict[str, Any]:
    corpus = json.loads(corpus_path.read_text(encoding="utf-8"))
    failures: list[dict[str, Any]] = []
    category_totals: Counter[str] = Counter()
    category_passed: Counter[str] = Counter()
    prefix_totals: Counter[str] = Counter()
    prefix_passed: Counter[str] = Counter()
    turn_count = 0
    expectation_count = 0

    with tempfile.TemporaryDirectory(prefix="tfg-hri-utterance-eval-") as tmp:
        scratch_root = Path(tmp)
        for scenario in corpus["scenarios"]:
            scenario_id = str(scenario["id"])
            category = str(scenario["category"])
            profile = str(scenario["profile"])
            category_totals[category] += 1
            client = build_client(profile, scratch_root / scenario_id)
            scenario_failures: list[dict[str, Any]] = []
            for turn_index, turn in enumerate(scenario["turns"], start=1):
                turn_count += 1
                response = client.post(
                    "/api/dialogue-turn",
                    json={
                        "text": str(turn["text"]),
                        "session_id": f"eval-{scenario_id}",
                        "source": "non_expert_utterance_eval",
                    },
                )
                if response.status_code != 200:
                    scenario_failures.append(
                        {
                            "turn": turn_index,
                            "text": turn["text"],
                            "error": f"HTTP {response.status_code}",
                            "response": response.text,
                        }
                    )
                    continue
                payload = response.json()
                for path, expected in turn["expect"].items():
                    expectation_count += 1
                    prefix = str(path).split(".", 1)[0]
                    prefix_totals[prefix] += 1
                    actual = nested_value(payload, str(path))
                    if actual == expected:
                        prefix_passed[prefix] += 1
                    else:
                        scenario_failures.append(
                            {
                                "turn": turn_index,
                                "text": turn["text"],
                                "field": path,
                                "expected": expected,
                                "actual": actual,
                            }
                        )
            if scenario_failures:
                failures.append(
                    {
                        "scenario": scenario_id,
                        "category": category,
                        "profile": profile,
                        "failures": scenario_failures,
                    }
                )
            else:
                category_passed[category] += 1

    total = len(corpus["scenarios"])
    passed = total - len(failures)
    pass_rate = passed / total if total else 0.0
    return {
        "version": "2026.05.hri-utterance-eval-report-v1",
        "corpus_version": corpus["version"],
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "external_model": "disabled",
        "router": "closed_graph_orchestrator",
        "total_scenarios": total,
        "total_turns": turn_count,
        "passed_scenarios": passed,
        "failed_scenarios": len(failures),
        "pass_rate": pass_rate,
        "category_summary": {
            category: {
                "total": category_totals[category],
                "passed": category_passed[category],
            }
            for category in sorted(category_totals)
        },
        "expectation_summary": {
            "total": expectation_count,
            "passed": sum(prefix_passed.values()),
            "failed": expectation_count - sum(prefix_passed.values()),
            "by_prefix": {
                prefix: {
                    "total": prefix_totals[prefix],
                    "passed": prefix_passed[prefix],
                }
                for prefix in sorted(prefix_totals)
            },
        },
        "failures": failures,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Evaluate offline non-expert HRI utterances against the closed router."
    )
    parser.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("/tmp/tfg_hri_utterance_eval.json"),
    )
    parser.add_argument("--min-pass-rate", type=float, default=1.0)
    args = parser.parse_args()

    report = evaluate(args.corpus)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, indent=2, ensure_ascii=True) + "\n",
        encoding="utf-8",
    )
    print(
        "[INFO] HRI utterance evaluation: "
        f"{report['passed_scenarios']}/{report['total_scenarios']} scenarios, "
        f"{report['total_turns']} turns, pass_rate={report['pass_rate']:.3f}"
    )
    print(f"[INFO] Report: {args.output}")
    if report["pass_rate"] < args.min_pass_rate:
        print("[FAIL] Non-expert utterance acceptance threshold not met.")
        for failure in report["failures"]:
            print(f"[FAIL] {failure['scenario']}: {failure['failures']}")
        return 1
    print("[PASS] Non-expert utterance corpus accepted by the offline closed router.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
