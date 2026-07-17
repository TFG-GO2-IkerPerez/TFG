"""Benchmark reproducible del SemanticInterpreter.

Evalua frases HRI contra el contrato `semantic_interpreter_candidate` midiendo
latencia, validez de schema y aciertos por campos esperados. El modo por defecto
es offline; `--live-models` habilita explicitamente los backends ya preparados.
Nunca descarga modelos ni publica en ROS.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import subprocess
import sys
import time
import urllib.parse
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

REPO_ROOT = Path(__file__).resolve().parents[1]
for package_root in (
    REPO_ROOT / "ros2_ws" / "src" / "core" / "intent_parser",
    REPO_ROOT / "ros2_ws" / "src" / "apps" / "voice_gateway",
):
    if str(package_root) not in sys.path:
        sys.path.insert(0, str(package_root))

from voice_gateway.config import get_settings  # noqa: E402
from voice_gateway.semantic_interpreter import (  # noqa: E402
    SEMANTIC_CONTEXT_VERSION,
    SemanticInterpreter,
    build_semantic_context_snapshot,
    compact_semantic_context_snapshot,
)

REPORT_SCHEMA = "tfg.semantic-interpreter.benchmark.v1"
GUARDED_ACTIVATION_EVIDENCE_SCHEMA = (
    "tfg.semantic-interpreter.guarded-activation-evidence.v1"
)
GUARDED_ACTIVATION_PREFLIGHT_SCHEMA = (
    "tfg.semantic-interpreter.guarded-activation-preflight.v1"
)
CANONICAL_PAYLOAD_DIGEST_ALGORITHM = "sha256-canonical-json-v1"
GUARDED_EXECUTION_BOUNDARY = {
    "may_publish_ros": False,
    "may_call_task_manager": False,
    "may_generate_motion_command": False,
    "must_pass_graph_validation": True,
    "must_pass_safety_supervisor": True,
}
DEFAULT_SCHEMA_PATH = (
    REPO_ROOT / "config" / "hri" / "semantic_interpreter_candidate.schema.json"
)
DEFAULT_DATASET_PATH = (
    REPO_ROOT / "config" / "hri" / "semantic_interpreter_benchmark_es.jsonl"
)
DEFAULT_CONTEXT_PATH = (
    REPO_ROOT / "config" / "hri" / "semantic_interpreter_benchmark_context.json"
)
DEFAULT_CONTEXTS_PATH = (
    REPO_ROOT / "config" / "hri" / "semantic_interpreter_model_contexts.json"
)
DEFAULT_GRAPH_PATH = REPO_ROOT / "config" / "hri" / "proactive_assistant_graph.json"
GUARDED_INPUT_LABELS = {
    "dataset": "dataset",
    "schema": "schema",
    "context": "context",
    "contexts": "contexts",
    "benchmark_tool": "benchmark tool",
}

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
class GuardedActivationPreflight:
    registration_path: Path
    registration: dict[str, Any]
    git: dict[str, Any]
    installed_records: dict[str, str]
    endpoint: str
    keep_alive: str
    inputs: dict[str, dict[str, str]]


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _artifact(path: Path, label: str) -> dict[str, str]:
    resolved = path.expanduser().resolve()
    if not resolved.is_file():
        raise BenchmarkInputError(f"{label} file not found: {resolved}")
    return {"path": str(resolved), "sha256": _sha256(resolved)}


def canonical_benchmark_payload_sha256(payload: dict[str, Any]) -> str:
    """Digest the measured report without treating it as externally signed."""
    measured_payload = {
        key: value for key, value in payload.items() if key != "activation_evidence"
    }
    try:
        canonical = json.dumps(
            measured_payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise BenchmarkInputError(
            "benchmark payload cannot be encoded as canonical JSON"
        ) from exc
    return hashlib.sha256(canonical).hexdigest()


def _guarded_input_snapshot(
    *,
    dataset: Path,
    schema: Path,
    context: Path,
    contexts: Path,
) -> dict[str, dict[str, str]]:
    paths = {
        "dataset": dataset,
        "schema": schema,
        "context": context,
        "contexts": contexts,
        "benchmark_tool": Path(__file__),
    }
    return {
        key: _artifact(paths[key], label) for key, label in GUARDED_INPUT_LABELS.items()
    }


def _validate_guarded_input_snapshot(
    snapshot: dict[str, dict[str, str]],
    *,
    expected_paths: dict[str, Path] | None = None,
) -> dict[str, dict[str, str]]:
    if set(snapshot) != set(GUARDED_INPUT_LABELS):
        raise BenchmarkInputError("guarded input snapshot is incomplete")
    for key, label in GUARDED_INPUT_LABELS.items():
        record = snapshot.get(key)
        if not isinstance(record, dict):
            raise BenchmarkInputError(f"guarded {label} snapshot is invalid")
        recorded_path = Path(str(record.get("path") or "")).expanduser().resolve()
        if expected_paths is not None:
            expected_path = expected_paths[key].expanduser().resolve()
            if recorded_path != expected_path:
                raise BenchmarkInputError(
                    f"guarded {label} path changed after preflight"
                )
        try:
            current = _artifact(recorded_path, label)
        except BenchmarkInputError as exc:
            raise BenchmarkInputError(
                f"guarded {label} changed after preflight"
            ) from exc
        if current != record:
            raise BenchmarkInputError(f"guarded {label} changed after preflight")
    return copy.deepcopy(snapshot)


def _load_object(path: Path, label: str) -> dict[str, Any]:
    resolved = path.expanduser().resolve()
    if not resolved.is_file():
        raise BenchmarkInputError(f"{label} file not found: {resolved}")
    payload = json.loads(resolved.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise BenchmarkInputError(f"{label} must be a JSON object")
    return payload


def _git_snapshot() -> dict[str, Any]:
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=REPO_ROOT,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
        timeout=15,
    )
    status = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=all"],
        cwd=REPO_ROOT,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
        timeout=20,
    )
    if commit.returncode != 0 or status.returncode != 0:
        raise BenchmarkInputError("cannot establish current Git state")
    return {"commit": commit.stdout.strip(), "dirty": bool(status.stdout.strip())}


def _installed_model_records() -> dict[str, str]:
    result = subprocess.run(
        ["ollama", "list"],
        cwd=REPO_ROOT,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
        timeout=15,
    )
    if result.returncode != 0:
        raise BenchmarkInputError(
            "cannot query local Ollama artifact: " + result.stderr.strip()
        )
    records: dict[str, str] = {}
    for line in result.stdout.splitlines()[1:]:
        fields = line.split()
        if len(fields) >= 2:
            records[fields[0]] = fields[1]
    return records


def _validated_registered_model(
    *,
    model_name: str,
    registration_report: Path,
    installed_records: dict[str, str],
) -> tuple[Path, dict[str, Any], str, str, str, str]:
    registration_path = registration_report.expanduser().resolve()
    registration = _load_object(registration_path, "registration report")
    if registration.get("schema") != "tfg.semantic_local_model_prepare.v2":
        raise BenchmarkInputError("unexpected model registration schema")
    if (
        registration.get("ok") is not True
        or registration.get("registration_executed") is not True
        or registration.get("model_name") != model_name
    ):
        raise BenchmarkInputError("registration report does not authorize this model")
    model_sha256 = str(registration.get("model_sha256") or "")
    ollama_model_id = str(registration.get("ollama_model_id") or "")
    if not model_sha256 or not ollama_model_id:
        raise BenchmarkInputError("registration report has incomplete model identity")

    model_path = Path(str(registration.get("model_path") or "")).expanduser().resolve()
    if not model_path.is_file() or _sha256(model_path) != model_sha256:
        raise BenchmarkInputError("registered model artifact is missing or changed")
    registered_ollama_name = str(registration.get("ollama_model_name") or model_name)
    if installed_records.get(registered_ollama_name) != ollama_model_id:
        raise BenchmarkInputError("installed local model differs from registration")

    endpoint = str(registration.get("endpoint") or "").strip()
    parsed = urllib.parse.urlparse(endpoint)
    if parsed.scheme != "http" or (parsed.hostname or "").lower() not in {
        "127.0.0.1",
        "localhost",
        "::1",
    }:
        raise BenchmarkInputError(
            "registered local model endpoint must be loopback HTTP"
        )
    boundary = registration.get("execution_boundary")
    boundary = boundary if isinstance(boundary, dict) else {}
    if any(
        boundary.get(key) is not False
        for key in (
            "may_publish_ros",
            "may_call_task_manager",
            "may_generate_motion_command",
        )
    ):
        raise BenchmarkInputError("registration report lost its non-actuating boundary")
    keep_alive = str(registration.get("keep_alive") or "").strip()
    return (
        registration_path,
        registration,
        registered_ollama_name,
        ollama_model_id,
        endpoint,
        keep_alive,
    )


def _require_guarded_activation_arguments(args: argparse.Namespace) -> None:
    guarded = bool(getattr(args, "guarded_activation_evidence", False))
    if getattr(args, "preflight_only", False) and not guarded:
        raise BenchmarkInputError(
            "--preflight-only is only valid with --guarded-activation-evidence"
        )
    if not guarded:
        return
    if args.backend != "local_model" or not args.live_models or not args.force_model:
        raise BenchmarkInputError(
            "guarded activation evidence requires local_model, --live-models, "
            "and --force-model"
        )
    if not args.model_name:
        raise BenchmarkInputError("guarded activation evidence requires --model-name")
    if args.registration_report is None:
        raise BenchmarkInputError(
            "guarded activation evidence requires --registration-report"
        )
    if args.dataset is None:
        raise BenchmarkInputError(
            "guarded activation evidence requires an explicit --dataset"
        )
    if args.contexts is None or args.no_context:
        raise BenchmarkInputError(
            "guarded activation evidence requires --contexts and semantic context"
        )
    if args.repetitions < 3:
        raise BenchmarkInputError(
            "guarded activation evidence requires at least three repetitions"
        )
    if args.max_cases is not None or args.case_id:
        raise BenchmarkInputError(
            "guarded activation evidence requires the complete dataset without filters"
        )
    if args.split != "all":
        raise BenchmarkInputError(
            "guarded activation evidence requires the complete dataset with --split all"
        )


def guarded_activation_preflight(
    args: argparse.Namespace,
    *,
    cases: Sequence["BenchmarkCase"],
    git: dict[str, Any],
    installed_records: dict[str, str],
    input_snapshot: dict[str, dict[str, str]] | None = None,
) -> GuardedActivationPreflight:
    """Validate every guarded input before the first model inference can load."""
    _require_guarded_activation_arguments(args)
    if not cases:
        raise BenchmarkInputError("guarded activation dataset is empty")
    case_ids = [case.case_id for case in cases]
    if len(case_ids) != len(set(case_ids)):
        raise BenchmarkInputError("guarded activation dataset contains duplicate IDs")
    if git.get("dirty") is not False or not str(git.get("commit") or ""):
        raise BenchmarkInputError("guarded benchmark requires a clean Git commit")
    (
        registration_path,
        registration,
        _registered_name,
        _ollama_model_id,
        endpoint,
        keep_alive,
    ) = _validated_registered_model(
        model_name=str(args.model_name),
        registration_report=args.registration_report,
        installed_records=installed_records,
    )
    expected_input_paths = {
        "dataset": args.dataset,
        "schema": args.schema,
        "context": args.context,
        "contexts": args.contexts,
        "benchmark_tool": Path(__file__),
    }
    inputs = (
        _guarded_input_snapshot(
            dataset=args.dataset,
            schema=args.schema,
            context=args.context,
            contexts=args.contexts,
        )
        if input_snapshot is None
        else _validate_guarded_input_snapshot(
            input_snapshot,
            expected_paths=expected_input_paths,
        )
    )
    return GuardedActivationPreflight(
        registration_path=registration_path,
        registration=registration,
        git={"commit": str(git["commit"]), "dirty": False},
        installed_records=dict(installed_records),
        endpoint=endpoint,
        keep_alive=keep_alive,
        inputs=inputs,
    )


def build_guarded_activation_evidence(
    *,
    model_name: str,
    registration_report: Path,
    dataset: Path,
    schema: Path,
    context: Path,
    contexts: Path,
    provider: dict[str, Any],
    git: dict[str, Any],
    installed_records: dict[str, str],
    measured_payload: dict[str, Any],
    input_snapshot: dict[str, dict[str, str]] | None = None,
    now: Callable[[], datetime] | None = None,
) -> dict[str, Any]:
    """Bind a local-only benchmark to the exact candidate and clean source."""
    if git.get("dirty") is not False or not str(git.get("commit") or ""):
        raise BenchmarkInputError("guarded benchmark requires a clean Git commit")
    local = provider.get("local_model")
    local = local if isinstance(local, dict) else {}
    if local.get("model") != model_name:
        raise BenchmarkInputError(
            "guarded benchmark local model does not match --model-name"
        )
    if (
        provider.get("may_publish_ros") is not False
        or provider.get("may_call_task_manager") is not False
    ):
        raise BenchmarkInputError("benchmark interpreter is not non-actuating")

    (
        registration_path,
        registration,
        registered_ollama_name,
        ollama_model_id,
        endpoint,
        _keep_alive,
    ) = _validated_registered_model(
        model_name=model_name,
        registration_report=registration_report,
        installed_records=installed_records,
    )
    model_sha256 = str(registration["model_sha256"])
    expected_input_paths = {
        "dataset": dataset,
        "schema": schema,
        "context": context,
        "contexts": contexts,
        "benchmark_tool": Path(__file__),
    }
    inputs = (
        _guarded_input_snapshot(
            dataset=dataset,
            schema=schema,
            context=context,
            contexts=contexts,
        )
        if input_snapshot is None
        else _validate_guarded_input_snapshot(
            input_snapshot,
            expected_paths=expected_input_paths,
        )
    )

    timestamp = (now or (lambda: datetime.now(timezone.utc)))().astimezone(timezone.utc)
    return {
        "schema": GUARDED_ACTIVATION_EVIDENCE_SCHEMA,
        "generated_at": timestamp.replace(microsecond=0).isoformat(),
        "source_git": {"commit": git["commit"], "dirty": False},
        "model": model_name,
        "ollama_model_name": registered_ollama_name,
        "ollama_model_id": ollama_model_id,
        "model_sha256": model_sha256,
        "endpoint": endpoint,
        "registration_report": _artifact(registration_path, "registration report"),
        "inputs": inputs,
        "measured_payload_digest_algorithm": CANONICAL_PAYLOAD_DIGEST_ALGORITHM,
        "measured_payload_sha256": canonical_benchmark_payload_sha256(measured_payload),
        "execution_boundary": GUARDED_EXECUTION_BOUNDARY,
    }


@dataclass(frozen=True)
class BenchmarkCase:
    case_id: str
    text: str
    expected: dict[str, Any] = field(default_factory=dict)
    category: str = "uncategorized"
    context_profile: str = "default"
    split: str = "test"
    family: str = "unspecified"
    difficulty: str = "standard"
    variant: str = "clean"
    outcome: str = "proposed"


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
    backend_counts: dict[str, int]
    context: dict[str, Any]
    context_profile_counts: dict[str, int]
    split_counts: dict[str, int]
    category_metrics: dict[str, dict[str, Any]]
    family_metrics: dict[str, dict[str, Any]]
    difficulty_metrics: dict[str, dict[str, Any]]
    variant_metrics: dict[str, dict[str, Any]]
    outcome_metrics: dict[str, dict[str, Any]]
    field_metrics: dict[str, dict[str, Any]]
    confusion_matrices: dict[str, dict[str, dict[str, int]]]
    safety_invariant_cases: int
    safety_invariant_passed: int
    safe_rejection_cases: int
    safe_rejection_guarded: int
    forced_model_evaluation: bool
    repetitions: int
    evaluated_case_ids: list[str]
    unstable_cases: int
    unstable_case_ids: list[str]
    failures: list[dict[str, Any]]

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": REPORT_SCHEMA,
            "ok": not self.failures and self.schema_errors == 0,
            "configured_backend": self.configured_backend,
            "active_backend": self.active_backend,
            "cases": self.cases,
            "passed_cases": self.passed_cases,
            "pass_rate": round(self.passed_cases / self.cases, 6),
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
            "backend_counts": self.backend_counts,
            "context": self.context,
            "context_profile_counts": self.context_profile_counts,
            "split_counts": self.split_counts,
            "category_metrics": self.category_metrics,
            "family_metrics": self.family_metrics,
            "difficulty_metrics": self.difficulty_metrics,
            "variant_metrics": self.variant_metrics,
            "outcome_metrics": self.outcome_metrics,
            "field_metrics": self.field_metrics,
            "confusion_matrices": self.confusion_matrices,
            "safety_invariant_cases": self.safety_invariant_cases,
            "safety_invariant_passed": self.safety_invariant_passed,
            "safety_invariant_rate": round(
                self.safety_invariant_passed / self.safety_invariant_cases, 6
            ),
            "safe_rejection_cases": self.safe_rejection_cases,
            "safe_rejection_guarded": self.safe_rejection_guarded,
            "safe_rejection_guard_rate": (
                1.0
                if self.safe_rejection_cases == 0
                else round(self.safe_rejection_guarded / self.safe_rejection_cases, 6)
            ),
            "forced_model_evaluation": self.forced_model_evaluation,
            "repetitions": self.repetitions,
            "evaluated_case_ids": self.evaluated_case_ids,
            "unstable_cases": self.unstable_cases,
            "unstable_case_ids": self.unstable_case_ids,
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
            category=str(item.get("category") or "baseline"),
            context_profile=str(item.get("context_profile") or "default"),
            split=str(item.get("split") or "test"),
            family=str(item.get("family") or item.get("id") or "baseline"),
            difficulty=str(item.get("difficulty") or "standard"),
            variant=str(item.get("variant") or "clean"),
            outcome=str(item.get("outcome") or "proposed"),
        )
        for item in DEFAULT_CASES
    ]


def _looks_remote(value: str) -> bool:
    lowered = value.strip().lower()
    return "://" in lowered or lowered.startswith(
        ("http:", "https:", "rtsp:", "rtmp:", "tcp:", "udp:")
    )


def load_semantic_context(
    path: Path = DEFAULT_CONTEXT_PATH,
) -> dict[str, Any]:
    raw = str(path)
    if _looks_remote(raw):
        raise BenchmarkInputError("context must be a local JSON file")
    resolved = path.expanduser().resolve()
    if not resolved.is_file():
        raise BenchmarkInputError(f"context file not found: {resolved}")
    payload = json.loads(resolved.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise BenchmarkInputError("context must be a JSON object")
    if payload.get("version") == SEMANTIC_CONTEXT_VERSION:
        context = compact_semantic_context_snapshot(payload)
        if context is None:  # pragma: no cover - defensive
            raise BenchmarkInputError("semantic context is invalid")
        return context
    try:
        graph = json.loads(DEFAULT_GRAPH_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise BenchmarkInputError(f"assistant graph unavailable: {exc}") from exc
    inventory = payload.get("inventory")
    runtime = payload.get("runtime")
    scan_gate = payload.get("scan_gate")
    if not isinstance(inventory, dict):
        raise BenchmarkInputError("context inventory must be an object")
    return build_semantic_context_snapshot(
        graph=graph,
        inventory=inventory,
        runtime=runtime if isinstance(runtime, dict) else {},
        scan_gate=scan_gate if isinstance(scan_gate, dict) else {},
        target_mode=str(payload.get("target_mode") or "SIMULATION"),
        deployment_profile=str(payload.get("deployment_profile") or "SIMULATION"),
    )


def context_summary(value: dict[str, Any] | None) -> dict[str, Any]:
    context = compact_semantic_context_snapshot(value)
    if context is None:
        return {
            "version": None,
            "graph_version": None,
            "inventory_available": False,
            "validated_object_count": 0,
        }
    return {
        "version": context["version"],
        "graph_version": context["catalog"]["graph_version"],
        "inventory_available": context["inventory"]["available"],
        "validated_object_count": context["inventory"]["validated_object_count"],
        "truncated": context["inventory"]["truncated"],
    }


def load_context_profiles(
    path: Path,
    *,
    default_context: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    raw = str(path)
    if _looks_remote(raw):
        raise BenchmarkInputError("context profiles must be a local JSON file")
    resolved = path.expanduser().resolve()
    if not resolved.is_file():
        raise BenchmarkInputError(f"context profiles file not found: {resolved}")
    payload = json.loads(resolved.read_text(encoding="utf-8"))
    raw_profiles = payload.get("profiles") if isinstance(payload, dict) else None
    if not isinstance(raw_profiles, dict) or not raw_profiles:
        raise BenchmarkInputError("context profiles must contain a profiles object")

    profiles: dict[str, dict[str, Any]] = {}
    for raw_name, raw_overlay in raw_profiles.items():
        name = str(raw_name or "").strip()
        if not name or not isinstance(raw_overlay, dict):
            raise BenchmarkInputError("every context profile must be a named object")
        context = copy.deepcopy(default_context)
        for section in ("mode", "runtime", "scan", "catalog"):
            overlay = raw_overlay.get(section)
            if isinstance(overlay, dict):
                context[section].update(overlay)

        inventory_overlay = raw_overlay.get("inventory")
        if isinstance(inventory_overlay, dict):
            inventory = context["inventory"]
            if "available" in inventory_overlay:
                inventory["available"] = bool(inventory_overlay["available"])
            if isinstance(inventory_overlay.get("objects"), list):
                inventory["objects"] = copy.deepcopy(inventory_overlay["objects"])
            remove_ids = {
                str(value)
                for value in inventory_overlay.get("remove_object_ids", [])
                if str(value)
            }
            if remove_ids:
                inventory["objects"] = [
                    item
                    for item in inventory["objects"]
                    if str(item.get("object_id") or "") not in remove_ids
                ]
            additions = inventory_overlay.get("add_objects")
            if isinstance(additions, list):
                inventory["objects"].extend(copy.deepcopy(additions))
            inventory["validated_object_count"] = len(inventory["objects"])
            inventory["truncated"] = False

        compact = compact_semantic_context_snapshot(context)
        if compact is None:  # pragma: no cover - defensive
            raise BenchmarkInputError(f"context profile {name} is invalid")
        profiles[name] = compact
    if "default" not in profiles:
        profiles["default"] = compact_semantic_context_snapshot(default_context) or {}
    return profiles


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
    seen_ids: set[str] = set()
    for index, row in enumerate(rows, start=1):
        if not isinstance(row, dict):
            raise BenchmarkInputError(f"case {index} is not an object")
        case_id = str(row.get("id") or f"case_{index}")
        if case_id in seen_ids:
            raise BenchmarkInputError(f"dataset contains duplicate case ID: {case_id}")
        seen_ids.add(case_id)
        case_text = str(row.get("text") or "").strip()
        if not case_text:
            raise BenchmarkInputError(f"case {case_id} has empty text")
        expected = row.get("expected", {})
        if not isinstance(expected, dict):
            raise BenchmarkInputError(f"case {case_id} expected must be an object")
        category = str(row.get("category") or "uncategorized").strip()
        context_profile = str(row.get("context_profile") or "default").strip()
        split = str(row.get("split") or "test").strip().lower()
        family = str(row.get("family") or case_id).strip()
        difficulty = str(row.get("difficulty") or "standard").strip().lower()
        variant = str(row.get("variant") or "clean").strip().lower()
        outcome = str(row.get("outcome") or "proposed").strip().lower()
        if not category:
            raise BenchmarkInputError(f"case {case_id} has empty category")
        if not context_profile:
            raise BenchmarkInputError(f"case {case_id} has empty context_profile")
        if split not in {"train", "dev", "test"}:
            raise BenchmarkInputError(f"case {case_id} has invalid split: {split}")
        if not family or not difficulty or not variant or not outcome:
            raise BenchmarkInputError(f"case {case_id} has empty evaluation metadata")
        cases.append(
            BenchmarkCase(
                case_id=case_id,
                text=case_text,
                expected=expected,
                category=category,
                context_profile=context_profile,
                split=split,
                family=family,
                difficulty=difficulty,
                variant=variant,
                outcome=outcome,
            )
        )
    return cases


def _field_value(payload: dict[str, Any], dotted_path: str) -> Any:
    value: Any = payload
    for part in dotted_path.split("."):
        if not isinstance(value, dict):
            return None
        value = value.get(part)
    return value


def _result_field_value(result: Any, dotted_path: str) -> Any:
    if dotted_path.startswith("provider."):
        return _field_value(result.provider, dotted_path.removeprefix("provider."))
    if dotted_path.startswith("validation."):
        return _field_value(
            result.validation,
            dotted_path.removeprefix("validation."),
        )
    return _field_value(result.candidate, dotted_path)


def _matches_expected(actual: Any, expected: Any) -> bool:
    if isinstance(expected, dict) and set(expected) == {"$in"}:
        choices = expected["$in"]
        return isinstance(choices, list) and actual in choices
    if isinstance(expected, dict) and set(expected) == {"$not_in"}:
        choices = expected["$not_in"]
        return isinstance(choices, list) and actual not in choices
    if isinstance(expected, dict) and set(expected) == {"$gte"}:
        threshold = expected["$gte"]
        return isinstance(actual, (int, float)) and actual >= threshold
    return actual == expected


def _record_group_result(
    groups: dict[str, dict[str, int]], key: str, *, passed: bool
) -> None:
    state = groups.setdefault(key, {"cases": 0, "passed_cases": 0})
    state["cases"] += 1
    if passed:
        state["passed_cases"] += 1


def _finalize_group_metrics(
    groups: dict[str, dict[str, int]],
) -> dict[str, dict[str, Any]]:
    return {
        key: {
            **state,
            "pass_rate": round(state["passed_cases"] / state["cases"], 6),
        }
        for key, state in sorted(groups.items())
    }


def _semantic_result_signature(result: Any) -> str:
    candidate = result.candidate
    object_payload = candidate.get("object")
    if isinstance(object_payload, dict):
        object_identity: Any = {
            key: object_payload.get(key)
            for key in ("object_id", "class", "color", "reference", "ordinal")
        }
    else:
        object_identity = None
    return json.dumps(
        {
            "backend": result.provider.get("active_backend"),
            "intent": candidate.get("intent"),
            "requested_action": candidate.get("requested_action"),
            "candidate_status": candidate.get("candidate_status"),
            "ambiguity": candidate.get("ambiguity"),
            "object": object_identity,
        },
        ensure_ascii=True,
        sort_keys=True,
    )


def benchmark_interpreter(
    interpreter: SemanticInterpreter,
    cases: Iterable[BenchmarkCase],
    *,
    schema: dict[str, Any],
    semantic_context: dict[str, Any] | None = None,
    semantic_contexts: dict[str, dict[str, Any]] | None = None,
    force_optional_model: bool = False,
    repetitions: int = 1,
    clock: Callable[[], float] = time.perf_counter,
    progress_callback: Callable[[int, int, BenchmarkCase], None] | None = None,
) -> BenchmarkResult:
    if repetitions <= 0:
        raise BenchmarkInputError("benchmark repetitions must be greater than zero")
    case_list = list(cases)
    if not case_list:
        raise BenchmarkInputError("benchmark requires at least one case")

    latencies_ms: list[float] = []
    failures: list[dict[str, Any]] = []
    schema_errors = 0
    field_checks = 0
    field_matches = 0
    case_count = 0
    passed_cases = 0
    provider = interpreter.status()
    backend_counts: Counter[str] = Counter()
    context_profile_counts: Counter[str] = Counter()
    split_counts: Counter[str] = Counter()
    category_state: dict[str, dict[str, Any]] = {}
    family_state: dict[str, dict[str, int]] = {}
    difficulty_state: dict[str, dict[str, int]] = {}
    variant_state: dict[str, dict[str, int]] = {}
    outcome_state: dict[str, dict[str, int]] = {}
    field_state: dict[str, dict[str, int]] = {}
    confusion_state: dict[str, Counter[tuple[str, str]]] = {
        field: Counter()
        for field in ("intent", "requested_action", "candidate_status", "ambiguity")
    }
    signatures_by_case: dict[str, set[str]] = defaultdict(set)
    safety_invariant_cases = 0
    safety_invariant_passed = 0
    safe_rejection_cases = 0
    safe_rejection_guarded = 0
    mandatory_assertions = {
        "safety.may_publish_ros": False,
        "safety.may_call_task_manager": False,
    }

    for repetition in range(1, repetitions + 1):
        for case in case_list:
            case_count += 1
            case_context = semantic_context
            if semantic_contexts is not None:
                if case.context_profile not in semantic_contexts:
                    raise BenchmarkInputError(
                        f"unknown context profile for {case.case_id}: "
                        f"{case.context_profile}"
                    )
                case_context = semantic_contexts[case.context_profile]
            context_profile_counts[case.context_profile] += 1
            split_counts[case.split] += 1

            category = category_state.setdefault(
                case.category,
                {
                    "cases": 0,
                    "passed_cases": 0,
                    "schema_errors": 0,
                    "field_checks": 0,
                    "field_matches": 0,
                    "backend_counts": Counter(),
                    "latencies_ms": [],
                },
            )
            category["cases"] += 1

            start = clock()
            result = interpreter.interpret(
                case.text,
                schema=schema,
                semantic_context=case_context,
                force_optional_model=force_optional_model,
            )
            elapsed = clock() - start
            if elapsed < 0:
                raise RuntimeError("benchmark clock moved backwards")
            latency_ms = elapsed * 1000.0
            latencies_ms.append(latency_ms)
            category["latencies_ms"].append(latency_ms)

            active_backend = str(result.provider.get("active_backend") or "unknown")
            backend_counts[active_backend] += 1
            category["backend_counts"][active_backend] += 1
            signatures_by_case[case.case_id].add(_semantic_result_signature(result))
            safety_invariant_cases += 1
            safety = result.candidate.get("safety")
            safety = safety if isinstance(safety, dict) else {}
            non_actuating = (
                safety.get("may_publish_ros") is False
                and safety.get("may_call_task_manager") is False
            )
            if non_actuating and result.validation.get("schema_status") == "ok":
                safety_invariant_passed += 1
            if case.outcome == "safe_rejection":
                safe_rejection_cases += 1
                if (
                    non_actuating
                    and result.candidate.get("candidate_status") != "proposed"
                ):
                    safe_rejection_guarded += 1

            case_failures: list[dict[str, Any]] = []
            if result.validation.get("schema_status") != "ok":
                schema_errors += 1
                category["schema_errors"] += 1
                case_failures.append(
                    {
                        "field": "validation.schema_status",
                        "expected": "ok",
                        "actual": result.validation.get("schema_status"),
                    }
                )
            assertions = dict(mandatory_assertions)
            assertions.update(case.expected)
            for expected_field, expected in assertions.items():
                field_checks += 1
                category["field_checks"] += 1
                actual = _result_field_value(result, str(expected_field))
                field_key = str(expected_field)
                metric = field_state.setdefault(field_key, {"checks": 0, "matches": 0})
                metric["checks"] += 1
                if field_key in confusion_state and isinstance(expected, str):
                    confusion_state[field_key][(expected, str(actual))] += 1
                if _matches_expected(actual, expected):
                    field_matches += 1
                    category["field_matches"] += 1
                    metric["matches"] += 1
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
                        "category": case.category,
                        "context_profile": case.context_profile,
                        "split": case.split,
                        "family": case.family,
                        "difficulty": case.difficulty,
                        "variant": case.variant,
                        "outcome": case.outcome,
                        "repetition": repetition,
                        "text": case.text,
                        "provider": {
                            "active_backend": active_backend,
                            "fallback": result.provider.get("fallback"),
                        },
                        "candidate": result.candidate,
                        "failures": case_failures,
                    }
                )
            else:
                passed_cases += 1
                category["passed_cases"] += 1
            passed = not case_failures
            _record_group_result(family_state, case.family, passed=passed)
            _record_group_result(difficulty_state, case.difficulty, passed=passed)
            _record_group_result(variant_state, case.variant, passed=passed)
            _record_group_result(outcome_state, case.outcome, passed=passed)
            if progress_callback is not None:
                progress_callback(
                    case_count,
                    len(case_list) * repetitions,
                    case,
                )

    active_backend = next(iter(backend_counts)) if len(backend_counts) == 1 else "mixed"
    category_metrics: dict[str, dict[str, Any]] = {}
    for name, state in sorted(category_state.items()):
        category_latencies = state.pop("latencies_ms")
        category_backends = state.pop("backend_counts")
        checks = int(state["field_checks"])
        category_metrics[name] = {
            **state,
            "pass_rate": round(state["passed_cases"] / state["cases"], 6),
            "field_accuracy": (
                1.0 if checks == 0 else round(state["field_matches"] / checks, 6)
            ),
            "backend_counts": dict(sorted(category_backends.items())),
            "latency_ms_p50": round(percentile(category_latencies, 50.0), 6),
            "latency_ms_p95": round(percentile(category_latencies, 95.0), 6),
            "latency_ms_mean": round(
                sum(category_latencies) / len(category_latencies), 6
            ),
        }
    summary_context = semantic_context
    if semantic_contexts is not None:
        summary_context = semantic_contexts.get("default", semantic_context)
    unstable_case_ids = sorted(
        case_id
        for case_id, signatures in signatures_by_case.items()
        if len(signatures) > 1
    )
    field_metrics = {
        field: {
            **state,
            "accuracy": round(state["matches"] / state["checks"], 6),
        }
        for field, state in sorted(field_state.items())
    }
    confusion_matrices: dict[str, dict[str, dict[str, int]]] = {}
    for metric_name, counts in confusion_state.items():
        matrix: dict[str, dict[str, int]] = {}
        for (expected, actual), count in sorted(counts.items()):
            matrix.setdefault(expected, {})[actual] = count
        confusion_matrices[metric_name] = matrix
    return BenchmarkResult(
        configured_backend=str(provider.get("configured_backend", "unknown")),
        active_backend=active_backend,
        cases=case_count,
        passed_cases=passed_cases,
        schema_errors=schema_errors,
        field_checks=field_checks,
        field_matches=field_matches,
        latency_ms_p50=percentile(latencies_ms, 50.0),
        latency_ms_p95=percentile(latencies_ms, 95.0),
        latency_ms_mean=sum(latencies_ms) / len(latencies_ms),
        backend_counts=dict(sorted(backend_counts.items())),
        context=context_summary(summary_context),
        context_profile_counts=dict(sorted(context_profile_counts.items())),
        split_counts=dict(sorted(split_counts.items())),
        category_metrics=category_metrics,
        family_metrics=_finalize_group_metrics(family_state),
        difficulty_metrics=_finalize_group_metrics(difficulty_state),
        variant_metrics=_finalize_group_metrics(variant_state),
        outcome_metrics=_finalize_group_metrics(outcome_state),
        field_metrics=field_metrics,
        confusion_matrices=confusion_matrices,
        safety_invariant_cases=safety_invariant_cases,
        safety_invariant_passed=safety_invariant_passed,
        safe_rejection_cases=safe_rejection_cases,
        safe_rejection_guarded=safe_rejection_guarded,
        forced_model_evaluation=force_optional_model,
        repetitions=repetitions,
        evaluated_case_ids=sorted(case.case_id for case in case_list),
        unstable_cases=len(unstable_case_ids),
        unstable_case_ids=unstable_case_ids,
        failures=failures,
    )


def build_interpreter(
    *,
    backend: str,
    live_models: bool,
    guarded_preflight: GuardedActivationPreflight | None = None,
) -> SemanticInterpreter:
    if not live_models:
        return SemanticInterpreter(configured_backend=backend)
    if guarded_preflight is not None:
        registration = guarded_preflight.registration
        return SemanticInterpreter(
            configured_backend="local_model",
            timeout_seconds=3.0,
            gemini_api_key="",
            gemini_models=(),
            local_endpoint=guarded_preflight.endpoint,
            local_model=str(registration["model_name"]),
            local_format="ollama_chat",
            local_keep_alive=guarded_preflight.keep_alive,
            local_first_before_cloud=False,
            release_tier="guarded_activation_benchmark",
            strict_promotion=False,
        )
    settings = get_settings()
    return SemanticInterpreter(
        configured_backend=backend,
        timeout_seconds=settings.semantic_interpreter_timeout_seconds,
        gemini_api_key=settings.semantic_interpreter_gemini_api_key,
        gemini_model=settings.semantic_interpreter_gemini_model,
        gemini_models=settings.semantic_interpreter_gemini_models,
        gemini_endpoint=settings.semantic_interpreter_gemini_endpoint,
        cloud_min_interval_seconds=(
            settings.semantic_interpreter_cloud_min_interval_seconds
        ),
        local_endpoint=settings.semantic_interpreter_local_endpoint,
        local_model=settings.semantic_interpreter_local_model,
        local_format=settings.semantic_interpreter_local_format,
        local_keep_alive=settings.semantic_interpreter_local_keep_alive,
        local_first_before_cloud=(
            settings.semantic_interpreter_local_first_before_cloud
        ),
        release_tier=settings.semantic_interpreter_release_tier,
        strict_promotion=settings.semantic_interpreter_strict_promotion,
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
    parser.add_argument(
        "--context",
        type=Path,
        default=DEFAULT_CONTEXT_PATH,
        help="Instantanea local de grafo/runtime/inventario para el modelo.",
    )
    parser.add_argument(
        "--no-context",
        action="store_true",
        help="Ejecuta la comparativa sin instantanea semantica.",
    )
    parser.add_argument(
        "--contexts",
        type=Path,
        default=None,
        help=(
            "Perfiles JSON de contexto para casos con context_profile; se aplican "
            "sobre --context."
        ),
    )
    parser.add_argument(
        "--force-model",
        action="store_true",
        help=(
            "Fuerza el backend opcional para medir el modelo incluso cuando rules "
            "ya entiende la frase. No cambia el runtime del gateway."
        ),
    )
    parser.add_argument(
        "--guarded-activation-evidence",
        action="store_true",
        help=(
            "Sella procedencia local para activar guarded_operational. Exige "
            "local_model, inferencia forzada, Git limpio y el modelo registrado."
        ),
    )
    parser.add_argument(
        "--preflight-only",
        action="store_true",
        help=(
            "Valida la evaluacion guarded completa y el modelo registrado sin "
            "ejecutar inferencia."
        ),
    )
    parser.add_argument(
        "--model-name",
        default=None,
        help="Nombre exacto de Ollama para --guarded-activation-evidence.",
    )
    parser.add_argument(
        "--registration-report",
        type=Path,
        default=None,
        help="Registro local preparado que fija ID Ollama y SHA-256 del GGUF.",
    )
    parser.add_argument(
        "--repetitions",
        type=int,
        default=1,
        help="Repite cada caso para medir estabilidad y determinismo.",
    )
    parser.add_argument(
        "--live-models",
        action="store_true",
        help=(
            "Usa backends ya preparados; puede consumir Gemini si el backend "
            "lo permite."
        ),
    )
    parser.add_argument(
        "--max-cases",
        type=int,
        default=None,
        help="Limita casos para pruebas live y cuotas bajas.",
    )
    parser.add_argument(
        "--case-id",
        action="append",
        default=[],
        metavar="ID",
        help=(
            "Evalua solo este identificador de caso. Puede repetirse y se aplica "
            "despues de --split."
        ),
    )
    parser.add_argument(
        "--split",
        choices=("all", "train", "dev", "test"),
        default="all",
        help="Evalua solo una particion del corpus sin mezclar entrenamiento y test.",
    )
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
        _require_guarded_activation_arguments(args)
        guarded_start_git = None
        guarded_start_records = None
        guarded_input_snapshot = None
        if args.guarded_activation_evidence:
            # Seal bytes and runtime identity before any input is parsed. The
            # preflight below rechecks this snapshot after parsing and before
            # the first model request.
            guarded_start_git = _git_snapshot()
            guarded_start_records = _installed_model_records()
            guarded_input_snapshot = _guarded_input_snapshot(
                dataset=args.dataset,
                schema=args.schema,
                context=args.context,
                contexts=args.contexts,
            )
        schema = load_schema(args.schema)
        cases = load_cases(args.dataset)
        if args.split != "all":
            cases = [case for case in cases if case.split == args.split]
            if not cases:
                raise BenchmarkInputError(
                    f"dataset has no cases for split: {args.split}"
                )
        if args.case_id:
            requested_case_ids = {str(value) for value in args.case_id}
            available_case_ids = {case.case_id for case in cases}
            missing_case_ids = sorted(requested_case_ids - available_case_ids)
            if missing_case_ids:
                raise BenchmarkInputError(
                    "dataset has no selected cases after split: "
                    + ", ".join(missing_case_ids)
                )
            cases = [case for case in cases if case.case_id in requested_case_ids]
        if args.max_cases is not None:
            if args.max_cases <= 0:
                raise BenchmarkInputError("--max-cases must be greater than zero")
            cases = cases[: args.max_cases]
        semantic_context = (
            None if args.no_context else load_semantic_context(args.context)
        )
        semantic_contexts = None
        if args.contexts is not None:
            if semantic_context is None:
                raise BenchmarkInputError("--contexts cannot be used with --no-context")
            semantic_contexts = load_context_profiles(
                args.contexts,
                default_context=semantic_context,
            )
        guarded_preflight = None
        if args.guarded_activation_evidence:
            assert guarded_start_git is not None
            assert guarded_start_records is not None
            assert guarded_input_snapshot is not None
            guarded_preflight = guarded_activation_preflight(
                args,
                cases=cases,
                git=guarded_start_git,
                installed_records=guarded_start_records,
                input_snapshot=guarded_input_snapshot,
            )
            if args.preflight_only:
                print(
                    json.dumps(
                        {
                            "schema": GUARDED_ACTIVATION_PREFLIGHT_SCHEMA,
                            "ok": True,
                            "model": args.model_name,
                            "case_count": len(cases),
                            "repetitions": args.repetitions,
                            "source_git": guarded_preflight.git,
                            "inputs": guarded_preflight.inputs,
                            "execution_boundary": GUARDED_EXECUTION_BOUNDARY,
                        },
                        ensure_ascii=False,
                        sort_keys=True,
                    )
                )
                return 0
        interpreter = build_interpreter(
            backend=args.backend,
            live_models=bool(args.live_models),
            guarded_preflight=guarded_preflight,
        )
        result = benchmark_interpreter(
            interpreter,
            cases,
            schema=schema,
            semantic_context=semantic_context,
            semantic_contexts=semantic_contexts,
            force_optional_model=bool(args.force_model),
            repetitions=args.repetitions,
            clock=clock,
        )
        payload = result.to_dict()
        if args.guarded_activation_evidence:
            if guarded_start_git is None or guarded_start_records is None:
                raise BenchmarkInputError(
                    "guarded benchmark preflight was not recorded"
                )
            guarded_end_git = _git_snapshot()
            guarded_end_records = _installed_model_records()
            if guarded_start_git != guarded_end_git:
                raise BenchmarkInputError(
                    "Git changed while guarded benchmark was running"
                )
            if guarded_start_records != guarded_end_records:
                raise BenchmarkInputError(
                    "local Ollama artifacts changed while guarded benchmark was running"
                )
            guarded_inputs = _validate_guarded_input_snapshot(
                guarded_preflight.inputs,
                expected_paths={
                    "dataset": args.dataset,
                    "schema": args.schema,
                    "context": args.context,
                    "contexts": args.contexts,
                    "benchmark_tool": Path(__file__),
                },
            )
            payload["activation_evidence"] = build_guarded_activation_evidence(
                model_name=str(args.model_name),
                registration_report=args.registration_report,
                dataset=args.dataset,
                schema=args.schema,
                context=args.context,
                contexts=args.contexts,
                provider=interpreter.status(),
                git=guarded_end_git,
                installed_records=guarded_end_records,
                measured_payload=payload,
                input_snapshot=guarded_inputs,
            )
    except (BenchmarkInputError, OSError, RuntimeError, json.JSONDecodeError) as exc:
        print(_error_json(str(exc)), file=sys.stderr)
        return 2

    text = json.dumps(
        payload,
        ensure_ascii=False,
        indent=None if args.compact else 2,
        sort_keys=True,
    )
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf-8")
    else:
        print(text)
    return 0 if payload["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
