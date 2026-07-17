"""Focused contract checks for the one-click Control Center desktop launcher."""

from pathlib import Path
import os
import subprocess


REPO_ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = REPO_ROOT / "scripts" / "tfg_control_center_desktop.sh"
CANONICAL_LAUNCHER = REPO_ROOT / "scripts" / "tfg_control_center.sh"
V2_INSTALLER = REPO_ROOT / "scripts" / "install_v2_visualizacion_desktop.sh"
V2_SMOKE = REPO_ROOT / "scripts" / "smoke_v2_desktop_launchers.sh"


def test_desktop_launcher_rejects_a_noncanonical_checkout(tmp_path: Path) -> None:
    result = subprocess.run(
        [str(LAUNCHER), str(tmp_path)],
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode != 0
    assert "checkout distinto del lanzador canonico" in result.stderr


def test_desktop_launcher_uses_minimal_environment_boundary() -> None:
    source = LAUNCHER.read_text(encoding="utf-8")

    assert (
        'launcher_repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"'
        in source
    )
    assert 'if [[ "$repo_root" != "$launcher_repo_root" ]]; then' in source
    assert "env -i" in source
    assert '"TFG_DESKTOP_REPO_ROOT=$repo_root"' in source
    assert "bash -c '" in source
    assert "bash -lc '" not in source


def test_desktop_launcher_starts_the_simulation_on_loopback_only() -> None:
    source = LAUNCHER.read_text(encoding="utf-8")

    assert (
        "./scripts/tfg_control_center.sh --host 127.0.0.1 --port 8010 "
        "--start-simulation"
    ) in source
    assert "start-real-safe" not in source
    assert "--dev-reload" not in source
    assert '"TFG_CONTROL_CENTER_HOST=127.0.0.1"' in source
    assert '"TFG_CONTROL_CENTER_PORT=8010"' in source
    assert '"TFG_TARGET_MODE=SIMULATION"' in source


def test_canonical_launcher_owns_the_single_runtime_and_stop_path() -> None:
    source = CANONICAL_LAUNCHER.read_text(encoding="utf-8")

    assert "stop_existing_control_center" in source
    assert "acquire_instance_lock" in source
    assert "control_center.app:create_app" in source
    assert 'kill -TERM -- "-$server_pid"' in source
    assert 'url="http://${url_host}:${port}/control"' in source


def test_canonical_launcher_reports_browser_open_failures_truthfully() -> None:
    source = CANONICAL_LAUNCHER.read_text(encoding="utf-8")

    assert 'if ! xdg-open "$url" >/dev/null 2>&1; then' in source
    assert "xdg-open no pudo abrir el navegador. Abre manualmente: $url" in source


def test_v2_installer_creates_an_executable_canonical_entry(tmp_path: Path) -> None:
    home = tmp_path / "home"
    desktop = home / "Desktop"
    environment = os.environ | {
        "HOME": str(home),
        "XDG_DESKTOP_DIR": str(desktop),
        "PATH": "/usr/bin:/bin",
    }

    installed = subprocess.run(
        [str(V2_INSTALLER)],
        check=False,
        capture_output=True,
        text=True,
        env=environment,
    )
    assert installed.returncode == 0, installed.stderr

    wrapper = home / ".local/bin/tfg-v2/00-centro-control.sh"
    desktop_entry = desktop / "V2 00 Centro de Control.desktop"
    application_entry = (
        home / ".local/share/applications/tfg-v2-V2-00-Centro-de-Control.desktop"
    )
    for path in (wrapper, desktop_entry, application_entry):
        assert path.is_file()
        assert os.access(path, os.X_OK)

    wrapper_source = wrapper.read_text(encoding="utf-8")
    assert f'TFG_DESKTOP_REPO_ROOT="${{TFG_REPO_ROOT:-{REPO_ROOT}}}"' in wrapper_source
    assert wrapper_source.count("TFG_DESKTOP_REPO_ROOT=") == 1
    assert "tfg_control_center_desktop.sh" in wrapper_source
    assert "--dev-reload" not in wrapper_source

    expected_exec = f'Exec="{wrapper}"'
    for path in (desktop_entry, application_entry):
        content = path.read_text(encoding="utf-8")
        assert expected_exec in content
        assert "Terminal=false" in content
        assert "StartupNotify=true" in content

    validated = subprocess.run(
        [str(V2_SMOKE), "--installed"],
        check=False,
        capture_output=True,
        text=True,
        env=environment,
    )
    assert validated.returncode == 0, validated.stderr
