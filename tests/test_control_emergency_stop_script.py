from __future__ import annotations

import json
import os
import subprocess
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Iterator


REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts/tfg_emergency_stop.sh"


@contextmanager
def response_server(payload: dict[str, object]) -> Iterator[tuple[str, list[str]]]:
    requests: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802 - stdlib callback name
            requests.append(self.path)
            body = json.dumps(payload).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args: object) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", requests
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def run_script(
    *,
    control_url: str,
    gateway_url: str,
    env_overrides: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env.update(
        {
            "TFG_CONTROL_CENTER_URL": control_url,
            "TFG_VOICE_GATEWAY_URL": gateway_url,
            "TFG_CONTROL_CENTER_STATE_PATH": "/dev/null",
            "TFG_GO2_SAFE_STOP_SCRIPT": "/bin/true",
            "TFG_SIM_EMERGENCY_STOP_SCRIPT": "/bin/true",
            "TFG_VOICE_NAV2_STOP_SCRIPT": "/bin/true",
            "TFG_EMERGENCY_LOCAL_STOP_TIMEOUT": "2",
        }
    )
    env.update(env_overrides or {})
    return subprocess.run(
        ["bash", str(SCRIPT)],
        cwd=REPO_ROOT,
        env=env,
        text=True,
        capture_output=True,
        timeout=10,
        check=False,
    )


def test_control_center_simulation_stop_is_primary() -> None:
    payload = {
        "state": {"mode": "SIMULATION"},
        "errors": [],
        "ros_stop_requested": False,
        "physical_stop_confirmed": False,
        "local_shutdown_completed": True,
        "stop_path": "simulation_emergency_script",
    }
    with response_server(payload) as (control_url, requests):
        result = run_script(control_url=control_url, gateway_url="http://127.0.0.1:1")

    assert result.returncode == 0
    assert requests == ["/api/control/emergency-stop"]
    assert "Parada y teardown de simulacion solicitados" in result.stdout


def test_hardware_stop_never_claims_physical_confirmation() -> None:
    payload = {
        "state": {"mode": "HARDWARE_MICRO_LAB"},
        "errors": [],
        "ros_stop_requested": True,
        "physical_stop_confirmed": False,
        "local_shutdown_completed": True,
        "stop_path": "gateway_ros_emergency",
    }
    with response_server(payload) as (control_url, _requests):
        result = run_script(control_url=control_url, gateway_url="http://127.0.0.1:1")

    assert result.returncode == 0
    assert "Solicitud prioritaria de parada despachada" in result.stdout
    assert "no acredita inmovilidad fisica" in result.stdout


def test_gateway_sdk_stop_is_the_bounded_fallback() -> None:
    payload = {
        "emergency_stop": {
            "sdk_stop_dispatched": True,
            "sdk_stop_state": "priority_stop_dispatched",
            "bridge_command_id": "emergency-test-1",
            "direct_zero_twist_published": True,
        }
    }
    with response_server(payload) as (gateway_url, requests):
        result = run_script(control_url="http://127.0.0.1:1", gateway_url=gateway_url)

    assert result.returncode == 0
    assert requests == ["/api/emergency-stop"]
    assert "StopMove prioritario despachado" in result.stdout
    assert "Centro de Control no disponible" in result.stderr


def _write_executable(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")
    path.chmod(0o700)


def test_live_managed_bridge_uses_go2_shutdown_never_simulation(
    tmp_path: Path,
) -> None:
    bridge = subprocess.Popen(
        ["bash", "-c", "exec -a go2_bridge.command_bridge sleep 30"],
        text=True,
    )
    pid_file = tmp_path / "command_bridge.pid"
    pid_file.write_text(f"{bridge.pid}\n", encoding="utf-8")
    state_file = tmp_path / "state.json"
    state_file.write_text(json.dumps({"mode": "IDLE"}), encoding="utf-8")
    go2_marker = tmp_path / "go2-stop.called"
    sim_marker = tmp_path / "sim-stop.called"
    go2_stop = tmp_path / "go2-stop.sh"
    sim_stop = tmp_path / "sim-stop.sh"
    _write_executable(
        go2_stop,
        """#!/usr/bin/env bash
set -euo pipefail
pid="$(head -n 1 "$TFG_GO2_BRIDGE_PID_FILE")"
kill -TERM "$pid"
for _ in $(seq 1 50); do
  kill -0 "$pid" 2>/dev/null || break
  sleep 0.02
done
rm -f "$TFG_GO2_BRIDGE_PID_FILE"
touch "$GO2_STOP_MARKER"
""",
    )
    _write_executable(sim_stop, '#!/usr/bin/env bash\ntouch "$SIM_STOP_MARKER"\n')

    try:
        result = run_script(
            control_url="http://127.0.0.1:1",
            gateway_url="http://127.0.0.1:1",
            env_overrides={
                "TFG_CONTROL_CENTER_STATE_PATH": str(state_file),
                "TFG_GO2_BRIDGE_PID_FILE": str(pid_file),
                "TFG_GO2_SAFE_STOP_SCRIPT": str(go2_stop),
                "TFG_SIM_EMERGENCY_STOP_SCRIPT": str(sim_stop),
                "GO2_STOP_MARKER": str(go2_marker),
                "SIM_STOP_MARKER": str(sim_marker),
            },
        )
    finally:
        if bridge.poll() is None:
            bridge.terminate()
        bridge.wait(timeout=2)

    assert result.returncode == 4, result.stderr
    assert go2_marker.exists()
    assert not sim_marker.exists()
    assert "Cierre local completado" in result.stdout
    assert "No se confirmo un StopMove SDK2" in result.stderr


def test_live_pid_mismatch_fails_closed_without_any_fallback(tmp_path: Path) -> None:
    unrelated = subprocess.Popen(["sleep", "30"], text=True)
    pid_file = tmp_path / "command_bridge.pid"
    pid_file.write_text(f"{unrelated.pid}\n", encoding="utf-8")
    state_file = tmp_path / "state.json"
    state_file.write_text(json.dumps({"mode": "SIMULATION"}), encoding="utf-8")
    go2_marker = tmp_path / "go2-stop.called"
    sim_marker = tmp_path / "sim-stop.called"
    go2_stop = tmp_path / "go2-stop.sh"
    sim_stop = tmp_path / "sim-stop.sh"
    _write_executable(go2_stop, '#!/usr/bin/env bash\ntouch "$GO2_STOP_MARKER"\n')
    _write_executable(sim_stop, '#!/usr/bin/env bash\ntouch "$SIM_STOP_MARKER"\n')

    try:
        result = run_script(
            control_url="http://127.0.0.1:1",
            gateway_url="http://127.0.0.1:1",
            env_overrides={
                "TFG_CONTROL_CENTER_STATE_PATH": str(state_file),
                "TFG_GO2_BRIDGE_PID_FILE": str(pid_file),
                "TFG_GO2_SAFE_STOP_SCRIPT": str(go2_stop),
                "TFG_SIM_EMERGENCY_STOP_SCRIPT": str(sim_stop),
                "GO2_STOP_MARKER": str(go2_marker),
                "SIM_STOP_MARKER": str(sim_marker),
            },
        )
    finally:
        unrelated.terminate()
        unrelated.wait(timeout=2)

    assert result.returncode == 5
    assert not go2_marker.exists()
    assert not sim_marker.exists()
    assert "no pertenece al command bridge" in result.stderr


def test_explicit_simulation_state_allows_simulation_fallback(tmp_path: Path) -> None:
    state_file = tmp_path / "state.json"
    state_file.write_text(json.dumps({"mode": "SIMULATION"}), encoding="utf-8")
    pid_file = tmp_path / "missing-command-bridge.pid"
    sim_marker = tmp_path / "sim-stop.called"
    sim_stop = tmp_path / "sim-stop.sh"
    _write_executable(sim_stop, '#!/usr/bin/env bash\ntouch "$SIM_STOP_MARKER"\n')

    result = run_script(
        control_url="http://127.0.0.1:1",
        gateway_url="http://127.0.0.1:1",
        env_overrides={
            "TFG_CONTROL_CENTER_STATE_PATH": str(state_file),
            "TFG_GO2_BRIDGE_PID_FILE": str(pid_file),
            "TFG_SIM_EMERGENCY_STOP_SCRIPT": str(sim_stop),
            "SIM_STOP_MARKER": str(sim_marker),
        },
    )

    assert result.returncode == 0, result.stderr
    assert sim_marker.exists()
    assert "exclusivamente el stop de movimiento de simulacion" in result.stderr


def test_unmanaged_live_bridge_blocks_simulation_fallback(tmp_path: Path) -> None:
    bridge = subprocess.Popen(
        ["bash", "-c", "exec -a go2_bridge.command_bridge sleep 30"],
        text=True,
    )
    state_file = tmp_path / "state.json"
    state_file.write_text(json.dumps({"mode": "SIMULATION"}), encoding="utf-8")
    sim_marker = tmp_path / "sim-stop.called"
    sim_stop = tmp_path / "sim-stop.sh"
    _write_executable(sim_stop, '#!/usr/bin/env bash\ntouch "$SIM_STOP_MARKER"\n')

    try:
        result = run_script(
            control_url="http://127.0.0.1:1",
            gateway_url="http://127.0.0.1:1",
            env_overrides={
                "TFG_CONTROL_CENTER_STATE_PATH": str(state_file),
                "TFG_GO2_BRIDGE_PID_FILE": str(tmp_path / "missing.pid"),
                "TFG_SIM_EMERGENCY_STOP_SCRIPT": str(sim_stop),
                "SIM_STOP_MARKER": str(sim_marker),
            },
        )
    finally:
        bridge.terminate()
        bridge.wait(timeout=2)

    assert result.returncode == 5
    assert not sim_marker.exists()
    assert "sin un PID gestionado verificable" in result.stderr


def test_missing_state_fails_closed_instead_of_assuming_simulation(
    tmp_path: Path,
) -> None:
    sim_marker = tmp_path / "sim-stop.called"
    sim_stop = tmp_path / "sim-stop.sh"
    _write_executable(sim_stop, '#!/usr/bin/env bash\ntouch "$SIM_STOP_MARKER"\n')

    result = run_script(
        control_url="http://127.0.0.1:1",
        gateway_url="http://127.0.0.1:1",
        env_overrides={
            "TFG_CONTROL_CENTER_STATE_PATH": str(tmp_path / "missing-state.json"),
            "TFG_GO2_BRIDGE_PID_FILE": str(tmp_path / "missing.pid"),
            "TFG_SIM_EMERGENCY_STOP_SCRIPT": str(sim_stop),
            "TFG_SIMULATION_RUNTIME_ROOT": str(tmp_path / "missing-runtime"),
            "SIM_STOP_MARKER": str(sim_marker),
        },
    )

    assert result.returncode == 4
    assert not sim_marker.exists()
    assert "modo anterior es desconocido" in result.stderr


def test_managed_simulation_pid_allows_fallback_without_state(tmp_path: Path) -> None:
    gazebo = subprocess.Popen(
        ["bash", "-c", "exec -a gzserver sleep 30"],
        text=True,
    )
    runtime_dir = tmp_path / "runtime" / "session"
    runtime_dir.mkdir(parents=True)
    (runtime_dir / "pids.env").write_text(
        f"GAZEBO_SERVER_PID={gazebo.pid}\n", encoding="utf-8"
    )
    sim_marker = tmp_path / "sim-stop.called"
    sim_stop = tmp_path / "sim-stop.sh"
    _write_executable(sim_stop, '#!/usr/bin/env bash\ntouch "$SIM_STOP_MARKER"\n')

    try:
        result = run_script(
            control_url="http://127.0.0.1:1",
            gateway_url="http://127.0.0.1:1",
            env_overrides={
                "TFG_CONTROL_CENTER_STATE_PATH": str(tmp_path / "missing-state.json"),
                "TFG_GO2_BRIDGE_PID_FILE": str(tmp_path / "missing.pid"),
                "TFG_SIM_EMERGENCY_STOP_SCRIPT": str(sim_stop),
                "TFG_SIMULATION_RUNTIME_ROOT": str(tmp_path / "runtime"),
                "SIM_STOP_MARKER": str(sim_marker),
            },
        )
    finally:
        gazebo.terminate()
        gazebo.wait(timeout=2)

    assert result.returncode == 0, result.stderr
    assert sim_marker.exists()
    assert "runtime de simulacion gestionado" in result.stderr


def test_local_shutdown_children_do_not_receive_secrets_or_proxy(
    tmp_path: Path,
) -> None:
    state_file = tmp_path / "state.json"
    state_file.write_text(json.dumps({"mode": "IDLE"}), encoding="utf-8")
    go2_env = tmp_path / "go2.env"
    voice_env = tmp_path / "voice.env"
    go2_stop = tmp_path / "go2-stop.sh"
    voice_stop = tmp_path / "voice-stop.sh"
    _write_executable(go2_stop, '#!/bin/sh\nenv | sort >"$GO2_ENV_DUMP"\n')
    _write_executable(voice_stop, '#!/bin/sh\nenv | sort >"$VOICE_ENV_DUMP"\n')

    result = run_script(
        control_url="http://127.0.0.1:1",
        gateway_url="http://127.0.0.1:1",
        env_overrides={
            "TFG_CONTROL_CENTER_STATE_PATH": str(state_file),
            "TFG_GO2_BRIDGE_PID_FILE": str(tmp_path / "missing.pid"),
            "TFG_GO2_SAFE_STOP_SCRIPT": str(go2_stop),
            "TFG_VOICE_NAV2_STOP_SCRIPT": str(voice_stop),
            "GO2_ENV_DUMP": str(go2_env),
            "VOICE_ENV_DUMP": str(voice_env),
            "OPENAI_API_KEY": "must-not-leak",
            "TFG_GO2_AUTHORITY_KEY": "must-not-leak",
            "HTTPS_PROXY": "http://user:password@example.invalid:8080",
        },
    )

    assert result.returncode == 0, result.stderr
    for path in (go2_env, voice_env):
        child_env = path.read_text(encoding="utf-8")
        assert "must-not-leak" not in child_env
        assert "example.invalid" not in child_env
        assert "OPENAI_API_KEY=" not in child_env
        assert "TFG_GO2_AUTHORITY_KEY=" not in child_env
        assert "NO_PROXY=127.0.0.1,localhost,::1" in child_env
