from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from control_center import gpu_watchdog


def fake_nvidia_smi(command: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
    joined = " ".join(command)
    if "--query-gpu=" in joined:
        return subprocess.CompletedProcess(
            command,
            0,
            "0, NVIDIA GeForce RTX 4060 Laptop GPU, 8188, 2048, 6140, 61, 37\n",
            "",
        )
    if "--query-compute-apps=" in joined:
        return subprocess.CompletedProcess(command, 0, "1234, python, 512\n", "")
    raise AssertionError(f"unexpected command: {command}")


def test_gpu_watchdog_reports_vram_without_reset_policy(monkeypatch: Any) -> None:
    monkeypatch.setattr(gpu_watchdog, "_gpu_from_nvml", lambda: None)

    snapshot = gpu_watchdog.collect_resource_snapshot(runner=fake_nvidia_smi)

    assert snapshot["schema"] == "tfg.control_center.resources.v1"
    assert snapshot["policy"]["gpu_reset_allowed"] is False
    assert snapshot["policy"]["shutdown_action"] == "terminate_owned_processes_only"
    assert snapshot["gpu"]["available"] is True
    assert snapshot["gpu"]["source"] == "nvidia-smi"
    device = snapshot["gpu"]["devices"][0]
    assert device["name"] == "NVIDIA GeForce RTX 4060 Laptop GPU"
    assert device["memory_total_mib"] == 8188
    assert device["memory_used_mib"] == 2048
    assert device["memory_free_mib"] == 6140
    assert device["temperature_c"] == 61
    assert snapshot["gpu"]["processes"] == [{"pid": 1234, "memory_used_mib": 512}]


def test_gpu_watchdog_handles_missing_nvidia_smi(monkeypatch: Any) -> None:
    def missing_runner(
        command: list[str], **_: Any
    ) -> subprocess.CompletedProcess[str]:
        raise FileNotFoundError(command[0])

    monkeypatch.setattr(gpu_watchdog, "_gpu_from_nvml", lambda: None)

    snapshot = gpu_watchdog.collect_resource_snapshot(runner=missing_runner)

    assert snapshot["gpu"]["available"] is False
    assert snapshot["gpu"]["source"] == "nvidia-smi"
    assert snapshot["gpu"]["devices"] == []
    assert snapshot["policy"]["cloud_required"] is False
    assert snapshot["gpu"]["error"] == "nvidia_smi_not_found"


def test_gpu_watchdog_does_not_expose_failed_probe_output(monkeypatch: Any) -> None:
    def failing_runner(
        command: list[str], **_: Any
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(
            command,
            1,
            "API_KEY=private-api-key /home/operator/.keys/authority.pem",
            "subprocess diagnostic",
        )

    monkeypatch.setattr(gpu_watchdog, "_gpu_from_nvml", lambda: None)

    snapshot = gpu_watchdog.collect_resource_snapshot(runner=failing_runner)

    assert snapshot["gpu"]["error"] == "nvidia_smi_failed"
    assert "private-api-key" not in json.dumps(snapshot)
    assert "/home/operator" not in json.dumps(snapshot)


def test_control_center_ui_exposes_resource_widgets() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    static_root = repo_root / "ros2_ws/src/apps/control_center/control_center/static"
    html = (static_root / "control.html").read_text(encoding="utf-8")
    js = (static_root / "control.js").read_text(encoding="utf-8")

    assert 'id="gpu-summary"' in html
    assert 'id="resources-output"' in html
    assert "Recursos GPU/RAM" in html
    assert "resourcesSummary" in js
    assert "resourcesTone" in js
    assert "renderResourcesSummary" in js
    assert "gpu_vram_high" in js
    assert "gpu_temperature_high" in js
    assert "gpuSummary.dataset.tone" in js
    assert "state.resources" in js
