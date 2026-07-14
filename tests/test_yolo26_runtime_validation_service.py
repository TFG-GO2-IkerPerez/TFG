from __future__ import annotations

from pathlib import Path

import run_yolo26_runtime_validation as controller


ROOT = Path(__file__).resolve().parents[1]
SERVICE = ROOT / "systemd" / "tfg-yolo26-runtime-validation.service"
WRAPPER = ROOT / "scripts" / "yolo26_runtime_validation_service.sh"
MONITOR = ROOT / "scripts" / "monitor_tfg_background_jobs.sh"
GITIGNORE = ROOT / ".gitignore"
SYSTEMD_RENDERER = ROOT / "scripts" / "lib" / "systemd_unit_renderer.sh"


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
    renderer = SYSTEMD_RENDERER.read_text(encoding="utf-8")

    assert "User=__TFG_SERVICE_USER__" in service
    assert "Group=__TFG_SERVICE_GROUP__" in service
    assert "WorkingDirectory=__TFG_REPO_ROOT__" in service
    assert 'Environment="HOME=__TFG_SERVICE_HOME__"' in service
    assert "/home/tfgold" not in service
    assert "WantedBy=multi-user.target" in service
    assert "ConditionACPower=true" in service
    assert "tools/run_yolo26_runtime_validation.py" in service
    assert '--repo "$TFG_REPO_ROOT"' in service
    assert "tfg-yolo26-runtime-validation-controller" not in service
    assert "hri-qwen3-1.7b-v8-context-r2" in service
    assert "Restart=on-failure" in service
    assert "RestartPreventExitStatus=2 130" in service
    assert "MemoryMax=8G" in service
    assert "KillMode=control-group" in service
    assert "baseline_ready_awaiting_real_dataset" in service
    assert 'systemctl enable "$unit"' in wrapper
    assert 'systemctl start --no-block "$unit"' in wrapper
    assert "tfg_verify_installed_systemd_unit_template" in wrapper
    assert "systemd-analyze verify" in renderer
    assert 'source "$repo_root/scripts/lib/systemd_unit_renderer.sh"' in wrapper
    assert 'unit_dir="$(tfg_systemd_unit_dir)"' in wrapper
    assert "tfg_install_systemd_unit_template" in wrapper
    assert "install)" in wrapper
    assert "ln -sfn" not in wrapper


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
