from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "prepare_yolo26_perception.sh"
SERVICE_WRAPPER = ROOT / "scripts" / "yolo26_prepare_service.sh"
SERVICE = ROOT / "systemd" / "tfg-yolo26-prepare.service"
VERIFIER = ROOT / "tools" / "verify_yolo26_prepared_runtime.py"
MONITOR = ROOT / "scripts" / "monitor_tfg_background_jobs.sh"
ROS_ABI_SMOKE = ROOT / "scripts" / "smoke_yolo26_ros_abi.sh"
SYSTEMD_RENDERER = ROOT / "scripts" / "lib" / "systemd_unit_renderer.sh"


def test_prepare_installs_ultralytics_through_explicit_spec_and_lockfile() -> None:
    content = SCRIPT.read_text(encoding="utf-8")

    assert "TFG_ULTRALYTICS_SPEC" in content
    assert "TFG_ULTRALYTICS_SPEC:-ultralytics==8.4.92" in content
    assert '"${pip_install_args[@]}" "$ultralytics_spec"' in content
    assert "perception-python.lock.txt" in content
    assert "perception-env-lock.json" in content
    assert "requested_ultralytics_spec" in content
    assert "TFG_YOLO26_NUMPY_SPEC:-numpy==1.26.4" in content
    assert '"${pip_install_args[@]}" "$ultralytics_spec" "$numpy_spec"' in content
    assert "requested_numpy_spec" in content
    assert "pip install --upgrade ultralytics" not in content
    assert "pip install --upgrade pip" not in content


def test_prepare_requires_explicit_flag_for_dependency_upgrades() -> None:
    content = SCRIPT.read_text(encoding="utf-8")

    assert "--upgrade-deps" in content
    assert 'upgrade_deps="no"' in content
    assert "pip_install_args+=(--upgrade --upgrade-strategy only-if-needed)" in content


def test_prepare_uses_an_isolated_venv_and_repairs_legacy_environments() -> None:
    content = SCRIPT.read_text(encoding="utf-8")

    assert 'python3 -m venv "$venv_dir"' in content
    assert "python3 -m venv --system-site-packages" not in content
    assert "include-system-site-packages = false" in content
    assert "env -u PYTHONPATH PYTHONNOUSERSITE=1" in content
    assert "--upgrade-strategy only-if-needed" in content
    assert '"$venv_dir/bin/python" -m pip check' in content


def test_prepare_always_resolves_the_requested_version() -> None:
    content = SCRIPT.read_text(encoding="utf-8")

    assert "pip_install_args=(install)" in content
    assert '"${pip_install_args[@]}" "$ultralytics_spec"' in content
    assert 'importlib.metadata.version("ultralytics")' in content
    assert 'needs_install="no"' not in content


def test_prepare_refuses_implicit_latest_ultralytics_by_default() -> None:
    # Sin version fijada y sin opt-in explicito, la preparacion NO instala 'latest':
    # falla pidiendo TFG_ULTRALYTICS_SPEC=ultralytics==X.Y.Z (reproducibilidad).
    content = SCRIPT.read_text(encoding="utf-8")

    assert 'spec_is_pinned="no"' in content
    assert "TFG_ALLOW_UNPINNED_ULTRALYTICS" in content
    assert "exit 6" in content


def test_persistent_prepare_service_is_pinned_resumable_and_gpu_isolated() -> None:
    service = SERVICE.read_text(encoding="utf-8")
    wrapper = SERVICE_WRAPPER.read_text(encoding="utf-8")
    renderer = SYSTEMD_RENDERER.read_text(encoding="utf-8")

    assert "User=__TFG_SERVICE_USER__" in service
    assert "Group=__TFG_SERVICE_GROUP__" in service
    assert "WorkingDirectory=__TFG_REPO_ROOT__" in service
    assert 'Environment="HOME=__TFG_SERVICE_HOME__"' in service
    assert "/home/tfgold" not in service
    assert "WantedBy=multi-user.target" in service
    assert "CUDA_VISIBLE_DEVICES=" in service
    assert "TFG_ULTRALYTICS_SPEC=ultralytics==8.4.92" in service
    assert "TFG_YOLO26_NUMPY_SPEC=numpy==1.26.4" in service
    assert '.resolved.numpy == "1.26.4"' in service
    assert "ExecCondition=" in service
    assert ".deps/perception/yolo26n.pt" in service
    assert ".deps/perception/perception-env-lock.json" in service
    assert ".deps/perception/prepared-runtime.json" in service
    assert "ExecStartPost=" in service
    assert "verify_yolo26_prepared_runtime.py" in service
    assert "--expected-numpy 1.26.4" in service
    assert "Restart=on-failure" in service
    assert "RestartPreventExitStatus=2 5 6" in service
    assert 'systemctl enable "$unit"' in wrapper
    assert 'systemctl start --no-block "$unit"' in wrapper
    assert "tfg_verify_installed_systemd_unit_template" in wrapper
    assert "systemd-analyze verify" in renderer
    assert "loginctl enable-linger" not in wrapper
    assert 'source "$repo_root/scripts/lib/systemd_unit_renderer.sh"' in wrapper
    assert 'unit_dir="$(tfg_systemd_unit_dir)"' in wrapper
    assert "tfg_install_systemd_unit_template" in wrapper
    assert "install)" in wrapper


def test_prepare_runtime_verifier_and_unified_monitor_are_wired() -> None:
    verifier = VERIFIER.read_text(encoding="utf-8")
    monitor = MONITOR.read_text(encoding="utf-8")

    assert 'SCHEMA = "tfg.yolo26.prepared-runtime.v1"' in verifier
    assert 'device="cpu"' in verifier
    assert "system_site_packages" in verifier
    assert "CUDA_VISIBLE_DEVICES" in verifier
    assert "tfg-semantic-campaign@${campaign}.service" in monitor
    assert "tfg-semantic-release@${campaign}.service" in monitor
    assert "tfg-yolo26-prepare.service" in monitor
    assert "prepared-runtime.json" in monitor
    assert "--watch" in monitor
    assert "DEV progress:" in monitor
    assert "HOLDOUT progress:" in monitor
    assert "stage_progress" in monitor
    assert "DEV result:" in monitor
    assert "HOLDOUT result:" in monitor
    assert "matrix_summary" in monitor
    assert "Swap:" in monitor


def test_ros_abi_smoke_requires_numpy_one_and_cv_bridge_roundtrip() -> None:
    content = ROS_ABI_SMOKE.read_text(encoding="utf-8")

    assert 'split(".", 1)[0] != "1"' in content
    assert "from cv_bridge import CvBridge" in content
    assert "cv2_to_imgmsg" in content
    assert "imgmsg_to_cv2" in content
    assert "import ultralytics" in content
    assert "import torch" in content
