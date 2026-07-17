#!/usr/bin/env python3
"""QLoRA fine-tuning for the non-actuating local semantic interpreter."""

from __future__ import annotations

import argparse
import hashlib
import inspect
import json
import os
import platform
import re
import shutil
import subprocess
import time
import warnings
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TRAIN = REPO_ROOT / "var" / "semantic" / "corpus" / "sft_train.jsonl"
DEFAULT_DEV = REPO_ROOT / "var" / "semantic" / "corpus" / "sft_dev.jsonl"
DEFAULT_CORPUS_MANIFEST = REPO_ROOT / "var" / "semantic" / "corpus" / "manifest.json"
DEFAULT_OUTPUT = REPO_ROOT / "var" / "models" / "tfg-semantic-qwen3-1.7b-lora"
DEFAULT_MODEL = "unsloth/Qwen3-1.7B-unsloth-bnb-4bit"
TRAINING_SCHEMA = "tfg.semantic-model-training.v1"
RUN_CONTRACT_SCHEMA = "tfg.semantic-model-training-run.v1"
RUN_CONTRACT_FILENAME = "training_run_contract.json"
MIN_GPU_TOTAL_MIB = 7500
MIN_GPU_FREE_MIB = 6800
MIN_MEMORY_AVAILABLE_GIB = 4.0
MIN_SWAP_FREE_GIB = 8.0


class TrainingInputError(ValueError):
    """Raised before allocating a model when training inputs are unsafe."""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _tree_sha256(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(item for item in root.rglob("*") if item.is_file()):
        relative = path.relative_to(root).as_posix()
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(bytes.fromhex(_sha256(path)))
        digest.update(b"\0")
    return digest.hexdigest()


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


def _jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        raise TrainingInputError(f"dataset not found: {path}")
    rows = [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if not rows:
        raise TrainingInputError(f"dataset is empty: {path}")
    return rows


def _memory_snapshot() -> dict[str, float]:
    values: dict[str, int] = {}
    for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
        key, raw = line.split(":", 1)
        values[key] = int(raw.strip().split()[0])
    return {
        "available_gib": round(values.get("MemAvailable", 0) / 1024 / 1024, 3),
        "swap_total_gib": round(values.get("SwapTotal", 0) / 1024 / 1024, 3),
        "swap_free_gib": round(values.get("SwapFree", 0) / 1024 / 1024, 3),
    }


def _gpu_snapshot() -> dict[str, Any]:
    result = subprocess.run(
        [
            "nvidia-smi",
            "--query-gpu=name,memory.total,memory.used,memory.free,compute_cap",
            "--format=csv,noheader,nounits",
        ],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
        timeout=15,
    )
    if result.returncode != 0 or not result.stdout.strip():
        raise TrainingInputError(f"NVIDIA GPU unavailable: {result.stderr.strip()}")
    values = [part.strip() for part in result.stdout.splitlines()[0].split(",")]
    if len(values) != 5:
        raise TrainingInputError("unexpected nvidia-smi output")
    return {
        "name": values[0],
        "memory_total_mib": int(values[1]),
        "memory_used_mib": int(values[2]),
        "memory_free_mib": int(values[3]),
        "compute_capability": values[4],
    }


def _runtime_processes() -> list[str]:
    result = subprocess.run(
        ["ps", "-eo", "comm="],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    blocked = {
        "gzserver",
        "gzclient",
        "rviz2",
        "ros2",
        "nav2_bt_navigator",
    }
    return sorted(
        {line.strip() for line in result.stdout.splitlines() if line.strip() in blocked}
    )


def _ollama_models_loaded() -> list[str]:
    result = subprocess.run(
        ["ollama", "ps"],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=False,
        timeout=15,
    )
    return [line.split()[0] for line in result.stdout.splitlines()[1:] if line.split()]


def _validate_rows(rows: list[dict[str, Any]], expected_split: str) -> None:
    ids: set[str] = set()
    for index, row in enumerate(rows, start=1):
        messages = row.get("messages")
        metadata = row.get("metadata")
        if not isinstance(messages, list) or len(messages) != 3:
            raise TrainingInputError(f"row {index} must contain three messages")
        roles = [
            message.get("role") for message in messages if isinstance(message, dict)
        ]
        if roles != ["system", "user", "assistant"]:
            raise TrainingInputError(f"row {index} has invalid message roles: {roles}")
        if not isinstance(metadata, dict) or metadata.get("split") != expected_split:
            raise TrainingInputError(
                f"row {index} is not isolated to split {expected_split}"
            )
        case_id = str(metadata.get("id") or "")
        if not case_id or case_id in ids:
            raise TrainingInputError(f"duplicate or empty case id: {case_id}")
        ids.add(case_id)
        try:
            candidate = json.loads(str(messages[-1]["content"]))
        except (KeyError, TypeError, json.JSONDecodeError) as exc:
            raise TrainingInputError(f"row {index} has invalid assistant JSON") from exc
        if candidate.get("requested_action") in {"cmd_vel", "ros", "execute"}:
            raise TrainingInputError(f"row {index} contains an actuating output")


def preflight(args: argparse.Namespace) -> dict[str, Any]:
    if args.max_seq_length <= 0 or args.lora_rank <= 0:
        raise TrainingInputError("sequence length and LoRA rank must be positive")
    if args.batch_size <= 0 or args.gradient_accumulation <= 0:
        raise TrainingInputError(
            "batch size and gradient accumulation must be positive"
        )
    if args.eval_batch_size <= 0 or args.dataset_num_proc <= 0:
        raise TrainingInputError(
            "evaluation batch and dataset workers must be positive"
        )
    if args.dataloader_workers < 0:
        raise TrainingInputError("dataloader workers must not be negative")
    if args.learning_rate <= 0 or args.epochs <= 0:
        raise TrainingInputError("learning rate and epochs must be positive")
    if args.eval_steps <= 0 or args.save_steps <= 0 or args.logging_steps <= 0:
        raise TrainingInputError("logging/eval/save steps must be positive")
    if args.save_steps % args.eval_steps:
        raise TrainingInputError("save_steps must be a multiple of eval_steps")
    train_rows = _jsonl(args.train.resolve())
    dev_rows = _jsonl(args.dev.resolve())
    _validate_rows(train_rows, "train")
    _validate_rows(dev_rows, "dev")
    train_ids = {row["metadata"]["id"] for row in train_rows}
    dev_ids = {row["metadata"]["id"] for row in dev_rows}
    if train_ids & dev_ids:
        raise TrainingInputError("train/dev case leakage detected")

    manifest = json.loads(args.corpus_manifest.read_text(encoding="utf-8"))
    source_entries = manifest.get("sources", {}).get("code", [])
    if not isinstance(source_entries, list) or not source_entries:
        raise TrainingInputError("corpus manifest has no code-source lineage")
    for entry in source_entries:
        if not isinstance(entry, dict):
            raise TrainingInputError("invalid code-source lineage entry")
        source_path = Path(str(entry.get("path") or "")).expanduser().resolve()
        expected_source_hash = str(entry.get("sha256") or "")
        if not source_path.is_file() or _sha256(source_path) != expected_source_hash:
            raise TrainingInputError(f"corpus source changed: {source_path}")
    artifacts = manifest.get("artifacts", {})
    expected_hashes = {
        "train": artifacts.get("sft_train_sha256"),
        "dev": artifacts.get("sft_dev_sha256"),
    }
    actual_hashes = {"train": _sha256(args.train), "dev": _sha256(args.dev)}
    if expected_hashes != actual_hashes:
        raise TrainingInputError("corpus files do not match the generated manifest")
    if manifest.get("test_exported_to_sft") is not False:
        raise TrainingInputError("holdout contamination flag is not clean")

    memory = _memory_snapshot()
    gpu = _gpu_snapshot()
    loaded_models = _ollama_models_loaded()
    runtime_processes = _runtime_processes()
    git = _git_snapshot()
    resource_failures: list[str] = []
    if gpu["memory_total_mib"] < MIN_GPU_TOTAL_MIB:
        resource_failures.append("gpu_total_below_7500_mib")
    if gpu["memory_free_mib"] < MIN_GPU_FREE_MIB:
        resource_failures.append("gpu_free_below_6800_mib")
    if (
        memory["available_gib"] < MIN_MEMORY_AVAILABLE_GIB
        and memory["swap_free_gib"] < MIN_SWAP_FREE_GIB
    ):
        resource_failures.append("host_memory_below_gate")
    if loaded_models:
        resource_failures.append("ollama_model_loaded")
    if runtime_processes:
        resource_failures.append("robotics_runtime_active")
    if git["dirty"] is not False:
        resource_failures.append("git_worktree_dirty")
    return {
        "schema": TRAINING_SCHEMA,
        "ok": not resource_failures,
        "train_cases": len(train_rows),
        "dev_cases": len(dev_rows),
        "train_sha256": actual_hashes["train"],
        "dev_sha256": actual_hashes["dev"],
        "holdout_excluded": True,
        "corpus_manifest_sha256": _sha256(args.corpus_manifest),
        "corpus_manifest": str(args.corpus_manifest.resolve()),
        "corpus_artifacts": {
            "dataset_sha256": artifacts.get("dataset_sha256"),
            "contexts_sha256": artifacts.get("contexts_sha256"),
            "sft_train_sha256": artifacts.get("sft_train_sha256"),
            "sft_dev_sha256": artifacts.get("sft_dev_sha256"),
        },
        "git": git,
        "memory": memory,
        "gpu": gpu,
        "loaded_ollama_models": loaded_models,
        "runtime_processes": runtime_processes,
        "resource_requirements": {
            "gpu_total_mib": MIN_GPU_TOTAL_MIB,
            "gpu_free_mib": MIN_GPU_FREE_MIB,
            "memory_available_gib": MIN_MEMORY_AVAILABLE_GIB,
            "swap_free_gib": MIN_SWAP_FREE_GIB,
        },
        "resource_failures": resource_failures,
        "resource_ready": not resource_failures,
    }


def _format_dataset(dataset: Any, tokenizer: Any) -> Any:
    def format_batch(batch: dict[str, Any]) -> dict[str, list[str]]:
        texts = [
            tokenizer.apply_chat_template(
                messages,
                tokenize=False,
                add_generation_prompt=False,
                enable_thinking=False,
            )
            for messages in batch["messages"]
        ]
        return {"text": texts}

    return dataset.map(format_batch, batched=True, desc="Formatting semantic SFT")


def _sft_config(SFTConfig: Any, args: argparse.Namespace, bf16: bool) -> Any:
    parameters = inspect.signature(SFTConfig).parameters
    kwargs: dict[str, Any] = {
        "output_dir": str(args.output / "checkpoints"),
        "per_device_train_batch_size": args.batch_size,
        "per_device_eval_batch_size": args.eval_batch_size,
        "gradient_accumulation_steps": args.gradient_accumulation,
        "num_train_epochs": args.epochs,
        "learning_rate": args.learning_rate,
        "warmup_ratio": 0.05,
        "logging_steps": args.logging_steps,
        "eval_steps": args.eval_steps,
        "save_strategy": "steps",
        "save_steps": args.save_steps,
        "save_total_limit": 2,
        "optim": "adamw_8bit",
        "weight_decay": 0.01,
        "max_grad_norm": 1.0,
        "lr_scheduler_type": "cosine",
        "seed": args.seed,
        "bf16": bf16,
        "fp16": not bf16,
        "report_to": "none",
        "packing": False,
    }
    optional_kwargs = {
        "data_seed": args.seed,
        "logging_first_step": True,
        "load_best_model_at_end": True,
        "metric_for_best_model": "eval_loss",
        "greater_is_better": False,
        "dataloader_num_workers": args.dataloader_workers,
        "dataloader_persistent_workers": args.dataloader_workers > 0,
        "dataloader_prefetch_factor": 2 if args.dataloader_workers > 0 else None,
        "dataset_num_proc": args.dataset_num_proc,
        "tf32": True,
        "torch_compile": False,
    }
    for name, value in optional_kwargs.items():
        if name in parameters:
            kwargs[name] = value
    if "eval_strategy" in parameters:
        kwargs["eval_strategy"] = "steps"
    elif "evaluation_strategy" in parameters:
        kwargs["evaluation_strategy"] = "steps"
    else:  # pragma: no cover - guarded against the installed TRL version
        raise TrainingInputError("SFTConfig does not expose an evaluation strategy")
    if "dataset_text_field" in parameters:
        kwargs["dataset_text_field"] = "text"
    if "max_length" in parameters:
        kwargs["max_length"] = args.max_seq_length
    elif "max_seq_length" in parameters:
        kwargs["max_seq_length"] = args.max_seq_length
    if args.max_steps > 0:
        kwargs["max_steps"] = args.max_steps
        kwargs.pop("num_train_epochs", None)
    return SFTConfig(**kwargs)


def _latest_eval_at_current_step(trainer: Any) -> dict[str, Any] | None:
    """Reuse an evaluation already run at the final training step."""

    current_step = int(getattr(trainer.state, "global_step", -1))
    history = getattr(trainer.state, "log_history", [])
    for entry in reversed(history if isinstance(history, list) else []):
        if not isinstance(entry, dict) or "eval_loss" not in entry:
            continue
        try:
            entry_step = int(entry.get("step", -2))
        except (TypeError, ValueError):
            continue
        if entry_step == current_step:
            return {
                key: value for key, value in entry.items() if key.startswith("eval_")
            }
    return None


def _training_hyperparameters(args: argparse.Namespace) -> dict[str, Any]:
    return {
        "max_seq_length": args.max_seq_length,
        "lora_rank": args.lora_rank,
        "batch_size": args.batch_size,
        "eval_batch_size": args.eval_batch_size,
        "gradient_accumulation": args.gradient_accumulation,
        "dataloader_workers": args.dataloader_workers,
        "dataset_num_proc": args.dataset_num_proc,
        "epochs": args.epochs,
        "max_steps": args.max_steps,
        "learning_rate": args.learning_rate,
        "seed": args.seed,
        "early_stopping_patience": args.early_stopping_patience,
        "early_stopping_threshold": args.early_stopping_threshold,
        "logging_steps": args.logging_steps,
        "eval_steps": args.eval_steps,
        "save_steps": args.save_steps,
        "export_gguf": args.export_gguf,
        "quantization": args.quantization,
    }


def _build_run_contract(
    args: argparse.Namespace, preflight_report: dict[str, Any]
) -> dict[str, Any]:
    return {
        "schema": RUN_CONTRACT_SCHEMA,
        "base_model": args.model,
        "output": str(args.output.expanduser().resolve()),
        "inputs": {
            "train": str(args.train.expanduser().resolve()),
            "train_sha256": preflight_report["train_sha256"],
            "dev": str(args.dev.expanduser().resolve()),
            "dev_sha256": preflight_report["dev_sha256"],
            "corpus_manifest": str(args.corpus_manifest.expanduser().resolve()),
            "corpus_manifest_sha256": preflight_report["corpus_manifest_sha256"],
            "holdout_excluded": preflight_report["holdout_excluded"],
        },
        "git": preflight_report["git"],
        "hyperparameters": _training_hyperparameters(args),
    }


def _resolve_resume_checkpoint(args: argparse.Namespace) -> Path | None:
    raw = getattr(args, "resume_from_checkpoint", None)
    if raw is None:
        return None
    if getattr(args, "overwrite", False):
        raise TrainingInputError(
            "--resume-from-checkpoint cannot be combined with --overwrite"
        )
    output = args.output.expanduser().resolve()
    checkpoint = Path(raw).expanduser().resolve()
    checkpoints_root = output / "checkpoints"
    if not checkpoint.is_dir():
        raise TrainingInputError(f"resume checkpoint not found: {checkpoint}")
    if not checkpoint.is_relative_to(checkpoints_root):
        raise TrainingInputError("resume checkpoint must belong to output/checkpoints")
    if not re.fullmatch(r"checkpoint-[1-9][0-9]*", checkpoint.name):
        raise TrainingInputError(f"invalid resume checkpoint name: {checkpoint.name}")
    if not (checkpoint / "trainer_state.json").is_file():
        raise TrainingInputError("resume checkpoint has no trainer_state.json")
    return checkpoint


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, path)


def _locate_gguf_export(requested_dir: Path) -> tuple[Path, list[Path]]:
    """Return the concrete GGUF directory produced by the installed exporter.

    Unsloth versions used by this project may write to the requested directory
    or append ``_gguf`` to it while converting the intermediate BF16 model.
    Both paths are deterministic children of the training output; accepting
    only those preserves a narrow artifact boundary without hiding an export
    failure elsewhere in the workspace.
    """

    for candidate in (
        requested_dir,
        requested_dir.with_name(f"{requested_dir.name}_gguf"),
    ):
        files = sorted(candidate.rglob("*.gguf")) if candidate.is_dir() else []
        if files:
            return candidate, files
    raise TrainingInputError("GGUF export completed without a .gguf artifact")


def _prepare_training_output(
    args: argparse.Namespace, preflight_report: dict[str, Any]
) -> tuple[Path | None, Path]:
    output = args.output.expanduser().resolve()
    args.output = output
    expected_contract = _build_run_contract(args, preflight_report)
    contract_path = output / RUN_CONTRACT_FILENAME
    resume_checkpoint = _resolve_resume_checkpoint(args)

    if resume_checkpoint is not None:
        if not contract_path.is_file():
            raise TrainingInputError(
                "resume requires the original training_run_contract.json; "
                "legacy checkpoints remain evidence only"
            )
        try:
            existing_contract = json.loads(contract_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise TrainingInputError("cannot read training run contract") from exc
        if existing_contract != expected_contract:
            raise TrainingInputError(
                "resume contract mismatch: corpus, commit, model or hyperparameters changed"
            )
        return resume_checkpoint, contract_path

    if output.exists():
        if not args.overwrite:
            raise TrainingInputError(f"output already exists: {output}")
        shutil.rmtree(output)
    output.mkdir(parents=True, exist_ok=True)
    _write_json_atomic(contract_path, expected_contract)
    return None, contract_path


def train(args: argparse.Namespace, preflight_report: dict[str, Any]) -> dict[str, Any]:
    if not preflight_report["resource_ready"]:
        raise TrainingInputError(
            "training gate is not clean: "
            + ",".join(preflight_report.get("resource_failures") or ["unknown"])
        )
    resume_checkpoint, run_contract_path = _prepare_training_output(
        args, preflight_report
    )
    resume_evidence = None
    if resume_checkpoint is not None:
        trainer_state = json.loads(
            (resume_checkpoint / "trainer_state.json").read_text(encoding="utf-8")
        )
        resume_evidence = {
            "path": str(resume_checkpoint),
            "tree_sha256": _tree_sha256(resume_checkpoint),
            "global_step": int(trainer_state.get("global_step", 0)),
        }

    os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
    os.environ.setdefault("WANDB_DISABLED", "true")
    os.environ.setdefault("TRANSFORMERS_VERBOSITY", "error")
    compile_cache = REPO_ROOT / "var" / "semantic" / "unsloth_compiled_cache"
    compile_cache.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("UNSLOTH_COMPILE_LOCATION", str(compile_cache))
    started = time.perf_counter()
    # Unsloth must patch Transformers and TRL before either package is imported.
    import unsloth
    import torch
    import transformers
    import trl
    from datasets import load_dataset
    from transformers import EarlyStoppingCallback
    from trl import SFTConfig, SFTTrainer
    from unsloth import FastLanguageModel, is_bfloat16_supported
    from unsloth.chat_templates import train_on_responses_only

    warnings.filterwarnings(
        "ignore",
        category=FutureWarning,
        module=r"transformers\.modeling_attn_mask_utils",
    )

    model, tokenizer = FastLanguageModel.from_pretrained(
        model_name=args.model,
        max_seq_length=args.max_seq_length,
        load_in_4bit=True,
        load_in_8bit=False,
        full_finetuning=False,
    )
    model = FastLanguageModel.get_peft_model(
        model,
        r=args.lora_rank,
        target_modules=[
            "q_proj",
            "k_proj",
            "v_proj",
            "o_proj",
            "gate_proj",
            "up_proj",
            "down_proj",
        ],
        lora_alpha=args.lora_rank,
        lora_dropout=0,
        bias="none",
        use_gradient_checkpointing="unsloth",
        random_state=args.seed,
        use_rslora=True,
        loftq_config=None,
    )

    train_dataset = _format_dataset(
        load_dataset("json", data_files=str(args.train), split="train"), tokenizer
    )
    dev_dataset = _format_dataset(
        load_dataset("json", data_files=str(args.dev), split="train"), tokenizer
    )
    token_lengths = [
        len(tokenizer(text, add_special_tokens=False)["input_ids"])
        for text in [*train_dataset["text"], *dev_dataset["text"]]
    ]
    if max(token_lengths) > args.max_seq_length:
        raise TrainingInputError(
            f"formatted example exceeds max sequence length: {max(token_lengths)}"
        )

    trainer_kwargs: dict[str, Any] = {
        "model": model,
        "train_dataset": train_dataset,
        "eval_dataset": dev_dataset,
        "args": _sft_config(SFTConfig, args, is_bfloat16_supported()),
    }
    trainer_parameters = inspect.signature(SFTTrainer).parameters
    if "callbacks" in trainer_parameters and args.early_stopping_patience > 0:
        trainer_kwargs["callbacks"] = [
            EarlyStoppingCallback(
                early_stopping_patience=args.early_stopping_patience,
                early_stopping_threshold=args.early_stopping_threshold,
            )
        ]
    if "processing_class" in trainer_parameters:
        trainer_kwargs["processing_class"] = tokenizer
    else:
        trainer_kwargs["tokenizer"] = tokenizer
    trainer = SFTTrainer(**trainer_kwargs)
    trainer = train_on_responses_only(
        trainer,
        instruction_part="<|im_start|>user\n",
        response_part="<|im_start|>assistant\n",
    )
    train_kwargs: dict[str, Any] = {}
    if resume_checkpoint is not None:
        train_kwargs["resume_from_checkpoint"] = str(resume_checkpoint)
    if torch.cuda.is_available():
        torch.cuda.reset_peak_memory_stats()
    stats = trainer.train(**train_kwargs)
    eval_metrics = _latest_eval_at_current_step(trainer) or trainer.evaluate()
    gpu_memory = None
    if torch.cuda.is_available():
        gpu_memory = {
            "peak_allocated_mib": round(torch.cuda.max_memory_allocated() / 1024**2, 3),
            "peak_reserved_mib": round(torch.cuda.max_memory_reserved() / 1024**2, 3),
            "device_total_mib": round(
                torch.cuda.get_device_properties(0).total_memory / 1024**2, 3
            ),
        }

    adapter_dir = args.output / "adapter"
    model.save_pretrained(adapter_dir)
    tokenizer.save_pretrained(adapter_dir)
    gguf_dir: Path | None = None
    gguf_files: list[Path] = []
    if args.export_gguf:
        requested_gguf_dir = args.output / "gguf"
        export_kwargs: dict[str, Any] = {
            "quantization_method": args.quantization,
        }
        export_parameters = inspect.signature(model.save_pretrained_gguf).parameters
        if "maximum_memory_usage" in export_parameters:
            export_kwargs["maximum_memory_usage"] = 0.5
        model.save_pretrained_gguf(str(requested_gguf_dir), tokenizer, **export_kwargs)
        gguf_dir, gguf_files = _locate_gguf_export(requested_gguf_dir)

    ending_git = _git_snapshot()
    source_drift = ending_git != preflight_report["git"]
    manifest = {
        "schema": TRAINING_SCHEMA,
        "ok": not source_drift,
        "base_model": args.model,
        "output": str(args.output.resolve()),
        "adapter": str(adapter_dir.resolve()),
        "adapter_sha256": _tree_sha256(adapter_dir),
        "gguf": str(gguf_dir.resolve()) if gguf_dir else None,
        "gguf_files": [
            {
                "path": str(path.resolve()),
                "sha256": _sha256(path),
                "size_bytes": path.stat().st_size,
            }
            for path in gguf_files
        ],
        "hyperparameters": _training_hyperparameters(args),
        "token_lengths": {
            "max": max(token_lengths),
            "mean": round(sum(token_lengths) / len(token_lengths), 3),
        },
        "train_metrics": stats.metrics,
        "eval_metrics": eval_metrics,
        "gpu_memory": gpu_memory,
        "duration_seconds": round(time.perf_counter() - started, 3),
        "versions": {
            "python": platform.python_version(),
            "torch": torch.__version__,
            "transformers": transformers.__version__,
            "trl": trl.__version__,
            "unsloth": getattr(unsloth, "__version__", "unknown"),
        },
        "compile_cache": str(compile_cache.resolve()),
        "run_contract": str(run_contract_path),
        "run_contract_sha256": _sha256(run_contract_path),
        "resumed": resume_checkpoint is not None,
        "resume_checkpoint": resume_evidence,
        "preflight": preflight_report,
        "ending_git": ending_git,
        "source_drift": source_drift,
    }
    (args.output / "training_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return manifest


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Afina Qwen3 1.7B para semantic frames sin usar el holdout."
    )
    parser.add_argument("--train", type=Path, default=DEFAULT_TRAIN)
    parser.add_argument("--dev", type=Path, default=DEFAULT_DEV)
    parser.add_argument("--corpus-manifest", type=Path, default=DEFAULT_CORPUS_MANIFEST)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--max-seq-length", type=int, default=2048)
    parser.add_argument("--lora-rank", type=int, default=16)
    parser.add_argument("--batch-size", type=int, default=1)
    parser.add_argument("--eval-batch-size", type=int, default=1)
    parser.add_argument("--gradient-accumulation", type=int, default=8)
    parser.add_argument("--dataloader-workers", type=int, default=0)
    parser.add_argument("--dataset-num-proc", type=int, default=1)
    parser.add_argument("--epochs", type=float, default=3.0)
    parser.add_argument("--max-steps", type=int, default=-1)
    parser.add_argument("--learning-rate", type=float, default=1e-4)
    parser.add_argument("--seed", type=int, default=20260710)
    parser.add_argument("--early-stopping-patience", type=int, default=3)
    parser.add_argument("--early-stopping-threshold", type=float, default=0.0005)
    parser.add_argument("--logging-steps", type=int, default=5)
    parser.add_argument("--eval-steps", type=int, default=25)
    parser.add_argument("--save-steps", type=int, default=50)
    parser.add_argument("--quantization", default="q4_k_m")
    parser.add_argument(
        "--export-gguf", action=argparse.BooleanOptionalAction, default=True
    )
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--resume-from-checkpoint", type=Path)
    parser.add_argument("--dry-run", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        report = preflight(args)
        if args.dry_run:
            result = dict(report)
            resume_checkpoint = getattr(args, "resume_from_checkpoint", None)
            if resume_checkpoint is not None:
                checkpoint, contract_path = _prepare_training_output(args, report)
                result["resume_validation"] = {
                    "ok": True,
                    "checkpoint": str(checkpoint),
                    "run_contract": str(contract_path),
                }
            else:
                result["resume_validation"] = {
                    "ok": True,
                    "checkpoint": None,
                    "run_contract": None,
                }
        else:
            result = train(args, report)
    except (TrainingInputError, OSError, json.JSONDecodeError) as exc:
        print(json.dumps({"schema": TRAINING_SCHEMA, "ok": False, "error": str(exc)}))
        return 2
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0 if result.get("ok", True) else 1


if __name__ == "__main__":
    raise SystemExit(main())
