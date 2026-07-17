from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest


REPO_ROOT = Path(__file__).resolve().parents[1]


def _write_executable(path: Path, source: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source, encoding="utf-8")
    path.chmod(0o755)


def _copy(repo: Path, relative: str) -> None:
    target = repo / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(REPO_ROOT / relative, target)


@pytest.fixture
def isolated_readiness_repo(tmp_path: Path) -> tuple[Path, dict[str, str]]:
    repo = tmp_path / "repo"
    for relative in (
        "scripts/go2_lab_static_readiness.sh",
        "scripts/run_go2_command_bridge.sh",
        "config/lab/go2_real_adapter_contract.json",
        "config/perception/yolo26.yaml",
        "ros2_ws/src/bridges/go2_bridge/go2_bridge/action_state_adapter.py",
        "ros2_ws/src/bridges/go2_bridge/go2_bridge/action_state_adapter_node.py",
        "ros2_ws/src/bridges/perception_bridge/launch/perception_bridge.launch.py",
        "ros2_ws/src/bridges/perception_bridge/perception_bridge/contracts.py",
        "ros2_ws/src/bridges/perception_bridge/perception_bridge/scan_gate.py",
        "ros2_ws/src/bridges/perception_bridge/perception_bridge/yolo26_perception_node.py",
    ):
        _copy(repo, relative)

    cyclonedds = tmp_path / "cyclonedds.xml"
    cyclonedds.write_text(
        "<CycloneDDS><Domain><General><Interfaces>"
        '<NetworkInterface name="lo"/>'
        "</Interfaces></General></Domain></CycloneDDS>\n",
        encoding="utf-8",
    )
    marker_dir = tmp_path / "markers"
    marker_dir.mkdir()
    _write_executable(
        repo / "scripts/source_unitree_go2_env.sh",
        """#!/usr/bin/env bash
export RMW_IMPLEMENTATION=rmw_cyclonedds_cpp
export CYCLONEDDS_URI="file://$TFG_TEST_CYCLONEDDS"
export TFG_UNITREE_ROS2_SETUP_LOADED=fixture
""",
    )
    _write_executable(
        repo / "scripts/preflight_go2_ethernet.sh",
        """#!/usr/bin/env bash
touch "$TFG_TEST_MARKERS/preflight-called"
exit 97
""",
    )
    _write_executable(
        repo / "scripts/probe_go2_observability.sh",
        """#!/usr/bin/env bash
touch "$TFG_TEST_MARKERS/probe-called"
exit 98
""",
    )
    _write_executable(
        repo / "tools/go2_webrtc_preflight.py",
        """#!/usr/bin/env python3
import json
print(json.dumps({"activation_effect": "none", "fixture": True}))
""",
    )

    fake_bin = tmp_path / "fake-bin"
    command_log = marker_dir / "commands.log"
    _write_executable(
        fake_bin / "ip",
        """#!/usr/bin/env bash
printf 'ip %s\n' "$*" >>"$TFG_TEST_COMMAND_LOG"
case "$*" in
  "link show lo") exit 0 ;;
  "-brief addr show lo") printf 'lo UNKNOWN 192.168.123.2/24\n'; exit 0 ;;
  "-4 addr show dev lo") printf 'inet 192.168.123.2/24 scope global lo\n'; exit 0 ;;
  "-brief link") printf 'lo UNKNOWN\n'; exit 0 ;;
esac
exit 1
""",
    )
    _write_executable(
        fake_bin / "ping",
        """#!/usr/bin/env bash
printf 'ping %s\n' "$*" >>"$TFG_TEST_COMMAND_LOG"
touch "$TFG_TEST_MARKERS/ping-called"
exit 99
""",
    )
    contract = json.loads(
        (repo / "config/lab/go2_real_adapter_contract.json").read_text(encoding="utf-8")
    )
    listed_topics = sorted(
        set(contract["observed_read_only_topics"])
        | set(contract["control_candidates_for_bridge"])
        | {
            "/tfg/hri/action_state",
            "/tfg/perception/detections",
            "/tfg/perception/health",
            "/scan",
        }
    )
    topics_output = "\\n".join(listed_topics)
    _write_executable(
        fake_bin / "ros2",
        f"""#!/usr/bin/env bash
printf 'ros2 %s\\n' "$*" >>"$TFG_TEST_COMMAND_LOG"
case "$*" in
  "topic list") printf '%s\\n' '{topics_output}' ;;
  "node list") printf '/fixture_read_only_node\\n' ;;
  "topic info -v "*) exit 0 ;;
  *) exit 1 ;;
esac
""",
    )
    _write_executable(
        fake_bin / "timeout",
        """#!/usr/bin/env bash
while (($#)); do
  case "$1" in
    -s|-k) shift 2 ;;
    --kill-after=*) shift ;;
    --) shift; break ;;
    -*) shift ;;
    *) shift; break ;;
  esac
done
exec "$@"
""",
    )

    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(
        ["git", "config", "user.email", "tests@example.invalid"],
        cwd=repo,
        check=True,
    )
    subprocess.run(
        ["git", "config", "user.name", "Static Readiness Tests"],
        cwd=repo,
        check=True,
    )
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "fixture"], cwd=repo, check=True)

    env = os.environ.copy()
    for name in tuple(env):
        if name.startswith("TFG_GO2_REAL_"):
            env.pop(name)
    for name in (
        "TFG_GO2_ALLOW_SUPERVISED_PUBLISH",
        "TFG_GO2_BRIDGE_ARMED",
        "TFG_TARGET_MODE",
    ):
        env.pop(name, None)
    env.update(
        {
            "PATH": f"{fake_bin}{os.pathsep}{env['PATH']}",
            "PYTHON": sys.executable,
            "TFG_ROS_LAB_ENV": str(tmp_path / "missing-ros-lab.env"),
            "TFG_GO2_COMMAND_TRANSPORT": "audit_log",
            "TFG_TEST_CYCLONEDDS": str(cyclonedds),
            "TFG_TEST_MARKERS": str(marker_dir),
            "TFG_TEST_COMMAND_LOG": str(command_log),
        }
    )
    return repo, env


def _run(
    repo: Path, env: dict[str, str], *args: str
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(repo / "scripts/go2_lab_static_readiness.sh"), *args],
        cwd=repo,
        env=env,
        text=True,
        capture_output=True,
        timeout=20,
        check=False,
    )


def _latest_report(repo: Path) -> dict[str, object]:
    return json.loads(
        (repo / "var/go2_lab_safe/static_readiness_latest.json").read_text(
            encoding="utf-8"
        )
    )


def test_strict_disabled_actions_never_call_preflight_ping_or_probe(
    isolated_readiness_repo: tuple[Path, dict[str, str]],
) -> None:
    repo, env = isolated_readiness_repo

    result = _run(
        repo,
        env,
        "--interface",
        "lo",
        "--no-preflight",
        "--no-ping",
        "--no-probe",
    )

    assert result.returncode == 0, result.stdout + result.stderr
    markers = Path(env["TFG_TEST_MARKERS"])
    assert not (markers / "preflight-called").exists()
    assert not (markers / "ping-called").exists()
    assert not (markers / "probe-called").exists()
    report = _latest_report(repo)
    assert report["activation_effect"] == "none"
    assert report["audit_options"] == {
        "preflight_enabled": False,
        "ping_enabled": False,
        "probe_enabled": False,
        "strict_no_preflight_ping_probe": True,
    }
    assert report["local_contracts"] == {
        "real_flags_fail_closed": "PASS",
        "managed_signed_action_state_adapter": "PASS",
        "scan_first_perception": "PASS",
    }
    local_evidence = json.loads(
        next(
            (repo / "var/go2_lab_safe").glob("static_readiness_*/local_contracts.json")
        ).read_text(encoding="utf-8")
    )
    assert local_evidence["required_first_lab_topics"] == [
        "/tfg/hri/action_state",
        "/tfg/perception/detections",
        "/tfg/perception/health",
        "/scan",
    ]


@pytest.mark.parametrize(
    "args",
    [
        ("--configure", "--no-preflight"),
        ("--no-preflight", "--configure"),
        ("--open-ufw", "--no-open-ufw"),
        ("--no-open-ufw", "--open-ufw"),
    ],
)
def test_contradictory_flags_fail_before_any_runtime_check(
    isolated_readiness_repo: tuple[Path, dict[str, str]], args: tuple[str, ...]
) -> None:
    repo, env = isolated_readiness_repo

    result = _run(repo, env, *args)

    assert result.returncode == 2
    assert "incompatibles" in result.stderr
    assert not Path(env["TFG_TEST_COMMAND_LOG"]).exists()
    assert not (repo / "var").exists()


@pytest.mark.parametrize(
    ("name", "value", "message"),
    [
        ("TFG_GO2_REAL_MOTION_ENABLE", "1", "REAL_MOTION_ENABLE"),
        ("TFG_GO2_REAL_NAV_ENABLE", "yes", "REAL_NAV_ENABLE"),
        ("TFG_GO2_REAL_EXPERIMENTAL_ENABLE", "typo", "REAL_EXPERIMENTAL_ENABLE"),
        ("TFG_GO2_ALLOW_SUPERVISED_PUBLISH", "1", "ALLOW_SUPERVISED_PUBLISH"),
        ("TFG_GO2_BRIDGE_ARMED", "true", "BRIDGE_ARMED"),
        ("TFG_GO2_COMMAND_TRANSPORT", "ros2_topic", "COMMAND_TRANSPORT"),
        ("TFG_TARGET_MODE", "HARDWARE_FULL_LAB", "perfil actuante"),
    ],
)
def test_every_real_enable_path_fails_closed_before_ros_or_network(
    isolated_readiness_repo: tuple[Path, dict[str, str]],
    name: str,
    value: str,
    message: str,
) -> None:
    repo, base_env = isolated_readiness_repo
    env = {**base_env, name: value}

    result = _run(
        repo,
        env,
        "--no-preflight",
        "--no-ping",
        "--no-probe",
    )

    assert result.returncode == 2
    assert message in result.stderr
    assert not Path(env["TFG_TEST_COMMAND_LOG"]).exists()
    assert not (repo / "var").exists()


def test_non_exported_real_flag_from_lab_env_also_fails_closed(
    isolated_readiness_repo: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    repo, base_env = isolated_readiness_repo
    lab_env = tmp_path / "unsafe-lab.env"
    lab_env.write_text("TFG_GO2_REAL_ARM_ENABLE=1\n", encoding="utf-8")
    env = {**base_env, "TFG_ROS_LAB_ENV": str(lab_env)}

    result = _run(
        repo,
        env,
        "--no-preflight",
        "--no-ping",
        "--no-probe",
    )

    assert result.returncode == 2
    assert "TFG_GO2_REAL_ARM_ENABLE" in result.stderr
    assert not Path(env["TFG_TEST_COMMAND_LOG"]).exists()
    assert not (repo / "var").exists()


def test_managed_signed_adapter_contract_drift_fails_the_readiness(
    isolated_readiness_repo: tuple[Path, dict[str, str]],
) -> None:
    repo, env = isolated_readiness_repo
    adapter = repo / "ros2_ws/src/bridges/go2_bridge/go2_bridge/action_state_adapter.py"
    source = adapter.read_text(encoding="utf-8")
    adapter.write_text(
        source.replace(
            'ACTION_STATE_SOURCE = "go2_bridge.authenticated_action_state"',
            'ACTION_STATE_SOURCE = "untrusted.fixture"',
        ),
        encoding="utf-8",
    )

    result = _run(
        repo,
        env,
        "--interface",
        "lo",
        "--no-preflight",
        "--no-ping",
        "--no-probe",
    )

    assert result.returncode == 1
    assert "action_state source no autenticado" in result.stdout + result.stderr
    report = _latest_report(repo)
    assert report["status"] == "FAIL"
    assert report["local_contracts"]["managed_signed_action_state_adapter"] == "MISSING"


def test_scan_first_perception_topic_drift_fails_the_readiness(
    isolated_readiness_repo: tuple[Path, dict[str, str]],
) -> None:
    repo, env = isolated_readiness_repo
    config = repo / "config/perception/yolo26.yaml"
    source = config.read_text(encoding="utf-8")
    config.write_text(
        source.replace("scan: /scan", "scan: /unsafe_scan"), encoding="utf-8"
    )

    result = _run(
        repo,
        env,
        "--interface",
        "lo",
        "--no-preflight",
        "--no-ping",
        "--no-probe",
    )

    assert result.returncode == 1
    assert (
        "topics primarios de percepcion no son los orbitales"
        in result.stdout + result.stderr
    )
    report = _latest_report(repo)
    assert report["status"] == "FAIL"
    assert report["local_contracts"]["scan_first_perception"] == "MISSING"
