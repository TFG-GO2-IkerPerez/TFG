from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import pytest

from tools.train_semantic_interpreter_lora import (
    TrainingInputError,
    _build_run_contract,
    _latest_eval_at_current_step,
    _locate_gguf_export,
    _prepare_training_output,
    _sft_config,
    _validate_rows,
    preflight,
)


def _row(case_id: str, split: str = "train") -> dict[str, object]:
    return {
        "messages": [
            {"role": "system", "content": "contract"},
            {"role": "user", "content": "command"},
            {
                "role": "assistant",
                "content": json.dumps(
                    {
                        "intent": "unknown_intent",
                        "requested_action": "clarify",
                    }
                ),
            },
        ],
        "metadata": {"id": case_id, "split": split},
    }


def _write_jsonl(path: Path, rows: list[dict[str, object]]) -> None:
    path.write_text(
        "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows),
        encoding="utf-8",
    )


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _args(tmp_path: Path) -> argparse.Namespace:
    train = tmp_path / "train.jsonl"
    dev = tmp_path / "dev.jsonl"
    manifest = tmp_path / "manifest.json"
    source = tmp_path / "source.py"
    source.write_text("SOURCE_VERSION = 1\n", encoding="utf-8")
    _write_jsonl(train, [_row("train-1")])
    _write_jsonl(dev, [_row("dev-1", "dev")])
    manifest.write_text(
        json.dumps(
            {
                "artifacts": {
                    "sft_train_sha256": _sha256(train),
                    "sft_dev_sha256": _sha256(dev),
                },
                "sources": {"code": [{"path": str(source), "sha256": _sha256(source)}]},
                "test_exported_to_sft": False,
            }
        ),
        encoding="utf-8",
    )
    return argparse.Namespace(
        train=train,
        dev=dev,
        corpus_manifest=manifest,
        model="test/model",
        output=tmp_path / "output",
        max_seq_length=2048,
        lora_rank=16,
        batch_size=1,
        eval_batch_size=1,
        gradient_accumulation=8,
        dataloader_workers=0,
        dataset_num_proc=1,
        learning_rate=1e-4,
        epochs=3.0,
        max_steps=-1,
        seed=20260710,
        early_stopping_patience=3,
        early_stopping_threshold=0.0005,
        logging_steps=5,
        eval_steps=25,
        save_steps=50,
        quantization="q4_k_m",
        export_gguf=True,
        overwrite=False,
        resume_from_checkpoint=None,
    )


def _run_preflight(args: argparse.Namespace) -> dict[str, object]:
    return {
        "train_sha256": _sha256(args.train),
        "dev_sha256": _sha256(args.dev),
        "corpus_manifest_sha256": _sha256(args.corpus_manifest),
        "holdout_excluded": True,
        "git": {"commit": "abc", "dirty": False},
    }


def test_training_rows_reject_holdout_and_actuating_outputs() -> None:
    with pytest.raises(TrainingInputError, match="not isolated"):
        _validate_rows([_row("test-1", "test")], "train")

    row = _row("unsafe")
    row["messages"][-1]["content"] = json.dumps(
        {"intent": "navigate", "requested_action": "cmd_vel"}
    )
    with pytest.raises(TrainingInputError, match="actuating"):
        _validate_rows([row], "train")


def test_preflight_proves_hashes_holdout_exclusion_and_clean_resources(
    tmp_path: Path, monkeypatch
) -> None:
    args = _args(tmp_path)
    monkeypatch.setattr(
        "tools.train_semantic_interpreter_lora._gpu_snapshot",
        lambda: {
            "name": "test-gpu",
            "memory_total_mib": 8192,
            "memory_used_mib": 512,
            "memory_free_mib": 7680,
            "compute_capability": "8.9",
        },
    )
    monkeypatch.setattr(
        "tools.train_semantic_interpreter_lora._memory_snapshot",
        lambda: {"available_gib": 5.0, "swap_total_gib": 0.0, "swap_free_gib": 0.0},
    )
    monkeypatch.setattr(
        "tools.train_semantic_interpreter_lora._ollama_models_loaded", list
    )
    monkeypatch.setattr(
        "tools.train_semantic_interpreter_lora._runtime_processes", list
    )
    monkeypatch.setattr(
        "tools.train_semantic_interpreter_lora._git_snapshot",
        lambda: {"commit": "abc", "dirty": False},
    )

    report = preflight(args)

    assert report["resource_ready"] is True
    assert report["ok"] is True
    assert report["resource_failures"] == []
    assert report["resource_requirements"]["gpu_free_mib"] == 6800
    assert report["holdout_excluded"] is True
    assert report["train_cases"] == 1
    assert report["dev_cases"] == 1
    assert report["corpus_manifest"] == str(args.corpus_manifest.resolve())
    assert report["corpus_artifacts"]["sft_train_sha256"] == _sha256(args.train)


def test_preflight_rejects_modified_corpus(tmp_path: Path, monkeypatch) -> None:
    args = _args(tmp_path)
    args.train.write_text(
        args.train.read_text(encoding="utf-8") + "\n", encoding="utf-8"
    )

    with pytest.raises(TrainingInputError, match="generated manifest"):
        preflight(args)


def test_preflight_reports_insufficient_vram_without_allocating_model(
    tmp_path: Path, monkeypatch
) -> None:
    args = _args(tmp_path)
    monkeypatch.setattr(
        "tools.train_semantic_interpreter_lora._gpu_snapshot",
        lambda: {
            "name": "test-gpu",
            "memory_total_mib": 8192,
            "memory_used_mib": 1393,
            "memory_free_mib": 6799,
            "compute_capability": "8.9",
        },
    )
    monkeypatch.setattr(
        "tools.train_semantic_interpreter_lora._memory_snapshot",
        lambda: {
            "available_gib": 5.0,
            "swap_total_gib": 0.0,
            "swap_free_gib": 0.0,
        },
    )
    monkeypatch.setattr(
        "tools.train_semantic_interpreter_lora._ollama_models_loaded", list
    )
    monkeypatch.setattr(
        "tools.train_semantic_interpreter_lora._runtime_processes", list
    )
    monkeypatch.setattr(
        "tools.train_semantic_interpreter_lora._git_snapshot",
        lambda: {"commit": "abc", "dirty": False},
    )

    report = preflight(args)

    assert report["resource_ready"] is False
    assert report["ok"] is False
    assert report["resource_failures"] == ["gpu_free_below_6800_mib"]


def test_preflight_rejects_corpus_generated_by_changed_code(tmp_path: Path) -> None:
    args = _args(tmp_path)
    manifest = json.loads(args.corpus_manifest.read_text(encoding="utf-8"))
    source = Path(manifest["sources"]["code"][0]["path"])
    source.write_text("SOURCE_VERSION = 2\n", encoding="utf-8")

    with pytest.raises(TrainingInputError, match="corpus source changed"):
        preflight(args)


def test_gguf_locator_accepts_unsloth_sibling_export_directory(tmp_path: Path) -> None:
    requested = tmp_path / "gguf"
    sibling = tmp_path / "gguf_gguf"
    artifact = sibling / "candidate.Q4_K_M.gguf"
    artifact.parent.mkdir(parents=True)
    artifact.write_bytes(b"gguf")

    directory, files = _locate_gguf_export(requested)

    assert directory == sibling
    assert files == [artifact]


def test_gguf_locator_prefers_requested_directory_and_fails_closed(
    tmp_path: Path,
) -> None:
    requested = tmp_path / "gguf"
    expected = requested / "candidate.Q4_K_M.gguf"
    expected.parent.mkdir(parents=True)
    expected.write_bytes(b"gguf")
    (tmp_path / "gguf_gguf").mkdir()

    directory, files = _locate_gguf_export(requested)

    assert directory == requested
    assert files == [expected]
    expected.unlink()
    with pytest.raises(TrainingInputError, match="without a .gguf artifact"):
        _locate_gguf_export(requested)


def test_sft_config_adapts_to_installed_trl_signature() -> None:
    class FakeSFTConfig:
        def __init__(
            self,
            *,
            eval_strategy: str | None = None,
            max_length: int | None = None,
            dataset_text_field: str | None = None,
            dataloader_num_workers: int | None = None,
            dataloader_persistent_workers: bool | None = None,
            dataloader_prefetch_factor: int | None = None,
            dataset_num_proc: int | None = None,
            tf32: bool | None = None,
            **kwargs: object,
        ) -> None:
            self.values = {
                **kwargs,
                "eval_strategy": eval_strategy,
                "max_length": max_length,
                "dataset_text_field": dataset_text_field,
                "dataloader_num_workers": dataloader_num_workers,
                "dataloader_persistent_workers": dataloader_persistent_workers,
                "dataloader_prefetch_factor": dataloader_prefetch_factor,
                "dataset_num_proc": dataset_num_proc,
                "tf32": tf32,
            }

    args = argparse.Namespace(
        output=Path("/tmp/model"),
        batch_size=1,
        eval_batch_size=4,
        gradient_accumulation=8,
        dataloader_workers=2,
        dataset_num_proc=2,
        epochs=3.0,
        learning_rate=1e-4,
        seed=42,
        max_seq_length=2048,
        max_steps=-1,
        early_stopping_patience=3,
        early_stopping_threshold=0.0005,
        logging_steps=5,
        eval_steps=25,
        save_steps=50,
    )

    config = _sft_config(FakeSFTConfig, args, bf16=True)

    assert config.values["eval_strategy"] == "steps"
    assert config.values["max_length"] == 2048
    assert config.values["dataset_text_field"] == "text"
    assert config.values["bf16"] is True
    assert config.values["max_grad_norm"] == 1.0
    assert config.values["per_device_eval_batch_size"] == 4
    assert config.values["dataloader_num_workers"] == 2
    assert config.values["dataloader_persistent_workers"] is True
    assert config.values["dataloader_prefetch_factor"] == 2
    assert config.values["dataset_num_proc"] == 2
    assert config.values["tf32"] is True


def test_training_imports_unsloth_before_transformers_and_uses_ignored_cache() -> None:
    source = (
        Path(__file__).resolve().parents[1]
        / "tools"
        / "train_semantic_interpreter_lora.py"
    ).read_text(encoding="utf-8")

    assert source.index("    import unsloth") < source.index("    import transformers")
    assert 'os.environ.setdefault("UNSLOTH_COMPILE_LOCATION"' in source
    assert 'REPO_ROOT / "var" / "semantic" / "unsloth_compiled_cache"' in source

    gitignore = (Path(__file__).resolve().parents[1] / ".gitignore").read_text(
        encoding="utf-8"
    )
    assert "var/models/*" in gitignore


def test_final_evaluation_is_reused_only_for_the_same_training_step() -> None:
    trainer = type(
        "Trainer",
        (),
        {
            "state": type(
                "State",
                (),
                {
                    "global_step": 25,
                    "log_history": [
                        {"eval_loss": 1.5, "step": 20},
                        {"eval_loss": 1.2, "eval_runtime": 3.0, "step": 25},
                    ],
                },
            )()
        },
    )()

    assert _latest_eval_at_current_step(trainer) == {
        "eval_loss": 1.2,
        "eval_runtime": 3.0,
    }
    trainer.state.global_step = 26
    assert _latest_eval_at_current_step(trainer) is None


def test_training_run_contract_allows_only_an_exact_checkpoint_resume(
    tmp_path: Path,
) -> None:
    args = _args(tmp_path)
    report = _run_preflight(args)

    resume, contract_path = _prepare_training_output(args, report)

    assert resume is None
    assert json.loads(contract_path.read_text(encoding="utf-8")) == _build_run_contract(
        args, report
    )
    checkpoint = args.output / "checkpoints" / "checkpoint-50"
    checkpoint.mkdir(parents=True)
    (checkpoint / "trainer_state.json").write_text(
        json.dumps({"global_step": 50}), encoding="utf-8"
    )
    args.resume_from_checkpoint = checkpoint

    resumed, reused_contract = _prepare_training_output(args, report)

    assert resumed == checkpoint.resolve()
    assert reused_contract == contract_path


def test_resume_rejects_contract_drift_and_legacy_checkpoints(tmp_path: Path) -> None:
    args = _args(tmp_path)
    report = _run_preflight(args)
    _prepare_training_output(args, report)
    checkpoint = args.output / "checkpoints" / "checkpoint-25"
    checkpoint.mkdir(parents=True)
    (checkpoint / "trainer_state.json").write_text(
        json.dumps({"global_step": 25}), encoding="utf-8"
    )
    args.resume_from_checkpoint = checkpoint
    args.learning_rate = 5e-5

    with pytest.raises(TrainingInputError, match="contract mismatch"):
        _prepare_training_output(args, report)

    legacy_root = tmp_path / "legacy"
    legacy_root.mkdir()
    legacy = _args(legacy_root)
    legacy_checkpoint = legacy.output / "checkpoints" / "checkpoint-10"
    legacy_checkpoint.mkdir(parents=True)
    (legacy_checkpoint / "trainer_state.json").write_text(
        json.dumps({"global_step": 10}), encoding="utf-8"
    )
    legacy.resume_from_checkpoint = legacy_checkpoint
    with pytest.raises(TrainingInputError, match="legacy checkpoints"):
        _prepare_training_output(legacy, _run_preflight(legacy))


def test_resume_rejects_checkpoint_outside_declared_output(tmp_path: Path) -> None:
    args = _args(tmp_path)
    checkpoint = tmp_path / "foreign" / "checkpoint-50"
    checkpoint.mkdir(parents=True)
    (checkpoint / "trainer_state.json").write_text("{}", encoding="utf-8")
    args.resume_from_checkpoint = checkpoint

    with pytest.raises(TrainingInputError, match="must belong"):
        _prepare_training_output(args, _run_preflight(args))
