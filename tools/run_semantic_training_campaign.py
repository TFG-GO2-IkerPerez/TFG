#!/usr/bin/env python3
"""Run a resumable, dev-only semantic QLoRA selection campaign."""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[1]
CAMPAIGN_SCHEMA = "tfg.semantic-training-campaign.v1"
CAMPAIGN_CONTRACT_SCHEMA = "tfg.semantic-training-campaign-contract.v1"
TRAINING_SCHEMA = "tfg.semantic-model-training.v1"
REGISTRATION_SCHEMA = "tfg.semantic_local_model_prepare.v2"
MATRIX_SCHEMA = "tfg.semantic-model-matrix.v1"
DEFAULT_CAMPAIGN = "hri-qwen3-1.7b-v1"
DEFAULT_OUTPUT_ROOT = REPO_ROOT / "var" / "models" / "semantic-campaign"
DEFAULT_STATE_ROOT = REPO_ROOT / "var" / "semantic" / "campaigns"
TRAIN_WRAPPER = REPO_ROOT / "scripts" / "train_semantic_interpreter_lora.sh"
REGISTER_WRAPPER = REPO_ROOT / "scripts" / "prepare_local_semantic_model.sh"
MATRIX_TOOL = REPO_ROOT / "tools" / "run_semantic_model_matrix.py"
DEFAULT_CORPUS_MANIFEST = REPO_ROOT / "var" / "semantic" / "corpus" / "manifest.json"
CORPUS_MANIFEST = Path(
    os.environ.get("TFG_SEMANTIC_CORPUS_MANIFEST", str(DEFAULT_CORPUS_MANIFEST))
)
MIN_DISK_FREE_GIB = 12.0


class CampaignError(RuntimeError):
    """Raised when a campaign cannot continue without invalidating evidence."""


@dataclass(frozen=True)
class TrainingProfile:
    name: str
    lora_rank: int
    learning_rate: float
    epochs: float
    early_stopping_patience: int
    description: str
    max_seq_length: int = 2048
    batch_size: int = 1
    eval_batch_size: int = 1
    gradient_accumulation: int = 8
    dataloader_workers: int = 0
    dataset_num_proc: int = 1
    logging_steps: int = 5
    eval_steps: int = 25
    save_steps: int = 50
    seed: int = 20260710
    quantization: str = "q4_k_m"


PROFILES: dict[str, TrainingProfile] = {
    "balanced": TrainingProfile(
        name="balanced",
        lora_rank=16,
        learning_rate=1e-4,
        epochs=3.0,
        early_stopping_patience=3,
        description="Primary latency/capacity balance for the 8 GB GPU.",
    ),
    "capacity": TrainingProfile(
        name="capacity",
        lora_rank=32,
        learning_rate=7.5e-5,
        epochs=4.0,
        early_stopping_patience=4,
        description="Higher adapter capacity with a slower update rate.",
    ),
    "conservative": TrainingProfile(
        name="conservative",
        lora_rank=16,
        learning_rate=5e-5,
        epochs=4.0,
        early_stopping_patience=4,
        description="Lower learning rate to test generalization and stability.",
    ),
    "final": TrainingProfile(
        name="final",
        lora_rank=32,
        learning_rate=5e-5,
        epochs=3.0,
        early_stopping_patience=4,
        description=(
            "Final consumed-holdout curriculum with fresh isolated evaluation."
        ),
        max_seq_length=1536,
        batch_size=2,
        eval_batch_size=1,
        gradient_accumulation=4,
        dataloader_workers=2,
        dataset_num_proc=2,
        logging_steps=10,
        eval_steps=50,
        save_steps=50,
        seed=20260712,
    ),
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, path)


def _load_json(path: Path, label: str) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CampaignError(f"cannot read {label}: {path}") from exc
    if not isinstance(payload, dict):
        raise CampaignError(f"{label} is not a JSON object: {path}")
    return payload


def _corpus_inputs(manifest_path: Path) -> dict[str, Path]:
    manifest_path = manifest_path.expanduser().resolve()
    manifest = _load_json(manifest_path, "corpus manifest")
    if manifest.get("schema") != "tfg.semantic-interpreter.generated-corpus.v3":
        raise CampaignError("unexpected corpus manifest schema")
    artifacts = manifest.get("artifacts")
    if not isinstance(artifacts, dict):
        raise CampaignError("corpus manifest has no artifact map")
    resolved: dict[str, Path] = {"corpus_manifest": manifest_path}
    for key in ("dataset", "contexts", "sft_train", "sft_dev"):
        raw = str(artifacts.get(key) or "")
        path = Path(raw).expanduser()
        if not path.is_absolute():
            path = manifest_path.parent / path
        path = path.resolve()
        expected = str(artifacts.get(f"{key}_sha256") or "")
        if not path.is_file() or not expected or _sha256(path) != expected:
            raise CampaignError(f"corpus artifact is missing or changed: {key}")
        resolved[key] = path
    return resolved


def _git_snapshot() -> dict[str, Any]:
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=REPO_ROOT,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    status = subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=REPO_ROOT,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    return {
        "commit": commit.stdout.strip() or None,
        "dirty": bool(status.stdout.strip()),
    }


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9._-]+", "-", value.lower()).strip("-._")


def expand_profiles(raw_profiles: list[str] | None) -> list[TrainingProfile]:
    requested = raw_profiles or ["balanced"]
    if "all" in requested:
        if len(requested) != 1:
            raise CampaignError("--profile all cannot be combined with another profile")
        names = list(PROFILES)
    else:
        names = requested
    unknown = [name for name in names if name not in PROFILES]
    if unknown:
        raise CampaignError(f"unknown training profiles: {unknown}")
    if len(set(names)) != len(names):
        raise CampaignError("training profiles must not be repeated")
    return [PROFILES[name] for name in names]


def latest_checkpoint(output: Path) -> Path | None:
    checkpoints = output / "checkpoints"
    candidates: list[tuple[int, Path]] = []
    if not checkpoints.is_dir():
        return None
    for path in checkpoints.iterdir():
        match = re.fullmatch(r"checkpoint-([1-9][0-9]*)", path.name)
        if path.is_dir() and match and (path / "trainer_state.json").is_file():
            candidates.append((int(match.group(1)), path.resolve()))
    return max(candidates, default=(0, None), key=lambda item: item[0])[1]


def _valid_training_manifest(output: Path) -> dict[str, Any] | None:
    path = output / "training_manifest.json"
    if not path.is_file():
        return None
    payload = _load_json(path, "training manifest")
    if (
        payload.get("schema") != TRAINING_SCHEMA
        or payload.get("ok") is not True
        or payload.get("source_drift") is not False
    ):
        return None
    gguf_files = payload.get("gguf_files")
    if not isinstance(gguf_files, list) or not gguf_files:
        return None
    for entry in gguf_files:
        if not isinstance(entry, dict):
            return None
        artifact = Path(str(entry.get("path") or "")).expanduser().resolve()
        if not artifact.is_file() or _sha256(artifact) != entry.get("sha256"):
            return None
    return payload


def select_gguf(manifest: dict[str, Any], quantization: str) -> Path:
    entries = [
        entry
        for entry in manifest.get("gguf_files", [])
        if isinstance(entry, dict) and Path(str(entry.get("path") or "")).is_file()
    ]
    matching = [
        entry
        for entry in entries
        if quantization.lower() in Path(str(entry["path"])).name.lower()
    ]
    selected = matching if matching else entries
    if len(selected) != 1:
        raise CampaignError(
            f"cannot select one {quantization} GGUF from {len(entries)} artifacts"
        )
    path = Path(str(selected[0]["path"])).expanduser().resolve()
    if _sha256(path) != selected[0].get("sha256"):
        raise CampaignError(f"GGUF hash changed: {path}")
    return path


def _training_command(
    profile: TrainingProfile,
    output: Path,
    resume_checkpoint: Path | None,
    corpus_inputs: dict[str, Path],
) -> list[str]:
    command = [
        str(TRAIN_WRAPPER),
        "--output",
        str(output),
        "--train",
        str(corpus_inputs["sft_train"]),
        "--dev",
        str(corpus_inputs["sft_dev"]),
        "--corpus-manifest",
        str(corpus_inputs["corpus_manifest"]),
        "--max-seq-length",
        str(profile.max_seq_length),
        "--lora-rank",
        str(profile.lora_rank),
        "--batch-size",
        str(profile.batch_size),
        "--eval-batch-size",
        str(profile.eval_batch_size),
        "--gradient-accumulation",
        str(profile.gradient_accumulation),
        "--dataloader-workers",
        str(profile.dataloader_workers),
        "--dataset-num-proc",
        str(profile.dataset_num_proc),
        "--epochs",
        str(profile.epochs),
        "--learning-rate",
        str(profile.learning_rate),
        "--seed",
        str(profile.seed),
        "--early-stopping-patience",
        str(profile.early_stopping_patience),
        "--logging-steps",
        str(profile.logging_steps),
        "--eval-steps",
        str(profile.eval_steps),
        "--save-steps",
        str(profile.save_steps),
        "--quantization",
        profile.quantization,
    ]
    if resume_checkpoint is not None:
        command.extend(["--resume-from-checkpoint", str(resume_checkpoint)])
    return command


def _registration_command(
    *, gguf: Path, model_name: str, profile_state: Path
) -> list[str]:
    return [
        str(REGISTER_WRAPPER),
        "--target",
        str(gguf.parent),
        "--filename",
        gguf.name,
        "--model-name",
        model_name,
        "--env-file",
        str(profile_state / "candidate.env"),
        "--modelfile",
        str(profile_state / "candidate.Modelfile"),
        "--report",
        str(profile_state / "registration.json"),
        "--register",
        "--warmup",
        "--json",
    ]


def _matrix_command(
    *,
    models: list[str],
    output: Path,
    repetitions: int,
    timeout: float,
    max_p95: float,
    corpus_inputs: dict[str, Path],
) -> list[str]:
    command = [
        str(REPO_ROOT / ".venv" / "bin" / "python"),
        str(MATRIX_TOOL),
    ]
    for model in models:
        command.extend(["--model", model])
    command.extend(
        [
            "--split",
            "dev",
            "--repetitions",
            str(repetitions),
            "--timeout-seconds",
            str(timeout),
            "--max-p95-ms",
            str(max_p95),
            "--dataset",
            str(corpus_inputs["dataset"]),
            "--contexts",
            str(corpus_inputs["contexts"]),
            "--output",
            str(output),
        ]
    )
    return command


def _run_logged(command: list[str], log_path: Path, *, echo: bool = True) -> int:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8") as log:
        log.write(f"\n[{_utc_now()}] COMMAND {json.dumps(command)}\n")
        log.flush()
        process = subprocess.Popen(
            command,
            cwd=REPO_ROOT,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            bufsize=1,
        )
        assert process.stdout is not None
        try:
            for line in process.stdout:
                log.write(line)
                log.flush()
                if echo:
                    print(line, end="", flush=True)
            return process.wait()
        except KeyboardInterrupt:
            if process.poll() is None:
                process.send_signal(signal.SIGINT)
                try:
                    process.wait(timeout=30)
                except subprocess.TimeoutExpired:
                    process.terminate()
                    process.wait(timeout=30)
            raise


def _stop_model(model_name: str) -> None:
    subprocess.run(
        ["ollama", "stop", model_name],
        cwd=REPO_ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
        timeout=30,
    )


def _ac_power_online() -> bool | None:
    states = []
    for path in Path("/sys/class/power_supply").glob("*/online"):
        try:
            states.append(path.read_text(encoding="utf-8").strip() == "1")
        except OSError:
            continue
    return any(states) if states else None


def _campaign_contract(
    args: argparse.Namespace,
    profiles: list[TrainingProfile],
    corpus_inputs: dict[str, Path],
) -> dict[str, Any]:
    inputs = {}
    for label, key in {
        "eval_dataset": "dataset",
        "contexts": "contexts",
        "sft_train": "sft_train",
        "sft_dev": "sft_dev",
        "corpus_manifest": "corpus_manifest",
    }.items():
        path = corpus_inputs[key]
        inputs[label] = {"path": str(path.resolve()), "sha256": _sha256(path)}
    return {
        "schema": CAMPAIGN_CONTRACT_SCHEMA,
        "campaign": args.campaign,
        "git": _git_snapshot(),
        "profiles": [asdict(profile) for profile in profiles],
        "dev_evaluation": {
            "split": "dev",
            "repetitions": args.repetitions,
            "timeout_seconds": args.timeout_seconds,
            "max_p95_ms": args.max_p95_ms,
            "holdout_allowed": False,
        },
        "inputs": inputs,
    }


def build_plan(args: argparse.Namespace) -> dict[str, Any]:
    profiles = expand_profiles(args.profile)
    corpus_inputs = _corpus_inputs(args.corpus_manifest)
    campaign_slug = _slug(args.campaign)
    if not campaign_slug or campaign_slug != args.campaign:
        raise CampaignError(
            "campaign name must already be a lowercase filesystem-safe slug"
        )
    output_root = args.output_root.expanduser().resolve() / campaign_slug
    state_root = args.state_root.expanduser().resolve() / campaign_slug
    records = []
    for profile in profiles:
        output = output_root / profile.name
        completed = _valid_training_manifest(output)
        checkpoint = None if completed else latest_checkpoint(output)
        if output.exists() and completed is None and checkpoint is None:
            state = "restartable_without_checkpoint"
        elif completed is not None:
            state = "complete"
        elif checkpoint is not None:
            state = "resumable"
        else:
            state = "new"
        resume_checkpoint = checkpoint if args.resume else None
        records.append(
            {
                "profile": profile.name,
                "description": profile.description,
                "state": state,
                "output": str(output),
                "checkpoint": str(checkpoint) if checkpoint else None,
                "training_command": _training_command(
                    profile, output, resume_checkpoint, corpus_inputs
                ),
                "model_name": f"tfg-semantic-{campaign_slug}-{profile.name}",
                "state_dir": str(state_root / "profiles" / profile.name),
            }
        )
    return {
        "schema": CAMPAIGN_SCHEMA,
        "dry_run": not args.execute,
        "campaign": campaign_slug,
        "output_root": str(output_root),
        "state_root": str(state_root),
        "resume": args.resume,
        "corpus_inputs": {key: str(path) for key, path in corpus_inputs.items()},
        "profiles": records,
        "holdout_allowed": False,
    }


def _assert_plan_can_execute(plan: dict[str, Any]) -> None:
    for record in plan["profiles"]:
        state = record["state"]
        if state == "complete" and not plan["resume"]:
            raise CampaignError(
                f"profile {record['profile']} already completed; use --resume"
            )
        if state == "resumable" and not plan["resume"]:
            raise CampaignError(
                f"profile {record['profile']} has a checkpoint; use --resume"
            )
        if state == "restartable_without_checkpoint" and not plan["resume"]:
            raise CampaignError(
                f"profile {record['profile']} has an interrupted output; use --resume"
            )


def _archive_uncheckpointed_output(output: Path) -> Path:
    suffix = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    archived = output.with_name(f"{output.name}.interrupted-{suffix}")
    counter = 1
    while archived.exists():
        archived = output.with_name(f"{output.name}.interrupted-{suffix}-{counter}")
        counter += 1
    output.rename(archived)
    return archived


def _verify_or_write_contract(
    path: Path, contract: dict[str, Any], *, resume: bool
) -> None:
    if path.exists():
        existing = _load_json(path, "campaign contract")
        if existing != contract:
            raise CampaignError(
                "campaign contract changed; use a new campaign name instead of mixing runs"
            )
        if not resume:
            raise CampaignError("campaign already exists; use --resume")
        return
    _write_json_atomic(path, contract)


def _initial_manifest(plan: dict[str, Any], contract_path: Path) -> dict[str, Any]:
    return {
        "schema": CAMPAIGN_SCHEMA,
        "ok": False,
        "status": "running",
        "campaign": plan["campaign"],
        "created_at": _utc_now(),
        "updated_at": _utc_now(),
        "contract": str(contract_path),
        "contract_sha256": _sha256(contract_path),
        "holdout_consumed": False,
        "runtime_activated": False,
        "ac_power_online_at_start": _ac_power_online(),
        "profiles": {},
        "matrix": None,
        "error": None,
    }


def _save_manifest(path: Path, manifest: dict[str, Any]) -> None:
    manifest["updated_at"] = _utc_now()
    _write_json_atomic(path, manifest)


def execute_campaign(args: argparse.Namespace, plan: dict[str, Any]) -> dict[str, Any]:
    _assert_plan_can_execute(plan)
    git = _git_snapshot()
    if git["dirty"] is not False:
        raise CampaignError("campaign execution requires a clean Git worktree")
    ac_power_online = _ac_power_online()
    if ac_power_online is False:
        raise CampaignError("connect AC power before starting a long training campaign")
    disk_free_gib = shutil.disk_usage(REPO_ROOT).free / 1024**3
    if disk_free_gib < MIN_DISK_FREE_GIB:
        raise CampaignError(
            f"at least {MIN_DISK_FREE_GIB:.0f} GiB free disk is required; "
            f"available={disk_free_gib:.2f} GiB"
        )

    profiles = expand_profiles(args.profile)
    corpus_inputs = {
        key: Path(value).expanduser().resolve()
        for key, value in plan["corpus_inputs"].items()
    }
    state_root = Path(plan["state_root"])
    state_root.mkdir(parents=True, exist_ok=True)
    contract_path = state_root / "campaign_contract.json"
    contract = _campaign_contract(args, profiles, corpus_inputs)
    if contract["git"]["dirty"] is not False:
        raise CampaignError("campaign contract requires a clean Git worktree")
    _verify_or_write_contract(contract_path, contract, resume=args.resume)
    manifest_path = state_root / "campaign_manifest.json"
    manifest = (
        _load_json(manifest_path, "campaign manifest")
        if manifest_path.is_file()
        else _initial_manifest(plan, contract_path)
    )
    manifest["status"] = "running"
    manifest["ok"] = False
    manifest["error"] = None
    manifest["disk_free_gib_at_start"] = round(disk_free_gib, 3)
    _save_manifest(manifest_path, manifest)

    model_names: list[str] = []
    for profile, record in zip(profiles, plan["profiles"], strict=True):
        output = Path(record["output"])
        profile_state = Path(record["state_dir"])
        profile_state.mkdir(parents=True, exist_ok=True)
        training_manifest = _valid_training_manifest(output)
        profile_record = manifest["profiles"].setdefault(profile.name, {})
        profile_record.update(
            {
                "profile": asdict(profile),
                "output": str(output),
                "model_name": record["model_name"],
                "status": "training",
                "started_at": profile_record.get("started_at") or _utc_now(),
            }
        )
        _save_manifest(manifest_path, manifest)

        if training_manifest is None:
            checkpoint = latest_checkpoint(output) if args.resume else None
            if output.exists() and checkpoint is None and args.resume:
                archived = _archive_uncheckpointed_output(output)
                profile_record["archived_uncheckpointed_output"] = str(archived)
            command = _training_command(profile, output, checkpoint, corpus_inputs)
            profile_record["training_command"] = command
            profile_record["resume_checkpoint"] = (
                str(checkpoint) if checkpoint else None
            )
            _save_manifest(manifest_path, manifest)
            returncode = _run_logged(command, profile_state / "training.log", echo=True)
            if returncode != 0:
                raise CampaignError(
                    f"training profile {profile.name} exited with {returncode}"
                )
            training_manifest = _valid_training_manifest(output)
            if training_manifest is None:
                raise CampaignError(
                    f"training profile {profile.name} produced no valid manifest"
                )
        else:
            profile_record["training_skipped_as_complete"] = True

        gguf = select_gguf(training_manifest, profile.quantization)
        model_name = record["model_name"]
        registration_path = profile_state / "registration.json"
        registration_command = _registration_command(
            gguf=gguf, model_name=model_name, profile_state=profile_state
        )
        profile_record.update(
            {
                "status": "registering",
                "training_manifest": str(output / "training_manifest.json"),
                "training_manifest_sha256": _sha256(output / "training_manifest.json"),
                "gguf": str(gguf),
                "gguf_sha256": _sha256(gguf),
                "registration_command": registration_command,
            }
        )
        _save_manifest(manifest_path, manifest)
        try:
            returncode = _run_logged(
                registration_command, profile_state / "registration.log", echo=True
            )
        finally:
            _stop_model(model_name)
        if returncode != 0:
            raise CampaignError(
                f"registration profile {profile.name} exited with {returncode}"
            )
        registration = _load_json(registration_path, "registration report")
        if (
            registration.get("schema") != REGISTRATION_SCHEMA
            or registration.get("ok") is not True
            or registration.get("registration_executed") is not True
            or registration.get("runtime_activated") is not False
            or registration.get("model_sha256") != _sha256(gguf)
        ):
            raise CampaignError(f"invalid registration evidence for {profile.name}")
        profile_record.update(
            {
                "status": "ready_for_dev",
                "registration_report": str(registration_path),
                "registration_report_sha256": _sha256(registration_path),
                "ollama_model_id": registration.get("ollama_model_id"),
                "finished_at": _utc_now(),
            }
        )
        model_names.append(model_name)
        _save_manifest(manifest_path, manifest)

    matrix_path = state_root / "matrix-dev.json"
    matrix_command = _matrix_command(
        models=model_names,
        output=matrix_path,
        repetitions=args.repetitions,
        timeout=args.timeout_seconds,
        max_p95=args.max_p95_ms,
        corpus_inputs=corpus_inputs,
    )
    manifest["status"] = "evaluating_dev"
    manifest["matrix_command"] = matrix_command
    _save_manifest(manifest_path, manifest)
    returncode = _run_logged(matrix_command, state_root / "matrix-dev.log", echo=False)
    if returncode not in {0, 1} or not matrix_path.is_file():
        raise CampaignError(f"dev matrix exited with {returncode}")
    matrix = _load_json(matrix_path, "dev matrix")
    if (
        matrix.get("schema") != MATRIX_SCHEMA
        or matrix.get("split") != "dev"
        or matrix.get("holdout_consumed") is not False
        or matrix.get("source_drift") is not False
    ):
        raise CampaignError("dev matrix evidence is incomplete or contaminated")
    manifest.update(
        {
            "ok": True,
            "status": "complete",
            "holdout_consumed": False,
            "runtime_activated": False,
            "matrix": {
                "path": str(matrix_path),
                "sha256": _sha256(matrix_path),
                "dev_gate_passed": matrix.get("ok") is True,
                "selected_model": matrix.get("selected_model"),
                "provisional_leader": matrix.get("provisional_leader"),
                "ranking": matrix.get("ranking"),
            },
            "finished_at": _utc_now(),
        }
    )
    _save_manifest(manifest_path, manifest)
    return manifest


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--campaign", default=DEFAULT_CAMPAIGN)
    parser.add_argument(
        "--profile",
        action="append",
        choices=(*PROFILES, "all"),
        help="Repeat for selected profiles; default is balanced.",
    )
    parser.add_argument("--output-root", type=Path, default=DEFAULT_OUTPUT_ROOT)
    parser.add_argument("--state-root", type=Path, default=DEFAULT_STATE_ROOT)
    parser.add_argument("--corpus-manifest", type=Path, default=CORPUS_MANIFEST)
    parser.add_argument("--repetitions", type=int, default=2)
    parser.add_argument("--timeout-seconds", type=float, default=8.0)
    parser.add_argument("--max-p95-ms", type=float, default=4000.0)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Run the long campaign. Without this flag only the plan is printed.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.repetitions <= 0:
        print(
            json.dumps(
                {
                    "schema": CAMPAIGN_SCHEMA,
                    "ok": False,
                    "error": "repetitions must be positive",
                }
            )
        )
        return 2
    try:
        plan = build_plan(args)
        if not args.execute:
            print(json.dumps(plan, ensure_ascii=False, indent=2, sort_keys=True))
            return 0
        state_root = Path(plan["state_root"])
        state_root.mkdir(parents=True, exist_ok=True)
        lock_path = state_root / "campaign.lock"
        with lock_path.open("w", encoding="utf-8") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise CampaignError("another process owns this campaign lock") from exc
            lock.write(f"pid={os.getpid()} started={_utc_now()}\n")
            lock.flush()
            result = execute_campaign(args, plan)
    except KeyboardInterrupt:
        state_root = args.state_root.expanduser().resolve() / _slug(args.campaign)
        manifest_path = state_root / "campaign_manifest.json"
        if manifest_path.is_file():
            manifest = _load_json(manifest_path, "campaign manifest")
            manifest.update(
                {"ok": False, "status": "interrupted", "error": "operator_interrupt"}
            )
            _save_manifest(manifest_path, manifest)
        print("[CAMPAIGN] interrupted; rerun with --execute --resume", file=sys.stderr)
        return 130
    except (CampaignError, OSError, subprocess.SubprocessError) as exc:
        state_root = args.state_root.expanduser().resolve() / _slug(args.campaign)
        manifest_path = state_root / "campaign_manifest.json"
        if manifest_path.is_file():
            manifest = _load_json(manifest_path, "campaign manifest")
            manifest.update({"ok": False, "status": "failed", "error": str(exc)})
            _save_manifest(manifest_path, manifest)
        print(json.dumps({"schema": CAMPAIGN_SCHEMA, "ok": False, "error": str(exc)}))
        return 2
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
