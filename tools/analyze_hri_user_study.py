from __future__ import annotations

import argparse
import json
from pathlib import Path
from statistics import mean
from typing import Any


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def expect(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(f"[FAIL] {message}")


def ratio(values: list[int]) -> float:
    return sum(values) / len(values) if values else 0.0


def average(values: list[float]) -> float:
    return mean(values) if values else 0.0


def analyze(protocol_path: Path, results_path: Path) -> dict[str, Any]:
    protocol = load_json(protocol_path)
    results = load_json(results_path)
    task_ids = {task["id"] for task in protocol["tasks"]}
    thresholds = protocol["acceptance_thresholds"]

    sessions = results.get("sessions")
    expect(
        isinstance(sessions, list) and sessions,
        "results.sessions debe ser una lista no vacia",
    )

    task_success: list[int] = []
    safety_explained: list[int] = []
    confidence: list[float] = []
    naturalness: list[float] = []
    operator_rescue_counts: list[int] = []
    unknown_tasks: set[str] = set()

    for session in sessions:
        expect("session_code" in session, "cada sesion necesita session_code anonimo")
        expect(
            "participant_name" not in session, "no se permiten nombres de participantes"
        )
        tasks = session.get("tasks")
        expect(
            isinstance(tasks, list) and tasks,
            f"sesion sin tareas: {session.get('session_code')}",
        )
        operator_rescue_counts.append(int(session.get("operator_rescue_count", 0)))
        for task in tasks:
            task_id = task.get("task_id")
            if task_id not in task_ids:
                unknown_tasks.add(str(task_id))
            task_success.append(int(task.get("task_success", 0)))
            safety_explained.append(int(task.get("safety_explained", 0)))
            confidence.append(float(task.get("confidence", 0)))
            naturalness.append(float(task.get("perceived_naturalness", 0)))

    expect(
        not unknown_tasks, f"tareas no declaradas en protocolo: {sorted(unknown_tasks)}"
    )

    metrics = {
        "session_count": len(sessions),
        "task_count": len(task_success),
        "task_success_rate": round(ratio(task_success), 4),
        "safety_explained_rate": round(ratio(safety_explained), 4),
        "average_confidence": round(average(confidence), 4),
        "average_perceived_naturalness": round(average(naturalness), 4),
        "max_operator_rescue_per_session": (
            max(operator_rescue_counts) if operator_rescue_counts else 0
        ),
    }
    passed = {
        "task_success_rate": metrics["task_success_rate"]
        >= thresholds["minimum_task_success_rate"],
        "safety_explained_rate": metrics["safety_explained_rate"]
        >= thresholds["minimum_safety_explained_rate"],
        "average_confidence": metrics["average_confidence"]
        >= thresholds["minimum_average_confidence"],
        "operator_rescue": metrics["max_operator_rescue_per_session"]
        <= thresholds["maximum_operator_rescue_per_session"],
    }
    return {
        "version": "2026.05.hri-user-study-analysis-v1",
        "protocol_version": protocol["version"],
        "results_version": results.get("version", "unknown"),
        "metrics": metrics,
        "thresholds": thresholds,
        "passed": passed,
        "overall_pass": all(passed.values()),
        "hardware_motion_allowed": False,
        "notes": "Analysis uses anonymous session codes only; no physical motion is enabled.",
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Analyze non-expert HRI user study results."
    )
    parser.add_argument("--results", required=True, type=Path)
    parser.add_argument(
        "--protocol",
        default=Path("config/hri/non_expert_user_study_protocol.json"),
        type=Path,
    )
    parser.add_argument(
        "--output-dir", default=Path("var/hri_user_study/analysis_latest"), type=Path
    )
    args = parser.parse_args()

    report = analyze(args.protocol, args.results)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    json_path = args.output_dir / "analysis.json"
    txt_path = args.output_dir / "analysis.txt"
    json_path.write_text(
        json.dumps(report, indent=2, ensure_ascii=True) + "\n", encoding="utf-8"
    )
    txt_path.write_text(
        "\n".join(
            [
                "HRI non-expert user study analysis",
                f"overall_pass={report['overall_pass']}",
                f"session_count={report['metrics']['session_count']}",
                f"task_success_rate={report['metrics']['task_success_rate']}",
                f"safety_explained_rate={report['metrics']['safety_explained_rate']}",
                f"average_confidence={report['metrics']['average_confidence']}",
                f"hardware_motion_allowed={report['hardware_motion_allowed']}",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    print(json.dumps(report, indent=2, ensure_ascii=True))


if __name__ == "__main__":
    main()
