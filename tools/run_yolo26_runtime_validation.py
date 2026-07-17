#!/usr/bin/env python3
"""Run the autonomous post-semantic YOLO26 runtime validation campaign.

This controller deliberately stops before custom training when no frozen,
audited lab dataset exists. It validates the deployable stock baseline and
records the remaining physical-data gate without treating it as an error.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence


SCHEMA = "tfg.yolo26.runtime-validation-controller.v1"
TERMINAL_SEMANTIC_STATES = {"promoted", "dev_blocked", "release_blocked"}


class DefinitiveFailure(RuntimeError):
    """A deterministic contract failed and retries cannot repair it."""


class TransientFailure(RuntimeError):
    """Host/runtime state may recover on a bounded systemd retry."""


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _write_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=True, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, path)


def _load_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _state(
    *,
    status: str,
    progress: int,
    started_at: str,
    semantic_campaign: str,
    attempt: int,
    ok: bool = False,
    error: str | None = None,
    gpu_report: Path | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "schema": SCHEMA,
        "status": status,
        "ok": ok,
        "progress_percent": progress,
        "started_at": started_at,
        "updated_at": _utc_now(),
        "attempt": attempt,
        "semantic_campaign": semantic_campaign,
        "baseline": {
            "model": "yolo26n",
            "scope": "observation_and_runtime_validation",
        },
        "custom_model": {
            "status": "awaiting_real_labeled_dataset",
            "required_gates": [
                "capture_with_consent",
                "frozen_train_val_test",
                "dataset_audit",
                "training",
                "test_evaluation",
                "per_class_acceptance",
                "onnx_export",
            ],
        },
    }
    if error:
        payload["error"] = error
    if gpu_report is not None:
        payload["gpu_report"] = str(gpu_report)
    if ok:
        payload["completed_at"] = _utc_now()
    return payload


def _run(command: Sequence[str], *, cwd: Path, env: dict[str, str]) -> None:
    rendered = " ".join(command)
    print(f"[RUN] {rendered}", flush=True)
    try:
        subprocess.run(command, cwd=cwd, env=env, check=True)
    except FileNotFoundError as exc:
        raise DefinitiveFailure(f"required command not found: {command[0]}") from exc
    except subprocess.CalledProcessError as exc:
        raise DefinitiveFailure(
            f"command failed with exit {exc.returncode}: {rendered}"
        ) from exc


def _systemd_active(unit: str) -> bool:
    result = subprocess.run(
        ["systemctl", "is-active", "--quiet", unit],
        check=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return result.returncode == 0


def _wait_for_semantic_release(
    *,
    state_path: Path,
    service_unit: str,
    timeout_seconds: int,
    poll_seconds: int,
    write_state: Any,
) -> str:
    deadline = time.monotonic() + timeout_seconds
    while True:
        semantic = _load_json(state_path)
        status = str(semantic.get("status") or "pending")
        if status in TERMINAL_SEMANTIC_STATES:
            return status
        if time.monotonic() >= deadline:
            raise TransientFailure(
                f"semantic campaign is not terminal after {timeout_seconds}s "
                f"(status={status}, active={_systemd_active(service_unit)})"
            )
        write_state(status)
        time.sleep(poll_seconds)


def _free_vram_mib() -> int:
    try:
        result = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=memory.free",
                "--format=csv,noheader,nounits",
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        first = result.stdout.strip().splitlines()[0]
        return int(first.strip())
    except (
        FileNotFoundError,
        IndexError,
        ValueError,
        subprocess.CalledProcessError,
    ) as exc:
        raise TransientFailure("cannot query NVIDIA free VRAM") from exc


def _wait_for_gpu(
    *,
    minimum_mib: int,
    timeout_seconds: int,
    poll_seconds: int,
    write_state: Any,
) -> int:
    deadline = time.monotonic() + timeout_seconds
    while True:
        free_mib = _free_vram_mib()
        if free_mib >= minimum_mib:
            return free_mib
        if time.monotonic() >= deadline:
            raise TransientFailure(
                f"GPU has {free_mib} MiB free; requires {minimum_mib} MiB"
            )
        write_state(str(free_mib))
        time.sleep(poll_seconds)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repo", type=Path, default=Path(__file__).resolve().parents[1]
    )
    parser.add_argument("--semantic-campaign", default="hri-qwen3-1.7b-v8-context-r2")
    parser.add_argument("--semantic-wait-timeout", type=int, default=1800)
    parser.add_argument("--gpu-wait-timeout", type=int, default=1800)
    parser.add_argument("--poll-seconds", type=int, default=10)
    parser.add_argument("--min-free-vram-mib", type=int, default=1024)
    parser.add_argument("--max-p95-ms", type=float, default=250.0)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    code_root = Path(__file__).resolve().parents[1]
    repo = args.repo.expanduser().resolve()
    report_root = repo / "var" / "perception" / "yolo26-runtime-validation"
    state_path = report_root / "controller.json"
    gpu_report = report_root / "gpu-runtime.json"
    previous = _load_json(state_path)
    attempt = int(previous.get("attempt") or 0) + 1
    started_at = _utc_now()
    semantic_unit = f"tfg-semantic-evaluation@{args.semantic_campaign}.service"
    semantic_state = (
        repo
        / "var"
        / "semantic"
        / "campaigns"
        / args.semantic_campaign
        / "evaluation-controller.json"
    )

    def publish(
        status: str,
        progress: int,
        *,
        ok: bool = False,
        error: str | None = None,
    ) -> None:
        _write_atomic(
            state_path,
            _state(
                status=status,
                progress=progress,
                started_at=started_at,
                semantic_campaign=args.semantic_campaign,
                attempt=attempt,
                ok=ok,
                error=error,
                gpu_report=gpu_report if gpu_report.is_file() else None,
            ),
        )

    try:
        publish("waiting_for_semantic_release", 5)
        semantic_status = _wait_for_semantic_release(
            state_path=semantic_state,
            service_unit=semantic_unit,
            timeout_seconds=args.semantic_wait_timeout,
            poll_seconds=args.poll_seconds,
            write_state=lambda status: publish(
                f"waiting_for_semantic_release:{status}", 5
            ),
        )
        print(f"[PASS] semantic GPU owner is terminal: {semantic_status}", flush=True)

        publish("validating_prepared_environment", 20)
        venv_python = repo / ".deps" / "perception-venv" / "bin" / "python"
        weights = repo / ".deps" / "perception" / "yolo26n.pt"
        lock = repo / ".deps" / "perception" / "perception-env-lock.json"
        cpu_report = repo / ".deps" / "perception" / "prepared-runtime.json"
        for required in (venv_python, weights, lock):
            if not required.is_file():
                raise DefinitiveFailure(
                    f"prepared YOLO26 artifact is missing: {required}"
                )

        env = os.environ.copy()
        env["HOME"] = str(Path.home())
        env["PYTHONNOUSERSITE"] = "1"
        env.pop("PYTHONPATH", None)
        _run(
            [
                str(venv_python),
                str(code_root / "tools" / "verify_yolo26_prepared_runtime.py"),
                "--venv",
                str(repo / ".deps" / "perception-venv"),
                "--weights",
                str(weights),
                "--lock",
                str(lock),
                "--report",
                str(cpu_report),
                "--expected-ultralytics",
                "8.4.92",
                "--expected-numpy",
                "1.26.4",
            ],
            cwd=repo,
            env={**env, "CUDA_VISIBLE_DEVICES": ""},
        )
        _run(
            [str(code_root / "scripts" / "smoke_yolo26_ros_abi.sh")],
            cwd=code_root,
            env={
                **os.environ.copy(),
                "TFG_YOLO26_VENV": str(venv_python.parent.parent),
            },
        )

        publish("waiting_for_gpu_capacity", 35)
        _wait_for_gpu(
            minimum_mib=args.min_free_vram_mib,
            timeout_seconds=args.gpu_wait_timeout,
            poll_seconds=args.poll_seconds,
            write_state=lambda free: publish(f"waiting_for_gpu_capacity:{free}MiB", 35),
        )

        publish("running_cuda_inference", 50)
        try:
            subprocess.run(
                [
                    str(venv_python),
                    str(code_root / "tools" / "verify_yolo26_gpu_runtime.py"),
                    "--weights",
                    str(weights),
                    "--report",
                    str(gpu_report),
                    "--max-p95-ms",
                    str(args.max_p95_ms),
                    "--min-free-vram-mib",
                    str(args.min_free_vram_mib),
                ],
                cwd=repo,
                env=env,
                check=True,
            )
        except subprocess.CalledProcessError as exc:
            raise TransientFailure(
                f"CUDA runtime probe failed with exit {exc.returncode}"
            ) from exc

        publish("validating_perception_contracts", 75)
        repo_python = code_root / ".venv" / "bin" / "python"
        contract_env = os.environ.copy()
        contract_env["PYTHON"] = str(repo_python)
        _run(
            [str(code_root / "scripts" / "smoke_perception_inventory.sh")],
            cwd=code_root,
            env=contract_env,
        )
        _run(
            [str(code_root / "scripts" / "audit_perception_inventory_contract.sh")],
            cwd=code_root,
            env=contract_env,
        )
        _run(
            [
                str(repo_python),
                "-m",
                "pytest",
                "-q",
                "tests/test_yolo26_deployment_runtime_contract.py",
                "tests/test_yolo26_pipeline_coherence.py",
                "tests/test_perception_lidar_fusion.py",
            ],
            cwd=code_root,
            env=contract_env,
        )

        publish("baseline_ready_awaiting_real_dataset", 100, ok=True)
        print(
            "[PASS] YOLO26 baseline CUDA/runtime gates passed; "
            "custom model remains gated by a frozen real lab dataset.",
            flush=True,
        )
        return 0
    except TransientFailure as exc:
        publish("transient_failure_retry_scheduled", 0, error=str(exc))
        print(f"[RETRY] {exc}", file=sys.stderr, flush=True)
        return 75
    except DefinitiveFailure as exc:
        publish("blocked", 100, error=str(exc))
        print(f"[BLOCKED] {exc}", file=sys.stderr, flush=True)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
