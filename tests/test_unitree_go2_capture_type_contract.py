from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
RECORDER = REPO_ROOT / "scripts" / "record_go2_lab_observability.sh"


def _write_executable(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")
    path.chmod(0o755)


def _capture_env(tmp_path: Path, *, interface_available: bool) -> dict[str, str]:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    invocation_log = tmp_path / "invocations.log"
    setup_log = tmp_path / "setup.log"
    _write_executable(
        fake_bin / "ip",
        "#!/usr/bin/env bash\n" '[[ "$*" == "link show dev fake0" ]]\n',
    )
    _write_executable(
        fake_bin / "ros2",
        "#!/usr/bin/env bash\n"
        'printf "ros2 %s\\n" "$*" >>"$TFG_TEST_INVOCATION_LOG"\n'
        'if [[ "$*" == "interface show unitree_go/msg/LowState" ]]; then\n'
        f"  exit {0 if interface_available else 1}\n"
        "fi\n"
        'if [[ "$*" == "topic list" ]]; then\n'
        '  printf "/lowstate\\n"\n'
        "  exit 0\n"
        "fi\n"
        "exit 2\n",
    )
    unitree_setup = tmp_path / "unitree-setup.bash"
    unitree_setup.write_text(
        'printf "setup\\n" >>"$TFG_TEST_SETUP_LOG"\n', encoding="utf-8"
    )
    lab_env = tmp_path / "ros-lab.env"
    lab_env.write_text(f'export PATH="{fake_bin}:$PATH"\n', encoding="utf-8")
    env = os.environ.copy()
    env.update(
        {
            "PATH": f"{fake_bin}:{env['PATH']}",
            "PYTHON": sys.executable,
            "TFG_ROS_LAB_ENV": str(lab_env),
            "TFG_UNITREE_ROS2_SETUP": str(unitree_setup),
            "TFG_GO2_SELECTED_TOPICS_FILE": str(tmp_path / "selected.txt"),
            "TFG_TEST_INVOCATION_LOG": str(invocation_log),
            "TFG_TEST_SETUP_LOG": str(setup_log),
        }
    )
    return env


def _run_recorder(
    tmp_path: Path, *, interface_available: bool
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(RECORDER), "--interface", "fake0", "--dry-run"],
        cwd=REPO_ROOT,
        env=_capture_env(tmp_path, interface_available=interface_available),
        text=True,
        capture_output=True,
        timeout=15,
        check=False,
    )


def test_live_recorder_loads_official_types_before_discovering_topics(
    tmp_path: Path,
) -> None:
    result = _run_recorder(tmp_path, interface_available=True)

    assert result.returncode == 0, result.stderr
    assert (tmp_path / "setup.log").read_text(encoding="utf-8") == "setup\n"
    assert (tmp_path / "invocations.log").read_text(encoding="utf-8").splitlines() == [
        "ros2 interface show unitree_go/msg/LowState",
        "ros2 topic list",
    ]
    assert (tmp_path / "selected.txt").read_text(encoding="utf-8") == "/lowstate\n"


def test_live_recorder_fails_closed_before_topic_discovery_without_low_state_type(
    tmp_path: Path,
) -> None:
    result = _run_recorder(tmp_path, interface_available=False)

    assert result.returncode == 1
    assert (
        "Faltan los tipos oficiales Unitree: unitree_go/msg/LowState" in result.stderr
    )
    assert "Compila el workspace Unitree CycloneDDS" in result.stderr
    assert (tmp_path / "setup.log").read_text(encoding="utf-8") == "setup\n"
    assert (tmp_path / "invocations.log").read_text(encoding="utf-8").splitlines() == [
        "ros2 interface show unitree_go/msg/LowState"
    ]
