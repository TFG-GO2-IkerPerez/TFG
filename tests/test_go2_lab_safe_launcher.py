from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = REPO_ROOT / "scripts" / "run_go2_lab_safe_voice.sh"
SAFE_STOP = REPO_ROOT / "scripts" / "stop_go2_lab_safe_voice.sh"
LAB_DAY = REPO_ROOT / "scripts" / "go2_lab_day.sh"
PROBE = REPO_ROOT / "scripts" / "probe_go2_observability.sh"


def _launcher_env(tmp_path: Path) -> dict[str, str]:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    fake_ip = fake_bin / "ip"
    fake_ip.write_text(
        "#!/usr/bin/env bash\n" '[[ "$*" != *definitely-not-a-go2-interface* ]]\n',
        encoding="utf-8",
    )
    fake_ip.chmod(0o755)
    env = os.environ.copy()
    env["PATH"] = f"{fake_bin}:{env['PATH']}"
    env["PYTHON"] = sys.executable
    env["TFG_ROS_LAB_ENV"] = str(tmp_path / "missing-ros-lab.env")
    calibration = tmp_path / "external-primary-camera-calibration.json"
    calibration.write_text('{"camera":"external-primary"}\n', encoding="utf-8")
    env["TFG_PRIMARY_CAMERA_IMAGE_TOPIC"] = "/tfg/orbital/color/image_raw"
    env["TFG_PRIMARY_CAMERA_DEPTH_TOPIC"] = (
        "/tfg/orbital/aligned_depth_to_color/image_raw"
    )
    env["TFG_PRIMARY_CAMERA_INFO_TOPIC"] = "/tfg/orbital/color/camera_info"
    env["TFG_PRIMARY_CAMERA_FRAME_ID"] = "camera_color_optical_frame"
    env["TFG_PRIMARY_CAMERA_CALIBRATION_VALIDATED"] = "1"
    env["TFG_PRIMARY_CAMERA_CALIBRATION_PATH"] = str(calibration)
    env["TFG_PRIMARY_CAMERA_CALIBRATION_SHA256"] = hashlib.sha256(
        calibration.read_bytes()
    ).hexdigest()
    env["TFG_PRIMARY_CAMERA_CALIBRATION_CAPTURED_AT"] = datetime.now(
        timezone.utc
    ).isoformat()
    env["TFG_PRIMARY_CAMERA_CALIBRATION_MAX_AGE_SECONDS"] = "3600"
    env.pop("TFG_GO2_INTERFACE", None)
    return env


def _seal_gate_report(report: dict[str, object]) -> dict[str, object]:
    canonical = json.dumps(
        report, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode("utf-8")
    report["integrity"] = {
        "algorithm": "sha256",
        "canonical_payload_sha256": hashlib.sha256(canonical).hexdigest(),
    }
    return report


def _safe_gate_report(path: Path, *, generated_at: datetime | None = None) -> None:
    required = [
        "vendor_control_contract_reviewed",
        "physical_stop_path_validated",
        "rosbag_observability_active",
        "clear_micro_area_marked",
        "supervisor_present",
    ]
    created_at = generated_at or datetime.now(timezone.utc)
    report = _seal_gate_report(
        {
            "schema": "tfg.go2.gate-report.v2",
            "status": "complete",
            "complete": True,
            "generated_at": created_at.isoformat().replace("+00:00", "Z"),
            "canonical_target_profile": "HARDWARE_SAFE_LAB",
            "all_required_evidence_passed": True,
            "control_publish_remains_disabled": True,
            "activation_effect": "none",
            "profile": {
                "actuating": False,
                "required_gate_ids": required,
            },
            "required_results": {gate_id: "PASS" for gate_id in required},
        }
    )
    path.write_text(json.dumps(report), encoding="utf-8")


def _run_launcher(
    tmp_path: Path, *args: str, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            str(LAUNCHER),
            "--headless",
            "--no-preflight",
            "--no-open-ufw",
            "--skip-offline-release",
            *args,
        ],
        cwd=REPO_ROOT,
        env=env or _launcher_env(tmp_path),
        text=True,
        capture_output=True,
        timeout=10,
        check=False,
    )


def _run_telemetry_validator(
    tmp_path: Path,
    *,
    ros_topics: dict[str, dict[str, object]],
    dds_channels: dict[str, dict[str, object]],
) -> subprocess.CompletedProcess[str]:
    source = PROBE.read_text(encoding="utf-8")
    validator = source.split("<<'PY'\n", 1)[1].split("\nPY\n", 1)[0]
    ros_report = tmp_path / "ros.json"
    dds_report = tmp_path / "dds.json"
    ros_report.write_text(json.dumps({"topics": ros_topics}), encoding="utf-8")
    dds_report.write_text(json.dumps({"channels": dds_channels}), encoding="utf-8")
    return subprocess.run(
        [sys.executable, "-", str(ros_report), str(dds_report)],
        input=validator,
        text=True,
        capture_output=True,
        timeout=5,
        check=False,
    )


def test_safe_voice_fails_before_start_when_interface_is_missing(
    tmp_path: Path,
) -> None:
    result = _run_launcher(
        tmp_path,
        "--interface",
        "definitely-not-a-go2-interface",
        "--confirm-readonly",
    )

    assert result.returncode == 2
    assert "interfaz Go2 no existe" in result.stderr
    assert "Arrancando percepcion" not in result.stdout


def test_safe_voice_rejects_invalid_gate_report(tmp_path: Path) -> None:
    report = tmp_path / "invalid-report.json"
    report.write_text("{}\n", encoding="utf-8")

    result = _run_launcher(
        tmp_path,
        "--interface",
        "fake0",
        "--gate-report",
        str(report),
        "--confirm-readonly",
    )

    assert result.returncode != 0
    assert "Informe de gates no apto" in result.stderr
    assert "Arrancando percepcion" not in result.stdout


def test_safe_voice_rejects_v1_gate_report(tmp_path: Path) -> None:
    report = tmp_path / "legacy-report.json"
    report.write_text(
        json.dumps(
            {
                "version": "2026.05.go2-gate-report-v1",
                "canonical_target_profile": "HARDWARE_SAFE_LAB",
            }
        ),
        encoding="utf-8",
    )

    result = _run_launcher(
        tmp_path,
        "--interface",
        "fake0",
        "--gate-report",
        str(report),
        "--confirm-readonly",
    )

    assert result.returncode != 0
    assert "esperado 'tfg.go2.gate-report.v2'" in result.stderr


def test_safe_voice_rejects_stale_gate_report(tmp_path: Path) -> None:
    report = tmp_path / "stale-report.json"
    _safe_gate_report(
        report, generated_at=datetime.now(timezone.utc) - timedelta(seconds=61)
    )
    env = _launcher_env(tmp_path)
    env["TFG_GO2_GATE_MAX_AGE_SECONDS"] = "60"

    result = _run_launcher(
        tmp_path,
        "--interface",
        "fake0",
        "--gate-report",
        str(report),
        "--confirm-readonly",
        env=env,
    )

    assert result.returncode != 0
    assert "informe caducado" in result.stderr


def test_safe_voice_rejects_stale_primary_camera_calibration(tmp_path: Path) -> None:
    report = tmp_path / "safe-report.json"
    _safe_gate_report(report)
    env = _launcher_env(tmp_path)
    env["TFG_PRIMARY_CAMERA_CALIBRATION_CAPTURED_AT"] = (
        datetime.now(timezone.utc) - timedelta(seconds=61)
    ).isoformat()
    env["TFG_PRIMARY_CAMERA_CALIBRATION_MAX_AGE_SECONDS"] = "60"

    result = _run_launcher(
        tmp_path,
        "--interface",
        "fake0",
        "--gate-report",
        str(report),
        "--confirm-readonly",
        env=env,
    )

    assert result.returncode != 0
    assert "Calibracion de camara primaria no apta" in result.stderr
    assert "calibracion caducada" in result.stderr


def test_safe_voice_rejects_gate_report_with_broken_integrity(tmp_path: Path) -> None:
    report = tmp_path / "tampered-report.json"
    _safe_gate_report(report)
    payload = json.loads(report.read_text(encoding="utf-8"))
    payload["complete"] = False
    report.write_text(json.dumps(payload), encoding="utf-8")

    result = _run_launcher(
        tmp_path,
        "--interface",
        "fake0",
        "--gate-report",
        str(report),
        "--confirm-readonly",
    )

    assert result.returncode != 0
    assert "integrity.canonical_payload_sha256 no coincide" in result.stderr


def test_safe_voice_requires_explicit_noninteractive_confirmation(
    tmp_path: Path,
) -> None:
    report = tmp_path / "safe-report.json"
    _safe_gate_report(report)

    result = _run_launcher(
        tmp_path,
        "--interface",
        "fake0",
        "--gate-report",
        str(report),
    )

    assert result.returncode != 0
    assert "Falta confirmacion" in result.stderr
    assert "Arrancando percepcion" not in result.stdout


def test_lab_day_voice_fails_before_release_when_gate_report_is_missing(
    tmp_path: Path,
) -> None:
    missing_report = tmp_path / "missing-report.json"
    result = subprocess.run(
        [
            str(LAB_DAY),
            "voice",
            "--interface",
            "fake0",
            "--gate-report",
            str(missing_report),
            "--confirm-readonly",
        ],
        cwd=REPO_ROOT,
        env=_launcher_env(tmp_path),
        text=True,
        capture_output=True,
        timeout=10,
        check=False,
    )

    assert result.returncode != 0
    assert "Falta el gate report" in result.stderr
    assert "Gate HRI offline" not in result.stdout


def test_safe_voice_forces_non_actuating_local_first_environment() -> None:
    source = LAUNCHER.read_text(encoding="utf-8")

    for assignment in (
        'export TFG_TARGET_MODE="HARDWARE_SAFE_LAB"',
        'export TFG_GO2_REAL_MOTION_ENABLE="0"',
        'export TFG_GO2_REAL_NAV_ENABLE="0"',
        'export TFG_GO2_REAL_ARM_ENABLE="0"',
        'export TFG_GO2_REAL_FULL_ENABLE="0"',
        'export TFG_GO2_COMMAND_TRANSPORT="audit_log"',
        'export TFG_GO2_ALLOW_SUPERVISED_PUBLISH="0"',
        'export VOICE_GATEWAY_USE_ROS_ORCHESTRATOR="0"',
        'export VOICE_GATEWAY_MONITOR_ROS_PERCEPTION="1"',
        'export VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_FIRST_BEFORE_CLOUD="1"',
    ):
        assert assignment in source

    assert 'export TFG_TARGET_MODE="HARDWARE"' not in source
    assert "--require-telemetry" in source
    assert "run_go2_command_bridge.sh" not in source
    assert "--no-probe" not in source


def test_safe_voice_configures_readonly_perception_outside_gate_python() -> None:
    source = LAUNCHER.read_text(encoding="utf-8")

    assert source.index("configure_perception_inputs() {") < source.index(
        "validate_gate_report() {"
    )
    assert source.index(
        "configure_perception_inputs\nshow_requirements"
    ) < source.index('validate_gate_report "$gate_report"')
    validation_program = source.split("<<'PY'", 1)[1].split("\nPY\n", 1)[0]
    assert "configure_perception_inputs" not in validation_program
    assert "TFG_PRIMARY_CAMERA_IMAGE_TOPIC:-/tfg/orbital/color/image_raw" in source
    assert "TFG_PRIMARY_CAMERA_CALIBRATION_SHA256" in source
    assert 'export TFG_PERCEPTION_IMAGE_TOPIC="$primary_camera_image_topic"' in source
    assert "asociar bbox de camara externa con LaserScan Go2" in source


def test_safe_voice_dry_run_stops_before_ros_or_control(tmp_path: Path) -> None:
    report = tmp_path / "safe-report.json"
    _safe_gate_report(report)

    result = _run_launcher(
        tmp_path,
        "--interface",
        "fake0",
        "--gate-report",
        str(report),
        "--confirm-readonly",
        "--dry-run",
    )

    assert result.returncode == 0
    assert "Dry-run HARDWARE_SAFE_LAB" in result.stdout
    assert (
        "No se iniciaron ROS, relay, YOLO, Docker ni publishers de control"
        in result.stdout
    )


def test_safe_voice_gate_contract_exposes_v2_integrity_and_freshness() -> None:
    source = LAUNCHER.read_text(encoding="utf-8")

    assert 'gate_max_age_seconds="${TFG_GO2_GATE_MAX_AGE_SECONDS:-900}"' in source
    assert '"schema": "tfg.go2.gate-report.v2"' in source
    assert '"complete": True' in source
    assert 'required_results = report.get("required_results")' in source
    assert "integrity.canonical_payload_sha256" in source
    assert "informe caducado" in source


def test_safe_voice_uses_external_primary_vision_and_opt_in_go2_diagnostics() -> None:
    source = LAUNCHER.read_text(encoding="utf-8")

    relay_start = source.index('nohup ros2 "${relay_args[@]}"')
    relay_ready = source.index('wait_for_relay_frame "$relay_pid" 30')
    yolo_start = source.index('"$repo_root/scripts/run_yolo26_perception.sh"')

    assert yolo_start < relay_start < relay_ready
    assert 'relay_source_topic="/frontvideostream"' in source
    assert 'relay_image_topic="/go2/front_camera/image_raw"' in source
    assert 'if [[ "$go2_relay_enabled" == "yes" ]]; then' in source
    assert "H.264 CDR" in source
    assert "relay JPEG heredado no es valido" in source
    assert '--image-topic "$primary_camera_image_topic"' in source
    assert 'TFG_PERCEPTION_IMAGE_TOPIC="$primary_camera_image_topic"' in source


def test_safe_voice_tracks_validated_orbital_tf_before_yolo_without_control() -> None:
    source = LAUNCHER.read_text(encoding="utf-8")
    stop_source = SAFE_STOP.read_text(encoding="utf-8")

    tf_start = source.index('"$repo_root/tools/publish_orbital_calibration_tf.py"')
    yolo_start = source.index('"$repo_root/scripts/run_yolo26_perception.sh"')

    assert tf_start < yolo_start
    assert "TFG_PRIMARY_CAMERA_CALIBRATION_TF_AUTOSTART" in source
    assert '--expect-sha256 "$primary_camera_calibration_sha256"' in source
    assert "ORBITAL_CALIBRATION_TF_PID=%s" in source
    assert "TF orbital no actuante activo" in source
    assert "run_go2_command_bridge.sh" not in source
    assert "ORBITAL_CALIBRATION_TF_PID" in stop_source
    assert "publish_orbital_calibration_tf\\.py" in stop_source


def test_safe_voice_gateway_uses_host_network_without_command_dependencies() -> None:
    source = LAUNCHER.read_text(encoding="utf-8")

    assert 'service="voice-gateway-hw-release"' in source
    assert 'VOICE_GATEWAY_USE_ROS_ORCHESTRATOR: "0"' in source
    assert 'VOICE_GATEWAY_MONITOR_ROS_PERCEPTION: "1"' in source
    assert 'up -d --no-deps "$service"' in source
    assert 'payload.get("ros_command_client_available") is not False' in source
    assert "run_go2_command_bridge.sh" not in source


def test_safe_voice_gateway_binds_host_network_http_to_loopback() -> None:
    source = LAUNCHER.read_text(encoding="utf-8")

    assert "voice_gateway.app:app --host 127.0.0.1 --port 8000" in source
    assert "voice_gateway.app:app --host 0.0.0.0 --port 8000" not in source


def test_safe_voice_allows_readonly_2d_but_requires_calibration_for_spatial_use() -> (
    None
):
    source = LAUNCHER.read_text(encoding="utf-8")

    assert "vision orbital limitada a inventario 2D read-only" in source
    assert "obligatoria antes de cualquier movimiento" in source
    assert "TFG_PRIMARY_CAMERA_CALIBRATION_CAPTURED_AT" in source
    assert "SHA-256 del artefacto de calibracion no coincide" in source
    assert "calibracion caducada" in source
    assert "Se prohibe asociar bbox de camara externa con LaserScan Go2" in source


def test_safe_voice_dry_run_accepts_missing_extrinsics_as_2d_only(
    tmp_path: Path,
) -> None:
    report = tmp_path / "safe-report.json"
    _safe_gate_report(report)
    env = _launcher_env(tmp_path)
    for name in (
        "TFG_PRIMARY_CAMERA_CALIBRATION_VALIDATED",
        "TFG_PRIMARY_CAMERA_CALIBRATION_PATH",
        "TFG_PRIMARY_CAMERA_CALIBRATION_SHA256",
        "TFG_PRIMARY_CAMERA_CALIBRATION_CAPTURED_AT",
    ):
        env.pop(name, None)

    result = _run_launcher(
        tmp_path,
        "--interface",
        "fake0",
        "--gate-report",
        str(report),
        "--confirm-readonly",
        "--dry-run",
        env=env,
    )

    assert result.returncode == 0, result.stderr
    assert "inventario 2D read-only" in result.stdout


def test_safe_voice_rejects_go2_front_camera_as_primary_vision(
    tmp_path: Path,
) -> None:
    report = tmp_path / "safe-report.json"
    _safe_gate_report(report)
    env = _launcher_env(tmp_path)
    env["TFG_PRIMARY_CAMERA_IMAGE_TOPIC"] = "/go2/front_camera/image_raw"

    result = _run_launcher(
        tmp_path,
        "--interface",
        "fake0",
        "--gate-report",
        str(report),
        "--confirm-readonly",
        "--dry-run",
        env=env,
    )

    assert result.returncode != 0
    assert "camara frontal Go2 es solo diagnostica" in result.stderr


def test_safe_voice_checks_realsense_driver_without_installing_or_touching_robot() -> (
    None
):
    source = LAUNCHER.read_text(encoding="utf-8")

    assert (
        'primary_camera_driver_package="${TFG_PRIMARY_CAMERA_DRIVER_PACKAGE:-realsense2_camera}"'
        in source
    )
    assert 'ros2 pkg prefix "$primary_camera_driver_package"' in source
    assert "sudo apt install $primary_camera_host_package" in source
    assert (
        "El lanzador no instala paquetes, no modifica el host y no contacta el robot."
        in source
    )
    assert "apt-get" not in source
    assert '"$repo_root/scripts/orbital_realsense_adapter.sh"' in source
    assert "ORBITAL_REALSENSE_PID=%s" in source
    assert "orbital_realsense_probe.py" in source


def test_telemetry_gate_rejects_video_without_robot_state(tmp_path: Path) -> None:
    result = _run_telemetry_validator(
        tmp_path,
        ros_topics={},
        dds_channels={"front_video_dds": {"visible": True}},
    )

    assert result.returncode != 0
    assert "sin muestras de telemetria Go2" in result.stderr


def test_telemetry_gate_accepts_fresh_robot_state(tmp_path: Path) -> None:
    result = _run_telemetry_validator(
        tmp_path,
        ros_topics={"/utlidar/robot_odom": {"messages": 1}},
        dds_channels={},
    )

    assert result.returncode == 0
    assert "/utlidar/robot_odom" in result.stdout


def test_go2_desktop_voice_launchers_use_guarded_session() -> None:
    for relative_path in (
        "scripts/install_v2_visualizacion_desktop.sh",
        "scripts/install_ubuntu_desktop_launchers.sh",
    ):
        source = (REPO_ROOT / relative_path).read_text(encoding="utf-8")
        assert "go2_lab_day.sh session" in source
        assert "go2_lab_day.sh session --confirm-readonly" not in source


def test_lab_day_session_honors_no_preflight_without_network_mutation() -> None:
    source = LAB_DAY.read_text(encoding="utf-8")

    assert 'if [[ "$static_preflight" == "yes" ]]; then\n      run_preflight' in source
    assert "Preflight omitido por peticion explicita" in source
    assert "--no-preflight --no-open-ufw" in (
        REPO_ROOT / "scripts/install_v2_visualizacion_desktop.sh"
    ).read_text(encoding="utf-8")


def test_lab_day_record_readonly_validates_and_propagates_interface(
    tmp_path: Path,
) -> None:
    topics_file = tmp_path / "topics.txt"
    topics_file.write_text("/unrelated\n", encoding="utf-8")
    ip_log = tmp_path / "ip.log"
    env = _launcher_env(tmp_path)
    fake_ip = Path(env["PATH"].split(":", 1)[0]) / "ip"
    fake_ip.write_text(
        "#!/usr/bin/env bash\n"
        'printf "%s\\n" "$*" >>"$TFG_TEST_IP_LOG"\n'
        '[[ "$*" == "link show dev fake0" ]]\n',
        encoding="utf-8",
    )
    fake_ip.chmod(0o755)
    env.update(
        {
            "ROS_DOMAIN_ID": "7",
            "TFG_GO2_TOPICS_FILE": str(topics_file),
            "TFG_GO2_SELECTED_TOPICS_FILE": str(tmp_path / "selected.txt"),
            "TFG_TEST_IP_LOG": str(ip_log),
        }
    )

    result = subprocess.run(
        [str(LAB_DAY), "record-readonly", "--interface", "fake0", "--domain", "7"],
        cwd=REPO_ROOT,
        env=env,
        text=True,
        capture_output=True,
        timeout=10,
        check=False,
    )

    assert result.returncode == 1
    assert "Entorno DDS read-only: interface=fake0 ROS_DOMAIN_ID=7" in result.stdout
    assert "link show dev fake0" in ip_log.read_text(encoding="utf-8")
    assert "No hay topics Go2 de solo lectura visibles" in result.stderr


def test_observability_recorder_pins_cyclonedds_to_requested_interface(
    tmp_path: Path,
) -> None:
    env = _launcher_env(tmp_path)
    fake_bin = Path(env["PATH"].split(":", 1)[0])
    fake_ip = fake_bin / "ip"
    fake_ip.write_text(
        "#!/usr/bin/env bash\n" '[[ "$*" == "link show dev fake0" ]]\n',
        encoding="utf-8",
    )
    fake_ip.chmod(0o755)
    dds_log = tmp_path / "dds.log"
    fake_ros2 = fake_bin / "ros2"
    fake_ros2.write_text(
        "#!/usr/bin/env bash\n"
        'if [[ "$*" == "interface show unitree_go/msg/LowState" ]]; then\n'
        "  exit 0\n"
        "fi\n"
        '[[ "$*" == "topic list" ]] || exit 2\n'
        'config="${CYCLONEDDS_URI#file://}"\n'
        'grep -Fq \'name="fake0"\' "$config" || exit 3\n'
        'printf "%s|%s|%s\\n" "$TFG_GO2_INTERFACE" "$ROS_DOMAIN_ID" '
        '"$CYCLONEDDS_URI" >"$TFG_TEST_DDS_LOG"\n'
        'printf "/tfg/go2/telemetry_status\\n"\n',
        encoding="utf-8",
    )
    fake_ros2.chmod(0o755)
    selected = tmp_path / "selected.txt"
    lab_env = tmp_path / "ros-lab.env"
    unitree_setup = tmp_path / "unitree-setup.bash"
    unitree_setup.write_text("# fixture overlay Unitree\n", encoding="utf-8")
    lab_env.write_text(f'export PATH="{fake_bin}:$PATH"\n', encoding="utf-8")
    env.update(
        {
            "TFG_GO2_SELECTED_TOPICS_FILE": str(selected),
            "TFG_TEST_DDS_LOG": str(dds_log),
            "TFG_ROS_LAB_ENV": str(lab_env),
            "TFG_UNITREE_ROS2_SETUP": str(unitree_setup),
        }
    )

    result = subprocess.run(
        [
            str(REPO_ROOT / "scripts" / "record_go2_lab_observability.sh"),
            "--interface",
            "fake0",
            "--domain",
            "7",
            "--dry-run",
        ],
        cwd=REPO_ROOT,
        env=env,
        text=True,
        capture_output=True,
        timeout=15,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert selected.read_text(encoding="utf-8") == "/tfg/go2/telemetry_status\n"
    interface, domain, uri = dds_log.read_text(encoding="utf-8").strip().split("|")
    assert (interface, domain) == ("fake0", "7")
    assert uri.startswith("file://")
    assert not Path(uri.removeprefix("file://")).exists()


def test_gemini_key_stays_optional_and_out_of_versioned_config() -> None:
    env_example = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    gitignore = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    launcher = LAUNCHER.read_text(encoding="utf-8")
    gemini_key_line = "\n" + "GEMINI_API_" + "KEY=" + "\n"

    assert "TFG_SEMANTIC_BACKEND=rules" in env_example
    assert gemini_key_line in env_example
    assert ".env" in gitignore
    assert 'echo "$GEMINI_API_KEY"' not in launcher
    assert "printf '%s' \"$GEMINI_API_KEY\"" not in launcher
