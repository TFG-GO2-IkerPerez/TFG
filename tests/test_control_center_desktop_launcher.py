"""Focused contract checks for the one-click Control Center desktop launcher."""

from pathlib import Path
import subprocess


REPO_ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = REPO_ROOT / "scripts" / "tfg_control_center_desktop.sh"
CANONICAL_LAUNCHER = REPO_ROOT / "scripts" / "tfg_control_center.sh"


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


def test_desktop_launcher_pins_the_loopback_control_url() -> None:
    source = LAUNCHER.read_text(encoding="utf-8")

    assert "./scripts/tfg_control_center.sh --host 127.0.0.1 --port 8010" in source
    assert "--start-simulation" not in source
    assert "start-real-safe" not in source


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
