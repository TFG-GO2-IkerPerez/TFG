import json
import os
import subprocess
import sys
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


def test_base_motion_hardware_profiles_require_accepted_manifest() -> None:
    content = RUNNER.read_text(encoding="utf-8")

    assert "TFG_YOLO26_DEPLOYMENT_MANIFEST" in content
    # La puerta de manifiesto depende de movimiento de base/navegacion, nunca D1.
    assert "HARDWARE_MICRO_LAB|HARDWARE_MAPPED_LAB|HARDWARE_FULL_LAB" in content
    assert "HARDWARE_ARM_LAB es un alias D1 sin actuacion real" in content
    assert 'export_yolo26_lab.py" verify' in content
    assert "exit 5" in content
    assert "Bundle YOLO26 aceptado y hash verificado" in content


def test_historical_d1_alias_keeps_yolo26_as_base_camera_observability() -> None:
    content = RUNNER.read_text(encoding="utf-8")

    assert 'elif [[ "$profile" == HARDWARE_ARM_LAB ]]; then' in content
    assert "alias historico D1 solo simulado" in content
    assert "La percepcion no habilita ni depende de movimiento D1." in content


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
    assert (
        "Los topics /tfg/orbital no pueden declararse como camara co-localizada"
        in runner
    )
    assert (
        "La camara frontal Go2 no puede declararse como vision externa primaria"
        in runner
    )
    assert '"lidar_enabled:=$lidar_enabled"' in runner
    assert '"lidar_calibration_validated:=$lidar_calibration_validated"' in runner
    for required_identity in ("model", "weights_path", "device"):
        declaration = launch.split(
            f'DeclareLaunchArgument(\n                "{required_identity}",',
            1,
        )[1].split("),", 1)[0]
        assert "default_value" not in declaration
        assert "description=" in declaration
    assert '"yolo26.device": ParameterValue(device, value_type=str)' in launch


def test_launch_defaults_to_external_orbital_rgbd_with_calibration_gate() -> None:
    launch = LAUNCH.read_text(encoding="utf-8")

    for topic in (
        "/tfg/orbital/color/image_raw",
        "/tfg/orbital/aligned_depth_to_color/image_raw",
        "/tfg/orbital/color/camera_info",
    ):
        assert topic in launch
    assert '"camera_source_mode", default_value="external_rgbd_map"' in launch
    assert '"calibration_manifest"' in launch
    assert '"Manifiesto privado de calibracion orbital' in launch
    assert '"camera.calibration_manifest": calibration_manifest' in launch
    assert '"frames.camera": camera_frame' in launch
    assert '"depth_aligned_to_color": ParameterValue(' in launch
    assert 'DeclareLaunchArgument("lidar_enabled", default_value="false")' in launch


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


def test_runtime_rejects_go2_front_camera_as_external_primary(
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
    result = subprocess.run(
        [
            "bash",
            str(RUNNER),
            "--camera-source-mode",
            "external_rgbd_map",
            "--image-topic",
            "/go2/front_camera/image_raw",
            "--camera-alias",
            "primary_orbital_camera",
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )

    assert result.returncode == 2
    assert "camara frontal Go2 no puede declararse" in result.stderr


def test_runtime_selects_and_preloads_the_canonical_accepted_candidate() -> None:
    content = RUNNER.read_text(encoding="utf-8")

    assert ".deps/perception/deployment/deployment_manifest.json" in content
    assert 'payload.get("accepted") is not True' in content
    assert 'artifacts.get("pytorch")' in content
    assert "verify_yolo26_prepared_runtime.py" in content
    assert '--weights "$weights"' in content
    assert '"weights_sha256": sha256(weights)' in content
    assert "candidate preload hash does not match selected weights" in content


def test_manifest_candidate_selection_happens_before_any_ros_probe(
    tmp_path: Path,
) -> None:
    candidate = tmp_path / "yolo26_lab.pt"
    candidate.write_bytes(b"local-final-candidate")
    manifest = tmp_path / "deployment_manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "schema": "tfg.yolo26.deployment-manifest.v1",
                "accepted": True,
                "artifacts": {
                    "pytorch": {
                        "filename": candidate.name,
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    env = dict(os.environ)
    env.pop("TFG_YOLO26_WEIGHTS", None)
    env.update(
        {
            "TFG_TARGET_MODE": "HARDWARE_SAFE_LAB",
            "TFG_PERCEPTION_BACKEND": "yolo26",
            "TFG_YOLO26_DEPLOYMENT_MANIFEST": str(manifest),
            "TFG_YOLO26_DEVICE": "cpu",
            "TFG_YOLO26_VENV": str(tmp_path / "missing-venv"),
            "TFG_PERCEPTION_LOG_DIR": str(tmp_path / "logs"),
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

    assert result.returncode != 0
    assert f"Candidato YOLO26 final seleccionado: {candidate}" in result.stdout
    assert "Perception bridge listo" not in result.stdout


def test_startup_requires_bounded_canonical_inventory_and_health_evidence() -> None:
    content = RUNNER.read_text(encoding="utf-8")

    assert "TFG_YOLO26_STARTUP_TIMEOUT_S" in content
    assert 'capture_canonical_topic "/tfg/perception/detections"' in content
    assert 'capture_canonical_topic "/tfg/perception/health"' in content
    assert '"tfg.perception.inventory.v1"' in content
    assert '"tfg.perception.health.v1"' in content
    assert '"hardware_readiness_evidence": hardware_profile' in content
    assert '"hardware_ready": hardware_profile and strict_hardware_ready' in content
    assert 'evidence_valid="yes"' in content
    assert "if ! write_startup_evidence" in content
    assert '"$evidence_valid" != "yes"' in content
    assert "cleanup_failed_startup" in content
    assert "proceso detenido" in content


def test_inventory_audit_uses_project_python_without_activating_venv(
    tmp_path: Path,
) -> None:
    # CI runs .venv/bin/python -m pytest while python3 on PATH lacks the project dependencies.
    launcher = tmp_path / "scripts" / "audit_perception_inventory_contract.sh"
    launcher.parent.mkdir()
    launcher.write_bytes((ROOT / "scripts" / launcher.name).read_bytes())
    interpreter = tmp_path / ".venv" / "bin" / "python"
    interpreter.parent.mkdir(parents=True)
    interpreter.symlink_to(sys.executable)
    audit = tmp_path / "tools" / "audit_perception_inventory_contract.py"
    audit.parent.mkdir()
    audit.write_text("import sys\nprint(sys.executable)\n", encoding="utf-8")
    env = os.environ.copy()
    env.pop("PYTHON", None)
    result = subprocess.run(
        ["bash", str(launcher)],
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
        check=True,
    )
    assert result.stdout.strip() == str(interpreter)


def test_synthetic_release_is_offline_and_never_claims_hardware_evidence(
    tmp_path: Path,
) -> None:
    evidence = tmp_path / "readiness.json"
    env = dict(os.environ)
    env.update(
        {
            "TMPDIR": str(tmp_path),
            "TFG_PERCEPTION_LOG_DIR": str(tmp_path / "logs"),
            "TFG_YOLO26_STARTUP_EVIDENCE": str(evidence),
        }
    )

    result = subprocess.run(
        [
            "bash",
            str(RUNNER),
            "--profile",
            "SIMULATION",
            "--backend",
            "mock",
            "--synthetic-release",
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )

    log = tmp_path / "logs" / "synthetic_release.log"
    assert result.returncode == 0, result.stderr + (
        log.read_text(encoding="utf-8") if log.exists() else ""
    )
    payload = json.loads(evidence.read_text(encoding="utf-8"))
    assert payload["ok"] is True
    assert payload["scope"] == "mock_synthetic_release"
    assert payload["contracts_validated"] is True
    assert payload["canonical_publication_observed"] is False
    assert payload["hardware_readiness_evidence"] is False
    assert payload["hardware_ready"] is False
    assert payload["canonical_topics"] == {
        "inventory": "/tfg/perception/detections",
        "health": "/tfg/perception/health",
    }


def test_synthetic_release_rejects_hardware_profiles(tmp_path: Path) -> None:
    env = dict(os.environ)
    env["TFG_PERCEPTION_LOG_DIR"] = str(tmp_path)

    result = subprocess.run(
        [
            "bash",
            str(RUNNER),
            "--profile",
            "HARDWARE_SAFE_LAB",
            "--backend",
            "mock",
            "--synthetic-release",
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )

    assert result.returncode == 2
    assert "exige --profile SIMULATION --backend mock" in result.stderr
