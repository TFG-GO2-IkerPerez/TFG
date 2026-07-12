from __future__ import annotations

from pathlib import Path

import run_yolo26_runtime_validation as controller


ROOT = Path(__file__).resolve().parents[1]
SERVICE = ROOT / "systemd" / "tfg-yolo26-runtime-validation.service"
WRAPPER = ROOT / "scripts" / "yolo26_runtime_validation_service.sh"
MONITOR = ROOT / "scripts" / "monitor_tfg_background_jobs.sh"
GITIGNORE = ROOT / ".gitignore"


def test_controller_reports_honest_baseline_and_custom_dataset_gate() -> None:
    state = controller._state(
        status="baseline_ready_awaiting_real_dataset",
        progress=100,
        started_at="2026-07-12T00:00:00+00:00",
        semantic_campaign="hri-qwen3-1.7b-v8-context-r2",
        attempt=1,
        ok=True,
    )

    assert state["ok"] is True
    assert state["baseline"]["scope"] == "observation_and_runtime_validation"
    assert state["custom_model"]["status"] == "awaiting_real_labeled_dataset"
    assert "per_class_acceptance" in state["custom_model"]["required_gates"]
    assert "onnx_export" in state["custom_model"]["required_gates"]


def test_controller_runs_ros_abi_gate_before_cuda() -> None:
    content = (ROOT / "tools" / "run_yolo26_runtime_validation.py").read_text(
        encoding="utf-8"
    )

    abi_index = content.index("smoke_yolo26_ros_abi.sh")
    cuda_index = content.index("verify_yolo26_gpu_runtime.py")
    assert abi_index < cuda_index


def test_runtime_validation_is_boot_persistent_bounded_and_post_semantic() -> None:
    service = SERVICE.read_text(encoding="utf-8")
    wrapper = WRAPPER.read_text(encoding="utf-8")

    assert "User=tfgold" in service
    assert "WantedBy=multi-user.target" in service
    assert "ConditionACPower=true" in service
    assert "tfg-yolo26-runtime-validation-controller" in service
    assert "run_yolo26_runtime_validation.py" in wrapper
    assert "hri-qwen3-1.7b-v8-context-r2" in service
    assert "Restart=on-failure" in service
    assert "RestartPreventExitStatus=2 130" in service
    assert "MemoryMax=8G" in service
    assert "KillMode=control-group" in service
    assert "baseline_ready_awaiting_real_dataset" in service
    assert 'systemctl enable "$unit"' in wrapper
    assert 'systemctl start --no-block "$unit"' in wrapper
    assert "systemd-analyze verify" in wrapper
    assert "ln -sfn" in wrapper


def test_unified_monitor_exposes_yolo_runtime_phase_and_gpu_metrics() -> None:
    monitor = MONITOR.read_text(encoding="utf-8")

    assert "tfg-yolo26-runtime-validation.service" in monitor
    assert "yolo26-runtime-validation/controller.json" in monitor
    assert "yolo26-runtime-validation/gpu-runtime.json" in monitor
    assert "progress_percent" in monitor
    assert "latency_ms_p95" in monitor
    assert "--follow-yolo-validation" in monitor
    assert "unit_enabled" in monitor
    assert "service: ready=" in monitor


def test_runtime_evidence_is_never_versioned() -> None:
    assert "var/perception/*" in GITIGNORE.read_text(encoding="utf-8")
