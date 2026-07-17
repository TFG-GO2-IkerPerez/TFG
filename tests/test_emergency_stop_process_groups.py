from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[1]


def _write_executable(path: Path, source: str) -> None:
    path.write_text(source, encoding="utf-8")
    path.chmod(0o755)


def _wait_for_file(path: Path, timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    while not path.is_file() and time.monotonic() < deadline:
        time.sleep(0.02)
    assert path.is_file()


@pytest.mark.parametrize(
    ("stop_name", "pid_name", "command_marker", "hardware"),
    [
        (
            "stop_voice_nav2_demo.sh",
            "HRI_PID",
            "turtlebot_hri_adapter",
            False,
        ),
        (
            "stop_go2_lab_safe_voice.sh",
            "GO2_FRONT_VIDEO_RELAY_PID",
            "go2_front_video_relay",
            True,
        ),
    ],
)
def test_stop_script_terminates_the_complete_owned_process_group(
    tmp_path: Path,
    stop_name: str,
    pid_name: str,
    command_marker: str,
    hardware: bool,
) -> None:
    sandbox = tmp_path / "repo"
    scripts = sandbox / "scripts"
    fake_bin = tmp_path / "bin"
    runtime_dir = sandbox / "var" / "voice_nav2_demo" / "latest"
    go2_run_dir = sandbox / "var" / "go2_lab_safe" / "run"
    scripts.mkdir(parents=True)
    fake_bin.mkdir()
    runtime_dir.mkdir(parents=True)
    go2_run_dir.mkdir(parents=True)

    copied_stop = scripts / stop_name
    _write_executable(copied_stop, (REPO_ROOT / "scripts" / stop_name).read_text())
    _write_executable(scripts / "stop_local_semantic_model.sh", "#!/bin/sh\nexit 0\n")
    _write_executable(fake_bin / "docker", "#!/bin/sh\nexit 0\n")
    _write_executable(fake_bin / "ros2", "#!/bin/sh\nexit 0\n")
    (scripts / "lib").mkdir()
    (scripts / "lib" / "ros2_cli_daemon.sh").write_text(
        "tfg_stop_ros2_cli_daemon() { return 0; }\n", encoding="utf-8"
    )

    pid_file = (go2_run_dir if hardware else runtime_dir) / "pids.env"
    child_pid_file = tmp_path / "child.pid"
    worker = tmp_path / "worker.py"
    worker.write_text(
        "import os, subprocess, time\n"
        "child = subprocess.Popen(['sleep', '30'])\n"
        "open(os.environ['PID_FILE'], 'w').write("
        "os.environ['PID_NAME'] + '=' + str(os.getpid()) + '\\n')\n"
        "open(os.environ['CHILD_PID_FILE'], 'w').write(str(child.pid) + '\\n')\n"
        "while True:\n"
        "    time.sleep(0.05)\n",
        encoding="utf-8",
    )
    supervisor = tmp_path / "supervisor.sh"
    _write_executable(
        supervisor,
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        'setsid "$@" &\n'
        "child=$!\n"
        'wait "$child" || true\n',
    )

    env = os.environ.copy()
    env.update(
        {
            "PATH": f"{fake_bin}:{env['PATH']}",
            "PID_FILE": str(pid_file),
            "PID_NAME": pid_name,
            "CHILD_PID_FILE": str(child_pid_file),
        }
    )
    if hardware:
        env["TFG_TARGET_MODE"] = "HARDWARE"
        (sandbox / "var" / "go2_lab_safe" / "latest_path.txt").write_text(
            str(go2_run_dir), encoding="utf-8"
        )

    leader_pid: int | None = None
    child_pid: int | None = None
    reaper = subprocess.Popen(
        [str(supervisor), sys.executable, str(worker), command_marker], env=env
    )
    try:
        _wait_for_file(pid_file)
        _wait_for_file(child_pid_file)
        leader_pid = int(pid_file.read_text().split("=", 1)[1])
        child_pid = int(child_pid_file.read_text().strip())

        result = subprocess.run(
            [str(copied_stop)],
            cwd=sandbox,
            env=env,
            text=True,
            capture_output=True,
            timeout=12,
            check=False,
        )

        assert result.returncode == 0, result.stderr
        assert reaper.wait(timeout=3) == 0
        deadline = time.monotonic() + 2.0
        while (
            Path(f"/proc/{leader_pid}").exists() or Path(f"/proc/{child_pid}").exists()
        ) and time.monotonic() < deadline:
            time.sleep(0.02)
        assert not Path(f"/proc/{leader_pid}").exists()
        assert not Path(f"/proc/{child_pid}").exists()
    finally:
        if leader_pid is not None and Path(f"/proc/{leader_pid}").exists():
            os.killpg(leader_pid, signal.SIGKILL)
        if reaper.poll() is None:
            reaper.terminate()
            reaper.wait(timeout=3)
