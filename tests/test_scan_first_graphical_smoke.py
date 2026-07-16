from __future__ import annotations

from pathlib import Path
import shutil
import subprocess


REPO_ROOT = Path(__file__).resolve().parents[1]
SMOKE = REPO_ROOT / "scripts" / "smoke_tfg_control_center_scan_first_graphical.sh"


def _source() -> str:
    return SMOKE.read_text(encoding="utf-8")


def _heredoc_blocks(marker: str) -> list[str]:
    lines = _source().splitlines()
    blocks: list[str] = []
    collecting = False
    current: list[str] = []
    opener = f"<<'{marker}'"
    for line in lines:
        if not collecting and opener in line:
            collecting = True
            current = []
            continue
        if collecting and line == marker:
            blocks.append("\n".join(current) + "\n")
            collecting = False
            continue
        if collecting:
            current.append(line)
    assert not collecting, f"unterminated {marker} heredoc"
    return blocks


def test_smoke_is_simulation_only_and_reserves_skip_for_graphical_prerequisites() -> (
    None
):
    source = _source()

    assert "set -Eeuo pipefail" in source
    assert (
        '"$control_python" -m uvicorn control_center.app:create_app --factory' in source
    )
    assert '--remote-debugging-port="$debug_port"' in source
    assert 'port="${TFG_SCAN_GRAPHICAL_CONTROL_PORT:-8010}"' in source
    assert (
        "current Voice Gateway CORS contract only supports the canonical Control Center port 8010"
        in source
    )
    assert "--disable-web-security" not in source
    assert (
        'browser: { graphical: true, engine: "google-chrome", automation: "cdp" }'
        in source
    )
    assert "skip_graphical_prerequisite" in source
    assert "exit 77" in source
    assert "DISPLAY is not set" in source
    assert "DISPLAY does not point to a usable X11 session" in source
    assert "PrerequisiteUnavailable" not in source
    assert 'check(name, "SKIP")' not in source
    assert "listener_pid_for_port" in source
    assert "A Control Center is already active" not in source
    for assignment in (
        'export TFG_TARGET_MODE="SIMULATION"',
        'export TFG_GO2_REAL_MOTION_ENABLE="0"',
        'export TFG_GO2_REAL_NAV_ENABLE="0"',
        'export TFG_GO2_REAL_ARM_ENABLE="0"',
        'export TFG_GO2_REAL_FULL_ENABLE="0"',
        'export TFG_GO2_ALLOW_SUPERVISED_PUBLISH="0"',
        'export TFG_GO2_BRIDGE_ARMED="0"',
        'export TFG_GO2_BRIDGE_BACKEND="dry_run"',
    ):
        assert assignment in source


def test_smoke_preserves_only_the_expected_promoted_ollama_model() -> None:
    source = _source()

    assert "prepared_semantic_model" in source
    assert 'source "$repo_root/scripts/source_prepared_semantic_env.sh"' in source
    assert "ollama ps 2>/dev/null | awk" in source
    assert "expected_promoted_model_preloaded" in source
    assert '"owned_by_smoke": False' in source
    assert '"cleanup": "preserved"' in source
    assert "not the expected promoted model" in source
    assert "ollama stop" not in source


def test_cleanup_is_bounded_and_only_targets_captured_owned_processes() -> None:
    source = _source()

    assert "same_owned_process" in source
    assert "stat -c '%u' \"/proc/$pid\"" in source
    assert 'process_starttime "$pid"' in source
    assert "runtime-owned.marker" in source
    assert "runtime-pids.tsv" in source
    assert "terminate_captured_runtime_pids" in source
    assert "voice-gateway-hw-release" in source
    assert 'docker rm -f "$owned_container_id"' in source
    assert "ros2 topic echo /odom" in source
    assert "ros2 topic echo /tfg/hri/action_state" in source
    assert 'kill -TERM -- "$target"' in source
    assert 'kill -KILL -- "$target"' in source
    assert '"owned_processes_only": True' in source
    assert "timeout --foreground --kill-after=15s" in source
    assert "trap finalize EXIT" in source
    assert "stop_voice_nav2_demo.sh" not in source
    assert "pkill" not in source
    assert "killall" not in source
    assert "fuser -k" not in source


def test_embedded_python_and_node_blocks_compile() -> None:
    python_blocks = _heredoc_blocks("PY")
    node_blocks = _heredoc_blocks("NODE")

    assert python_blocks
    assert len(node_blocks) == 1
    for index, block in enumerate(python_blocks, start=1):
        compile(block, f"scan_first_graphical_smoke.py#{index}", "exec")

    node = shutil.which("node") or str(Path.home() / ".local/bin/node")
    subprocess.run(
        [node, "--check"],
        input=node_blocks[0],
        text=True,
        check=True,
        cwd=REPO_ROOT,
    )


def test_smoke_has_valid_bash_syntax() -> None:
    subprocess.run(["bash", "-n", str(SMOKE)], check=True, cwd=REPO_ROOT)
