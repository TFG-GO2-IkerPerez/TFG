import os
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "scripts" / "run_yolo26_perception.sh"
EXPORTER = ROOT / "scripts" / "export_yolo26_perception.sh"
LAUNCH = (
    ROOT
    / "ros2_ws"
    / "src"
    / "bridges"
    / "perception_bridge"
    / "launch"
    / "perception_bridge.launch.py"
)
NODE = (
    ROOT
    / "ros2_ws"
    / "src"
    / "bridges"
    / "perception_bridge"
    / "perception_bridge"
    / "yolo26_perception_node.py"
)


def test_motion_capable_hardware_profiles_require_accepted_manifest() -> None:
    content = RUNNER.read_text(encoding="utf-8")

    assert "TFG_YOLO26_DEPLOYMENT_MANIFEST" in content
    # HARDWARE_ARM_LAB mueve el brazo D1 real y es vision-dependiente: debe estar
    # en la puerta de verificacion junto a micro/mapped/full.
    assert (
        "HARDWARE_MICRO_LAB|HARDWARE_MAPPED_LAB|HARDWARE_ARM_LAB|HARDWARE_FULL_LAB"
        in content
    )
    assert 'export_yolo26_lab.py" verify' in content
    assert "exit 5" in content
    assert "Bundle YOLO26 aceptado y hash verificado" in content


def test_unrecognized_hardware_profile_fails_closed_without_manifest() -> None:
    # Cualquier perfil HARDWARE_* no contemplado nunca lanza con pesos sin verificar.
    content = RUNNER.read_text(encoding="utf-8")
    assert 'profile" == HARDWARE_*' in content
    assert "no marcado read-only" in content


def test_safe_lab_unaccepted_model_is_explicitly_read_only() -> None:
    content = RUNNER.read_text(encoding="utf-8")

    assert 'profile" == HARDWARE_SAFE_LAB' in content
    assert "solo observacion/calibracion read-only" in content
    assert "No habilites micro-movimiento o navegacion" in content


def test_runtime_selects_cuda_only_after_torch_confirms_it() -> None:
    content = RUNNER.read_text(encoding="utf-8")

    assert "TFG_YOLO26_DEVICE:-auto" in content
    assert "torch.cuda.is_available()" in content
    assert 'device="0"' in content
    assert 'device="cpu"' in content
    assert "CUDA no disponible para YOLO26" in content


def test_runtime_exposes_fail_closed_lidar_controls() -> None:
    runner = RUNNER.read_text(encoding="utf-8")
    launch = LAUNCH.read_text(encoding="utf-8")

    for option in (
        "--scan-topic",
        "--lidar",
        "--lidar-calibration-validated",
        "--lidar-camera-yaw-deg",
    ):
        assert option in runner
    assert "La calibracion LiDAR no puede habilitarse" in runner
    assert '"lidar_enabled:=$lidar_enabled"' in runner
    assert '"lidar_calibration_validated:=$lidar_calibration_validated"' in runner
    assert 'DeclareLaunchArgument("device", default_value="cpu")' in launch
    assert '"yolo26.device": device' in launch


def test_runtime_keeps_unlocalized_detections_in_mixed_inventory() -> None:
    content = NODE.read_text(encoding="utf-8")

    assert "unlocalized.append(detection)" in content
    assert "build_mixed_inventory(" in content
    assert "objects = self.registry.snapshot(now_s=now_s)" in content


def test_export_wrapper_requires_evaluation_acceptance_and_local_output() -> None:
    content = EXPORTER.read_text(encoding="utf-8")

    assert "set -Eeuo pipefail" in content
    assert "export_yolo26_lab.py" in content
    assert '--evaluation-report "$evaluation"' in content
    assert '--acceptance-report "$acceptance"' in content
    assert '--output "$output"' in content
    assert '--formats "${formats[@]}"' in content


def test_mapped_profile_fails_before_ros_when_manifest_is_missing(
    tmp_path: Path,
) -> None:
    if os.name == "nt":
        import pytest

        pytest.skip("runtime shell contract is exercised on Ubuntu")
    weights = tmp_path / "unverified.pt"
    weights.write_bytes(b"unverified")
    env = dict(os.environ)
    env.update(
        {
            "TFG_TARGET_MODE": "HARDWARE_MAPPED_LAB",
            "TFG_PERCEPTION_BACKEND": "yolo26",
            "TFG_YOLO26_WEIGHTS": str(weights),
            "TFG_YOLO26_DEPLOYMENT_MANIFEST": str(tmp_path / "missing.json"),
            "TFG_YOLO26_VENV": str(tmp_path / "missing-venv"),
        }
    )

    result = subprocess.run(
        ["bash", str(RUNNER)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )

    assert result.returncode == 5
    assert "Falta manifiesto YOLO26 aceptado" in result.stderr
    assert "source_ros_env.sh" not in result.stderr


def test_invalid_device_and_incoherent_lidar_flags_fail_before_ros(
    tmp_path: Path,
) -> None:
    if os.name == "nt":
        import pytest

        pytest.skip("runtime shell contract is exercised on Ubuntu")

    env = dict(os.environ)
    env.update(
        {
            "TFG_PERCEPTION_BACKEND": "mock",
            "TFG_PERCEPTION_LOG_DIR": str(tmp_path),
            "TFG_PERCEPTION_PID_FILE": str(tmp_path / "pids.env"),
        }
    )
    invalid_device = subprocess.run(
        ["bash", str(RUNNER), "--device", "gpu-magic"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    invalid_lidar = subprocess.run(
        ["bash", str(RUNNER), "--lidar-calibration-validated"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )

    assert invalid_device.returncode == 2
    assert "Dispositivo YOLO26 no valido" in invalid_device.stderr
    assert invalid_lidar.returncode == 2
    assert "fusion desactivada" in invalid_lidar.stderr
    assert "source_ros_env.sh" not in invalid_lidar.stderr
