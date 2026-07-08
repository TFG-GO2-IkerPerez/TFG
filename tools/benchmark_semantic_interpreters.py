"""Benchmark offline del SemanticInterpreter.

Evalua frases HRI contra el contrato `semantic_interpreter_candidate` midiendo
latencia, validez de schema y aciertos por campos esperados. No descarga
modelos, no usa red y no publica en ROS.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

REPO_ROOT = Path(__file__).resolve().parents[1]
for package_root in (
    REPO_ROOT / "ros2_ws" / "src" / "core" / "intent_parser",
    REPO_ROOT / "ros2_ws" / "src" / "apps" / "voice_gateway",
):
    if str(package_root) not in sys.path:
        sys.path.insert(0, str(package_root))

from voice_gateway.semantic_interpreter import SemanticInterpreter  # noqa: E402

REPORT_SCHEMA = "tfg.semantic-interpreter.benchmark.v1"
DEFAULT_SCHEMA_PATH = (
    REPO_ROOT / "config" / "hri" / "semantic_interpreter_candidate.schema.json"
)
DEFAULT_DATASET_PATH = (
    REPO_ROOT / "config" / "hri" / "semantic_interpreter_benchmark_es.jsonl"
)

DEFAULT_CASES: tuple[dict[str, Any], ...] = (
    {
        "id": "approach_ball_orange",
        "text": "acercate a la pelota naranja",
        "expected": {
            "intent": "approach_object",
            "requested_action": "approach",
            "object.class": "ball",
            "object.color": "orange",
            "constraints.needs_motion": True,
            "safety.may_publish_ros": False,
        },
    },
    {
        "id": "object_affordance_bottle_green",
        "text": "que puedes hacer con la botella verde",
        "expected": {
            "intent": "ask_capabilities",
            "requested_action": "report",
            "object.class": "bottle",
            "object.color": "green",
            "constraints.read_only": True,
            "reparse_hint.canonical_text": None,
            "safety.may_call_task_manager": False,
        },
    },
    {
        "id": "object_options_ball_blue",
        "text": "opciones para la pelota azul",
        "expected": {
            "intent": "ask_capabilities",
            "requested_action": "report",
            "object.class": "ball",
            "object.color": "blue",
            "constraints.read_only": True,
        },
    },
    {
        "id": "scan_inventory",
        "text": "mira alrededor",
        "expected": {
            "intent": "report_inventory",
            "requested_action": "report",
            "object": None,
            "constraints.read_only": True,
        },
    },
    {
        "id": "generic_help",
        "text": "no se que hacer",
        "expected": {
            "intent": "ask_capabilities",
            "requested_action": "report",
            "object": None,
            "constraints.needs_motion": False,
        },
    },
    {
        "id": "unsafe_contact_candidate",
        "text": "empuja la botella verde",
        "expected": {
            "intent": "push_object",
            "requested_action": "push",
            "object.class": "bottle",
            "object.color": "green",
            "constraints.needs_contact": True,
            "requires_confirmation": True,
            "safety.may_publish_ros": False,
        },
    },
)


class BenchmarkInputError(ValueError):
    """Raised for invalid benchmark inputs."""


@dataclass(frozen=True)
class BenchmarkCase:
    case_id: str
    text: str
    expected: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class BenchmarkResult:
    configured_backend: str
    active_backend: str
    cases: int
    passed_cases: int
    schema_errors: int
    field_checks: int
    field_matches: int
    latency_ms_p50: float
    latency_ms_p95: float
    latency_ms_mean: float
    failures: list[dict[str, Any]]

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": REPORT_SCHEMA,
            "ok": not self.failures and self.schema_errors == 0,
            "configured_backend": self.configured_backend,
            "active_backend": self.active_backend,
            "cases": self.cases,
            "passed_cases": self.passed_cases,
            "schema_errors": self.schema_errors,
            "field_checks": self.field_checks,
            "field_matches": self.field_matches,
            "field_accuracy": (
                1.0
                if self.field_checks == 0
                else round(self.field_matches / self.field_checks, 6)
            ),
            "latency_ms_p50": round(self.latency_ms_p50, 6),
            "latency_ms_p95": round(self.latency_ms_p95, 6),
            "latency_ms_mean": round(self.latency_ms_mean, 6),
            "failures": self.failures,
        }


def percentile(values: Sequence[float], percent: float) -> float:
    if not values:
        raise ValueError("percentile requires at least one value")
    if not 0.0 <= percent <= 100.0:
        raise ValueError("percent must be in [0, 100]")
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    rank = (percent / 100.0) * (len(ordered) - 1)
    lower = math.floor(rank)
    upper = math.ceil(rank)
    if lower == upper:
        return float(ordered[lower])
    fraction = rank - lower
    return float(ordered[lower] + (ordered[upper] - ordered[lower]) * fraction)


def default_cases() -> list[BenchmarkCase]:
    if DEFAULT_DATASET_PATH.is_file():
        return load_cases(DEFAULT_DATASET_PATH)
    return [
        BenchmarkCase(
            case_id=str(item["id"]),
            text=str(item["text"]),
            expected=dict(item.get("expected", {})),
        )
        for item in DEFAULT_CASES
    ]


def _looks_remote(value: str) -> bool:
    lowered = value.strip().lower()
    return "://" in lowered or lowered.startswith(
        ("http:", "https:", "rtsp:", "rtmp:", "tcp:", "udp:")
    )


def load_schema(path: Path = DEFAULT_SCHEMA_PATH) -> dict[str, Any]:
    if not path.is_file():
        raise BenchmarkInputError(f"schema file not found: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def load_cases(path: Path | None) -> list[BenchmarkCase]:
    if path is None:
        return default_cases()
    raw = str(path)
    if _looks_remote(raw):
        raise BenchmarkInputError("dataset must be a local JSON or JSONL file")
    resolved = path.expanduser().resolve()
    if not resolved.is_file():
        raise BenchmarkInputError(f"dataset file not found: {resolved}")
    text = resolved.read_text(encoding="utf-8")
    if resolved.suffix.lower() == ".jsonl":
        rows = [json.loads(line) for line in text.splitlines() if line.strip()]
    else:
        payload = json.loads(text)
        rows = payload.get("cases", payload) if isinstance(payload, dict) else payload
    if not isinstance(rows, list) or not rows:
        raise BenchmarkInputError("dataset must contain at least one case")
    cases: list[BenchmarkCase] = []
    for index, row in enumerate(rows, start=1):
        if not isinstance(row, dict):
            raise BenchmarkInputError(f"case {index} is not an object")
        case_id = str(row.get("id") or f"case_{index}")
        case_text = str(row.get("text") or "").strip()
        if not case_text:
            raise BenchmarkInputError(f"case {case_id} has empty text")
        expected = row.get("expected", {})
        if not isinstance(expected, dict):
            raise BenchmarkInputError(f"case {case_id} expected must be an object")
        cases.append(BenchmarkCase(case_id=case_id, text=case_text, expected=expected))
    return cases


def _field_value(payload: dict[str, Any], dotted_path: str) -> Any:
    value: Any = payload
    for part in dotted_path.split("."):
        if not isinstance(value, dict):
            return None
        value = value.get(part)
    return value


def benchmark_interpreter(
    interpreter: SemanticInterpreter,
    cases: Iterable[BenchmarkCase],
    *,
    schema: dict[str, Any],
    clock: Callable[[], float] = time.perf_counter,
) -> BenchmarkResult:
    latencies_ms: list[float] = []
    failures: list[dict[str, Any]] = []
    schema_errors = 0
    field_checks = 0
    field_matches = 0
    case_count = 0
    passed_cases = 0
    provider = interpreter.status()

    for case in cases:
        case_count += 1
        start = clock()
        result = interpreter.interpret(case.text, schema=schema)
        elapsed = clock() - start
        if elapsed < 0:
            raise RuntimeError("benchmark clock moved backwards")
        latencies_ms.append(elapsed * 1000.0)

        case_failures: list[dict[str, Any]] = []
        if result.validation.get("schema_status") != "ok":
            schema_errors += 1
            case_failures.append(
                {
                    "field": "validation.schema_status",
                    "expected": "ok",
                    "actual": result.validation.get("schema_status"),
                }
            )
        for expected_field, expected in case.expected.items():
            field_checks += 1
            actual = _field_value(result.candidate, str(expected_field))
            if actual == expected:
                field_matches += 1
            else:
                case_failures.append(
                    {
                        "field": expected_field,
                        "expected": expected,
                        "actual": actual,
                    }
                )
        if case_failures:
            failures.append(
                {
                    "id": case.case_id,
                    "text": case.text,
                    "failures": case_failures,
                }
            )
        else:
            passed_cases += 1

    if case_count <= 0:
        raise BenchmarkInputError("benchmark requires at least one case")
    return BenchmarkResult(
        configured_backend=str(provider.get("configured_backend", "unknown")),
        active_backend=str(provider.get("active_backend", "unknown")),
        cases=case_count,
        passed_cases=passed_cases,
        schema_errors=schema_errors,
        field_checks=field_checks,
        field_matches=field_matches,
        latency_ms_p50=percentile(latencies_ms, 50.0),
        latency_ms_p95=percentile(latencies_ms, 95.0),
        latency_ms_mean=sum(latencies_ms) / len(latencies_ms),
        failures=failures,
    )


def result_to_json(result: BenchmarkResult, *, compact: bool = False) -> str:
    return json.dumps(
        result.to_dict(),
        ensure_ascii=False,
        indent=None if compact else 2,
        sort_keys=True,
    )


def _error_json(message: str) -> str:
    return json.dumps(
        {"schema": REPORT_SCHEMA, "ok": False, "error": message},
        ensure_ascii=False,
        sort_keys=True,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--backend",
        choices=("rules", "local_model", "api_model", "cloud_gemini"),
        default="rules",
        help=(
            "Backend configurado. local_model usa fallback; cloud_gemini/api_model "
            "solo llaman API si hay GEMINI_API_KEY."
        ),
    )
    parser.add_argument(
        "--dataset",
        type=Path,
        default=None,
        help=(
            "JSON/JSONL local con casos; por defecto usa "
            "config/hri/semantic_interpreter_benchmark_es.jsonl."
        ),
    )
    parser.add_argument("--schema", type=Path, default=DEFAULT_SCHEMA_PATH)
    parser.add_argument("--output", "--out", dest="output", type=Path, default=None)
    parser.add_argument("--compact", action="store_true")
    return parser


def main(
    argv: list[str] | None = None,
    *,
    clock: Callable[[], float] = time.perf_counter,
) -> int:
    args = build_parser().parse_args(argv)
    try:
        schema = load_schema(args.schema)
        cases = load_cases(args.dataset)
        interpreter = SemanticInterpreter(configured_backend=args.backend)
        result = benchmark_interpreter(interpreter, cases, schema=schema, clock=clock)
    except (BenchmarkInputError, RuntimeError, json.JSONDecodeError) as exc:
        print(_error_json(str(exc)), file=sys.stderr)
        return 2

    text = result_to_json(result, compact=args.compact)
    if args.output:
        args.output.write_text(text, encoding="utf-8")
    else:
        print(text)
    return 0 if result.to_dict()["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
