from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
from pathlib import Path

import pytest

from tools import run_semantic_training_campaign as campaign_module
from tools.run_semantic_training_campaign import (
    CampaignError,
    PROFILES,
    _assert_plan_can_execute,
    _corpus_inputs,
    _matrix_command,
    build_plan,
    expand_profiles,
    latest_checkpoint,
    select_gguf,
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _corpus(tmp_path: Path) -> Path:
    root = tmp_path / "corpus"
    root.mkdir(parents=True, exist_ok=True)
    artifacts: dict[str, object] = {}
    for key, filename, content in (
        ("dataset", "eval.jsonl", '{"id":"dev-case","split":"dev"}\n'),
        ("contexts", "contexts.json", '{"contexts":{}}\n'),
        ("sft_train", "sft_train.jsonl", '{"messages":[]}\n'),
        ("sft_dev", "sft_dev.jsonl", '{"messages":[]}\n'),
    ):
        path = root / filename
        path.write_text(content, encoding="utf-8")
        artifacts[key] = str(path)
        artifacts[f"{key}_sha256"] = _sha256(path)
    manifest = root / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "schema": "tfg.semantic-interpreter.generated-corpus.v3",
                "artifacts": artifacts,
            }
        ),
        encoding="utf-8",
    )
    return manifest


def _args(tmp_path: Path, **overrides: object) -> argparse.Namespace:
    values: dict[str, object] = {
        "campaign": "unit-campaign",
        "profile": ["all"],
        "output_root": tmp_path / "models",
        "state_root": tmp_path / "state",
        "corpus_manifest": _corpus(tmp_path),
        "repetitions": 2,
        "timeout_seconds": 8.0,
        "max_p95_ms": 4000.0,
        "resume": True,
        "execute": False,
    }
    values.update(overrides)
    return argparse.Namespace(**values)


def test_campaign_profiles_are_deliberate_and_expand_in_stable_order() -> None:
    profiles = expand_profiles(["all"])

    assert [profile.name for profile in profiles] == [
        "balanced",
        "capacity",
        "conservative",
        "final",
    ]
    assert PROFILES["balanced"].lora_rank == 16
    assert PROFILES["capacity"].lora_rank == 32
    assert PROFILES["conservative"].learning_rate < PROFILES["balanced"].learning_rate
    assert PROFILES["final"].batch_size == 2
    assert PROFILES["final"].eval_batch_size == 1
    assert PROFILES["final"].batch_size * PROFILES["final"].gradient_accumulation == 8
    assert PROFILES["final"].max_seq_length == 1536
    assert PROFILES["final"].seed == 20260712
    with pytest.raises(CampaignError, match="cannot be combined"):
        expand_profiles(["all", "balanced"])


def test_latest_checkpoint_uses_numeric_step_and_requires_trainer_state(
    tmp_path: Path,
) -> None:
    checkpoints = tmp_path / "checkpoints"
    for name in ("checkpoint-9", "checkpoint-100", "checkpoint-invalid"):
        path = checkpoints / name
        path.mkdir(parents=True)
        if name != "checkpoint-invalid":
            (path / "trainer_state.json").write_text("{}", encoding="utf-8")
    (checkpoints / "checkpoint-200").mkdir()

    assert latest_checkpoint(tmp_path) == (checkpoints / "checkpoint-100").resolve()


def test_dry_run_plan_is_dev_only_non_actuating_and_resumable(tmp_path: Path) -> None:
    plan = build_plan(_args(tmp_path))

    assert plan["dry_run"] is True
    assert plan["holdout_allowed"] is False
    assert [item["state"] for item in plan["profiles"]] == [
        "new",
        "new",
        "new",
        "new",
    ]
    commands = [item["training_command"] for item in plan["profiles"]]
    assert all("--resume-from-checkpoint" not in command for command in commands)
    assert all("--overwrite" not in command for command in commands)
    assert all("test" not in command for command in commands)
    assert all("--train" in command for command in commands)
    assert all("--dev" in command for command in commands)
    assert all("--corpus-manifest" in command for command in commands)


def test_campaign_rejects_changed_versioned_corpus_artifact(tmp_path: Path) -> None:
    args = _args(tmp_path, profile=["final"])
    manifest = json.loads(args.corpus_manifest.read_text(encoding="utf-8"))
    dataset = Path(manifest["artifacts"]["dataset"])
    dataset.write_text("changed\n", encoding="utf-8")

    with pytest.raises(CampaignError, match="artifact is missing or changed: dataset"):
        build_plan(args)


def test_matrix_command_can_only_target_dev_without_download_or_holdout(
    tmp_path: Path,
) -> None:
    command = _matrix_command(
        models=["candidate-a", "candidate-b"],
        output=tmp_path / "matrix.json",
        repetitions=2,
        timeout=8.0,
        max_p95=4000.0,
        corpus_inputs=_corpus_inputs(_corpus(tmp_path)),
    )

    assert command.count("--model") == 2
    assert command[command.index("--split") + 1] == "dev"
    assert "--allow-holdout" not in command
    assert "--pull-missing" not in command
    assert command[command.index("--dataset") + 1].endswith("eval.jsonl")
    assert command[command.index("--contexts") + 1].endswith("contexts.json")


def test_select_gguf_requires_one_hash_verified_quantization(tmp_path: Path) -> None:
    gguf = tmp_path / "semantic.Q4_K_M.gguf"
    gguf.write_bytes(b"trained-model")
    digest = hashlib.sha256(gguf.read_bytes()).hexdigest()
    manifest = {
        "gguf_files": [{"path": str(gguf), "sha256": digest}],
    }

    assert select_gguf(manifest, "q4_k_m") == gguf.resolve()

    manifest["gguf_files"][0]["sha256"] = "0" * 64
    with pytest.raises(CampaignError, match="hash changed"):
        select_gguf(manifest, "q4_k_m")


def test_execute_plan_requires_resume_for_existing_uncheckpointed_output(
    tmp_path: Path,
) -> None:
    args = _args(tmp_path, profile=["balanced"], resume=False)
    output = Path(args.output_root) / args.campaign / "balanced"
    output.mkdir(parents=True)
    plan = build_plan(args)

    assert plan["profiles"][0]["state"] == "restartable_without_checkpoint"
    with pytest.raises(CampaignError, match="interrupted output"):
        _assert_plan_can_execute(plan)


def test_persistent_supervisor_uses_system_service_without_user_linger(
    tmp_path: Path,
) -> None:
    root = Path(__file__).resolve().parents[1]
    source = (root / "scripts" / "semantic_training_campaign.sh").read_text(
        encoding="utf-8"
    )
    unit_template = root / "systemd" / "tfg-semantic-campaign@.service"
    unit = unit_template.read_text(encoding="utf-8")

    release_unit = (root / "systemd" / "tfg-semantic-release@.service").read_text(
        encoding="utf-8"
    )
    ollama_dropin = (root / "systemd" / "ollama-tfg-semantic.conf").read_text(
        encoding="utf-8"
    )
    guard = (root / "tools" / "run_semantic_campaign_guard.py").read_text(
        encoding="utf-8"
    )

    portable_root = tmp_path / "portable checkout"
    portable_root.mkdir()
    rendered_unit = tmp_path / unit_template.name
    renderer = root / "scripts" / "lib" / "systemd_unit_renderer.sh"
    render_command = [
        "bash",
        "-c",
        'source "$1"; tfg_render_systemd_unit "$2" "$3" "$4"',
        "bash",
        str(renderer),
    ]
    render = subprocess.run(
        [*render_command, str(unit_template), str(rendered_unit), str(portable_root)],
        cwd=root,
        env={**os.environ, "TFG_SYSTEMD_SERVICE_USER": "root"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert render.returncode == 0, render.stderr
    materialized = rendered_unit.read_text(encoding="utf-8")
    escaped_root = str(portable_root).replace(" ", r"\x20")
    assert "User=root" in materialized
    assert f"WorkingDirectory={escaped_root}" in materialized
    assert f'Environment="TFG_REPO_ROOT={escaped_root}"' in materialized
    assert "__TFG_" not in materialized

    unsafe_root = tmp_path / "unsafe%checkout"
    unsafe_root.mkdir()
    unsafe_output = tmp_path / "unsafe.service"
    rejected = subprocess.run(
        [*render_command, str(unit_template), str(unsafe_output), str(unsafe_root)],
        cwd=root,
        env={**os.environ, "TFG_SYSTEMD_SERVICE_USER": "root"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert rejected.returncode == 2
    assert "unsafe repository root" in rejected.stderr
    assert not unsafe_output.exists()

    assert 'profile="${TFG_SEMANTIC_PROFILE:-final}"' in unit
    assert '--profile "$profile"' in unit
    assert (
        "EnvironmentFile=-__TFG_REPO_ROOT__/var/semantic/campaigns/" "%i/campaign.env"
    ) in unit
    assert '"--execute"' in guard
    assert '"--resume"' in guard
    assert "--allow-holdout" not in source
    assert "systemctl --user" not in source
    assert "enable-linger" not in source
    assert "loginctl" not in source
    assert 'sudo systemctl reset-failed "${unit}" 2>/dev/null || true' in source
    assert "tmux" not in source
    assert "checkpoints)" in source
    assert "retry-dev)" in source
    assert "retry_semantic_dev_evaluation.py" in source
    assert 'systemctl stop "${release_unit}" "${unit}"' in source
    assert 'profile="${TFG_SEMANTIC_PROFILE:-final}"' in source
    assert "TFG_SEMANTIC_CORPUS_MANIFEST" in source
    assert "semantic corpus manifest not found" in source
    assert "bash curl install jq sudo systemd-analyze timeout" in source
    assert "campaign profile is immutable after creation" in source
    assert "best_eval_loss" in source
    assert "trainer_state.json" in source
    assert "Restart=on-failure" in unit
    assert "RestartPreventExitStatus=2 130" in unit
    assert "KillMode=control-group" in unit
    assert "KillSignal=SIGINT" in unit
    assert "TimeoutStopSec=150s" in unit
    assert "tools/run_semantic_campaign_guard.py" in unit
    assert "app-org.gnome.Terminal" not in unit
    for portable_unit in (unit, release_unit):
        assert "User=__TFG_SERVICE_USER__" in portable_unit
        assert "Group=__TFG_SERVICE_GROUP__" in portable_unit
        assert "WorkingDirectory=__TFG_REPO_ROOT__" in portable_unit
        assert 'Environment="HOME=__TFG_SERVICE_HOME__"' in portable_unit
        assert "/home/tfgold" not in portable_unit
    assert 'source "$repo_root/scripts/lib/systemd_unit_renderer.sh"' in source
    assert 'unit_dir="$(tfg_systemd_unit_dir)"' in source
    assert "tfg_install_systemd_unit_template" in source
    assert "install)" in source
    assert "WantedBy=multi-user.target" in unit
    assert "WantedBy=multi-user.target" in release_unit
    assert "After=network-online.target ollama.service" in unit
    assert "ollama.service" in release_unit
    assert 'Environment="LLAMA_ARG_CACHE_RAM=512"' in ollama_dropin
    assert 'Environment="OLLAMA_MAX_LOADED_MODELS=1"' in ollama_dropin
    assert 'Environment="OLLAMA_NUM_PARALLEL=1"' in ollama_dropin
    assert 'Environment="OLLAMA_KV_CACHE_TYPE=q8_0"' in ollama_dropin
    assert "MemoryHigh=4G" in ollama_dropin
    assert "MemoryMax=6G" in ollama_dropin
    assert "OOMPolicy=stop" in ollama_dropin
    assert "ollama_dropin_template=" in source
    assert "installed_ollama_dropin=" in source
    assert 'ollama_config_changed="yes"' in source
    assert "ensure_ollama_runtime_config" in source
    assert "systemctl restart ollama.service" in source
    assert "http://127.0.0.1:11434/api/version" in source


def test_campaign_orchestrates_training_registration_and_dev_without_holdout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    args = _args(
        tmp_path,
        profile=["balanced"],
        execute=True,
        repetitions=2,
    )
    campaign_inputs = tmp_path / "campaign-inputs"
    campaign_inputs.mkdir()
    eval_dataset = campaign_inputs / "eval.jsonl"
    contexts = campaign_inputs / "contexts.json"
    corpus_manifest = campaign_inputs / "manifest.json"
    eval_dataset.write_text('{"id":"dev-case"}\n', encoding="utf-8")
    contexts.write_text('{"default":{}}\n', encoding="utf-8")
    sft_train = campaign_inputs / "sft_train.jsonl"
    sft_dev = campaign_inputs / "sft_dev.jsonl"
    sft_train.write_text('{"messages":[]}\n', encoding="utf-8")
    sft_dev.write_text('{"messages":[]}\n', encoding="utf-8")
    corpus_manifest.write_text(
        json.dumps(
            {
                "schema": "tfg.semantic-interpreter.generated-corpus.v3",
                "artifacts": {
                    "dataset": str(eval_dataset),
                    "dataset_sha256": _sha256(eval_dataset),
                    "contexts": str(contexts),
                    "contexts_sha256": _sha256(contexts),
                    "sft_train": str(sft_train),
                    "sft_train_sha256": _sha256(sft_train),
                    "sft_dev": str(sft_dev),
                    "sft_dev_sha256": _sha256(sft_dev),
                },
            }
        ),
        encoding="utf-8",
    )
    args.corpus_manifest = corpus_manifest
    plan = build_plan(args)
    monkeypatch.setattr(
        campaign_module, "_git_snapshot", lambda: {"commit": "abc", "dirty": False}
    )
    monkeypatch.setattr(campaign_module, "_ac_power_online", lambda: True)
    monkeypatch.setattr(campaign_module, "_stop_model", lambda _model: None)
    monkeypatch.setattr(
        campaign_module.shutil,
        "disk_usage",
        lambda _path: type("Usage", (), {"free": 20 * 1024**3})(),
    )

    def fake_run(command: list[str], _log: Path, *, echo: bool = True) -> int:
        del echo
        if command[0].endswith("train_semantic_interpreter_lora.sh"):
            assert command[command.index("--train") + 1] == str(sft_train.resolve())
            assert command[command.index("--dev") + 1] == str(sft_dev.resolve())
            assert command[command.index("--corpus-manifest") + 1] == str(
                corpus_manifest.resolve()
            )
            output = Path(command[command.index("--output") + 1])
            gguf = output / "gguf" / "candidate.Q4_K_M.gguf"
            gguf.parent.mkdir(parents=True)
            gguf.write_bytes(b"trained")
            (output / "training_manifest.json").write_text(
                json.dumps(
                    {
                        "schema": "tfg.semantic-model-training.v1",
                        "ok": True,
                        "source_drift": False,
                        "gguf_files": [
                            {
                                "path": str(gguf),
                                "sha256": hashlib.sha256(gguf.read_bytes()).hexdigest(),
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            return 0
        if command[0].endswith("prepare_local_semantic_model.sh"):
            target = Path(command[command.index("--target") + 1])
            filename = command[command.index("--filename") + 1]
            model = target / filename
            report = Path(command[command.index("--report") + 1])
            report.parent.mkdir(parents=True, exist_ok=True)
            report.write_text(
                json.dumps(
                    {
                        "schema": "tfg.semantic_local_model_prepare.v2",
                        "ok": True,
                        "registration_executed": True,
                        "runtime_activated": False,
                        "model_sha256": hashlib.sha256(model.read_bytes()).hexdigest(),
                        "ollama_model_id": "sha256:registered",
                    }
                ),
                encoding="utf-8",
            )
            return 0
        assert "run_semantic_model_matrix.py" in command[1]
        assert command[command.index("--split") + 1] == "dev"
        assert "--allow-holdout" not in command
        assert command[command.index("--dataset") + 1] == str(eval_dataset.resolve())
        assert command[command.index("--contexts") + 1] == str(contexts.resolve())
        output = Path(command[command.index("--output") + 1])
        output.write_text(
            json.dumps(
                {
                    "schema": "tfg.semantic-model-matrix.v1",
                    "ok": False,
                    "split": "dev",
                    "holdout_consumed": False,
                    "source_drift": False,
                    "selected_model": None,
                    "provisional_leader": "candidate",
                    "ranking": ["candidate"],
                }
            ),
            encoding="utf-8",
        )
        return 1

    monkeypatch.setattr(campaign_module, "_run_logged", fake_run)

    result = campaign_module.execute_campaign(args, plan)

    assert result["ok"] is True
    assert result["status"] == "complete"
    assert result["holdout_consumed"] is False
    assert result["runtime_activated"] is False
    assert result["matrix"]["dev_gate_passed"] is False
