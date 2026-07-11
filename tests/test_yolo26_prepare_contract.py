from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "prepare_yolo26_perception.sh"


def test_prepare_installs_ultralytics_through_explicit_spec_and_lockfile() -> None:
    content = SCRIPT.read_text(encoding="utf-8")

    assert "TFG_ULTRALYTICS_SPEC" in content
    assert "TFG_ULTRALYTICS_SPEC:-ultralytics==8.4.92" in content
    assert '"${pip_install_args[@]}" "$ultralytics_spec"' in content
    assert "perception-python.lock.txt" in content
    assert "perception-env-lock.json" in content
    assert "requested_ultralytics_spec" in content
    assert "pip install --upgrade ultralytics" not in content
    assert "pip install --upgrade pip" not in content


def test_prepare_requires_explicit_flag_for_dependency_upgrades() -> None:
    content = SCRIPT.read_text(encoding="utf-8")

    assert "--upgrade-deps" in content
    assert 'upgrade_deps="no"' in content
    assert "pip_install_args+=(--upgrade)" in content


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
