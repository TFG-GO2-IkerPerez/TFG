from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
STOP_SCRIPT = REPO_ROOT / "scripts/stop_go2_lab_safe_voice.sh"


def _write_executable(path: Path, source: str) -> None:
    path.write_text(source, encoding="utf-8")
    path.chmod(0o755)


def test_host_stop_waits_for_managed_bridge_final_exit(tmp_path: Path) -> None:
    sandbox = tmp_path / "repo"
    scripts = sandbox / "scripts"
    fake_bin = tmp_path / "bin"
    scripts.mkdir(parents=True)
    fake_bin.mkdir()

    copied_stop = scripts / STOP_SCRIPT.name
    _write_executable(copied_stop, STOP_SCRIPT.read_text(encoding="utf-8"))
    _write_executable(scripts / "stop_local_semantic_model.sh", "#!/bin/sh\nexit 0\n")
    _write_executable(fake_bin / "docker", "#!/bin/sh\nexit 0\n")

    fake_bridge = tmp_path / "fake_bridge.py"
    fake_bridge.write_text(
        "import signal, sys, time\n"
        "def stop(_signum, _frame):\n"
        "    time.sleep(0.3)\n"
        "    raise SystemExit(0)\n"
        "signal.signal(signal.SIGTERM, stop)\n"
        "while True:\n"
        "    time.sleep(0.05)\n",
        encoding="utf-8",
    )
    pid_file = tmp_path / "command_bridge.pid"
    supervisor = tmp_path / "supervisor.sh"
    _write_executable(
        supervisor,
        "#!/usr/bin/env bash\n"
        "set -u\n"
        '"$1" "$2" go2_bridge.command_bridge &\n'
        "child=$!\n"
        'printf "%s\\n" "$child" >"$3"\n'
        'wait "$child"\n'
        'rm -f "$3"\n',
    )
    parent = subprocess.Popen(
        [str(supervisor), sys.executable, str(fake_bridge), str(pid_file)]
    )
    try:
        deadline = time.monotonic() + 3.0
        while not pid_file.is_file() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert pid_file.is_file()

        env = os.environ.copy()
        env.update(
            {
                "PATH": f"{fake_bin}:{env['PATH']}",
                "TFG_GO2_BRIDGE_PID_FILE": str(pid_file),
                "TFG_GO2_BRIDGE_SHUTDOWN_TIMEOUT": "3",
            }
        )
        started = time.monotonic()
        result = subprocess.run(
            [str(copied_stop)],
            cwd=sandbox,
            env=env,
            text=True,
            capture_output=True,
            timeout=6,
            check=False,
        )
        elapsed = time.monotonic() - started

        assert result.returncode == 0, result.stderr
        assert elapsed >= 0.25
        assert "shutdown final" in result.stdout
        assert "No such file or directory" not in result.stderr
        assert parent.wait(timeout=2) == 0
        assert not pid_file.exists()
    finally:
        if parent.poll() is None:
            parent.terminate()
            parent.wait(timeout=2)


def test_host_stop_only_recovers_residuals_from_hardware_session(
    tmp_path: Path,
) -> None:
    sandbox = tmp_path / "repo"
    scripts = sandbox / "scripts"
    fake_bin = tmp_path / "bin"
    scripts.mkdir(parents=True)
    fake_bin.mkdir()

    copied_stop = scripts / STOP_SCRIPT.name
    _write_executable(copied_stop, STOP_SCRIPT.read_text(encoding="utf-8"))
    _write_executable(scripts / "stop_local_semantic_model.sh", "#!/bin/sh\nexit 0\n")
    _write_executable(fake_bin / "docker", "#!/bin/sh\nexit 0\n")

    worker_source = (
        "import signal, time\n"
        "signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(SystemExit(0)))\n"
        "while True:\n"
        "    time.sleep(0.05)\n"
    )
    base_env = os.environ.copy()
    protected = subprocess.Popen(
        [sys.executable, "-c", worker_source, "go2_front_video_relay"],
        env=base_env,
    )
    hardware_env = base_env | {"TFG_TARGET_MODE": "HARDWARE"}
    managed_residual = subprocess.Popen(
        [sys.executable, "-c", worker_source, "go2_front_video_relay"],
        env=hardware_env,
    )
    try:
        env = base_env | {
            "PATH": f"{fake_bin}:{base_env['PATH']}",
            "TFG_GO2_BRIDGE_PID_FILE": str(tmp_path / "missing-bridge.pid"),
            "TFG_GO2_PROCESS_SHUTDOWN_TIMEOUT": "2",
        }
        result = subprocess.run(
            [str(copied_stop)],
            cwd=sandbox,
            env=env,
            text=True,
            capture_output=True,
            timeout=5,
            check=False,
        )

        assert result.returncode == 0, result.stderr
        assert managed_residual.wait(timeout=2) == 0
        assert protected.poll() is None
        assert "residuo HARDWARE" in result.stdout
        assert "pkill" not in copied_stop.read_text(encoding="utf-8")
    finally:
        for process in (managed_residual, protected):
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=2)


def test_host_stop_fails_when_compose_cannot_confirm_requested_stop(
    tmp_path: Path,
) -> None:
    sandbox = tmp_path / "repo"
    scripts = sandbox / "scripts"
    fake_bin = tmp_path / "bin"
    scripts.mkdir(parents=True)
    fake_bin.mkdir()

    copied_stop = scripts / STOP_SCRIPT.name
    _write_executable(copied_stop, STOP_SCRIPT.read_text(encoding="utf-8"))
    _write_executable(scripts / "stop_local_semantic_model.sh", "#!/bin/sh\nexit 0\n")
    _write_executable(fake_bin / "docker", "#!/bin/sh\nexit 1\n")

    env = os.environ.copy()
    env.update(
        {
            "PATH": f"{fake_bin}:{env['PATH']}",
            "TFG_GO2_BRIDGE_PID_FILE": str(tmp_path / "missing-bridge.pid"),
        }
    )
    result = subprocess.run(
        [str(copied_stop)],
        cwd=sandbox,
        env=env,
        text=True,
        capture_output=True,
        timeout=5,
        check=False,
    )

    assert result.returncode == 1
    assert "Docker Compose no confirmo la parada solicitada" in result.stderr
    assert "no confirmo la salida de todos los procesos gestionados" in result.stderr
    assert (
        "Procesos gestionados del host verificados como detenidos" not in result.stdout
    )
