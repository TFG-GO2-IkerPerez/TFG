from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
PREFLIGHT = REPO_ROOT / "scripts/preflight_go2_ethernet.sh"
BOOTSTRAP_COMMON = REPO_ROOT / "scripts/lib/bootstrap_common.sh"


def _write_executable(path: Path, source: str) -> None:
    path.write_text(source, encoding="utf-8")
    path.chmod(0o755)


def _preflight_sandbox(tmp_path: Path) -> tuple[Path, Path, Path]:
    root = tmp_path / "repo"
    scripts = root / "scripts"
    fake_bin = tmp_path / "bin"
    scripts.mkdir(parents=True)
    (scripts / "lib").mkdir()
    fake_bin.mkdir()
    shutil.copy2(PREFLIGHT, scripts / PREFLIGHT.name)
    shutil.copy2(BOOTSTRAP_COMMON, scripts / "lib/bootstrap_common.sh")
    _write_executable(
        scripts / "source_unitree_go2_env.sh",
        "#!/usr/bin/env bash\nexport TFG_UNITREE_ROS2_SETUP_LOADED=fake-unitree\n",
    )
    _write_executable(scripts / "doctor_ros_lab_network.sh", "#!/bin/sh\nexit 0\n")
    _write_executable(
        fake_bin / "ip",
        """#!/bin/sh
printf 'ip %s\\n' "$*" >>"$TFG_TEST_CALL_LOG"
if [ "$1" = addr ] && [ "$2" = add ]; then
  printf '%s\\n' "$3" >"$TFG_TEST_IP_STATE"
  exit 0
fi
if [ "$1" = addr ] && [ "$2" = del ]; then
  rm -f "$TFG_TEST_IP_STATE"
  exit 0
fi
if [ "$1" = -o ] && [ "$2" = -4 ]; then
  if [ -s "$TFG_TEST_IP_STATE" ]; then
    printf '2: fake0    inet %s scope global fake0\\n' "$(cat "$TFG_TEST_IP_STATE")"
  fi
  exit 0
fi
case "$1:$2" in
  link:show) exit 0 ;;
  -o:link) echo '2: fake0: <BROADCAST,MULTICAST> mtu 1500 state DOWN' ;;
  -brief:addr) echo 'fake0 DOWN 192.0.2.10/24' ;;
  neigh:show) exit 0 ;;
  -brief:link) echo 'fake0 DOWN' ;;
esac
exit 0
""",
    )
    _write_executable(
        fake_bin / "timeout",
        """#!/bin/sh
while [ "$#" -gt 0 ]; do
  case "$1" in
    ros2) exec "$@" ;;
    -s|-k) shift 2 ;;
    *) shift ;;
  esac
done
exit 0
""",
    )
    _write_executable(
        fake_bin / "ros2",
        """#!/bin/sh
printf 'ros2 domain=%s %s\\n' "$ROS_DOMAIN_ID" "$*" >>"$TFG_TEST_CALL_LOG"
case "$1" in
  topic) echo /go2/test_topic ;;
  node) echo /go2/test_node ;;
esac
""",
    )
    _write_executable(
        fake_bin / "ping",
        '#!/bin/sh\nprintf \'ping %s\\n\' "$*" >>"$TFG_TEST_CALL_LOG"\nexit 1\n',
    )
    _write_executable(
        fake_bin / "ufw",
        """#!/bin/sh
printf 'ufw %s\\n' "$*" >>"$TFG_TEST_CALL_LOG"
case "$1" in
  allow) echo 'Rule added' ;;
  --force) echo 'Rule deleted' ;;
  reload) echo 'Firewall reloaded' ;;
esac
""",
    )
    _write_executable(
        fake_bin / "sudo",
        '#!/bin/sh\nwhile [ "${1#-}" != "$1" ]; do shift; done\nexec "$@"\n',
    )
    return root, fake_bin, scripts / PREFLIGHT.name


def _run_preflight(
    root: Path, fake_bin: Path, script: Path, call_log: Path, *args: str
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env.update(
        {
            "PATH": f"{fake_bin}:{env['PATH']}",
            "TFG_TEST_CALL_LOG": str(call_log),
            "TFG_TEST_IP_STATE": str(call_log.with_suffix(".ip-state")),
            "TFG_GO2_ROBOT_IPS": "",
        }
    )
    return subprocess.run(
        ["bash", str(script), *args],
        cwd=root,
        env=env,
        text=True,
        capture_output=True,
        timeout=10,
        check=False,
    )


def test_preflight_audit_mode_never_mutates_nic_or_ufw_and_propagates_domain(
    tmp_path: Path,
) -> None:
    root, fake_bin, script = _preflight_sandbox(tmp_path)
    call_log = tmp_path / "calls.log"

    result = _run_preflight(
        root,
        fake_bin,
        script,
        call_log,
        "--interface",
        "fake0",
        "--no-host-cidr",
        "--domain",
        "42",
        "--timeout",
        "1",
    )

    assert result.returncode in {0, 2}, result.stderr
    calls = call_log.read_text(encoding="utf-8")
    assert "ip link set" not in calls
    assert "ip addr add" not in calls
    assert "ufw " not in calls
    assert "ros2 domain=42 topic list" in calls
    assert "ros2 domain=42 node list" in calls
    assert "Auditoria read-only" in result.stdout


def test_preflight_rejects_domain_outside_ros2_range_before_host_probes(
    tmp_path: Path,
) -> None:
    root, fake_bin, script = _preflight_sandbox(tmp_path)
    call_log = tmp_path / "calls.log"

    result = _run_preflight(
        root,
        fake_bin,
        script,
        call_log,
        "--interface",
        "fake0",
        "--domain",
        "233",
    )

    assert result.returncode == 2
    assert "ROS_DOMAIN_ID debe ser un entero entre 0 y 232" in result.stderr
    assert not call_log.exists()


def test_preflight_explicit_changes_write_atomic_manifest_and_restore_idempotently(
    tmp_path: Path,
) -> None:
    root, fake_bin, script = _preflight_sandbox(tmp_path)
    call_log = tmp_path / "calls.log"
    manifest = tmp_path / "changes" / "go2.json"

    configured = _run_preflight(
        root,
        fake_bin,
        script,
        call_log,
        "--interface",
        "fake0",
        "--host-cidr",
        "192.168.123.51/24",
        "--domain",
        "7",
        "--timeout",
        "1",
        "--configure",
        "--open-ufw",
        "--manifest",
        str(manifest),
    )

    assert configured.returncode in {0, 2}, configured.stderr
    payload = json.loads(manifest.read_text(encoding="utf-8"))
    assert payload["schema"] == "tfg.go2-ethernet-preflight-changes.v1"
    assert payload["interface"] == "fake0"
    assert payload["host_cidr"] == "192.168.123.51/24"
    assert payload["changes"]["interface_brought_up"] is True
    assert payload["changes"]["host_cidr_added"] is True
    assert set(payload["changes"]["ufw_rules_added"]) == {
        "multicast-in",
        "multicast-out",
        "robot-in",
        "robot-out",
    }
    configured_calls = call_log.read_text(encoding="utf-8")
    assert "ip link set fake0 up" in configured_calls
    assert "ip addr add 192.168.123.51/24 dev fake0" in configured_calls
    assert configured_calls.count("ufw allow") == 4

    restored = _run_preflight(
        root, fake_bin, script, call_log, "--restore", str(manifest)
    )

    assert restored.returncode == 0, restored.stderr
    restored_calls = call_log.read_text(encoding="utf-8")
    assert "ip addr del 192.168.123.51/24 dev fake0" in restored_calls
    assert "ip link set fake0 down" in restored_calls
    assert restored_calls.count("ufw --force delete allow") == 4
    assert json.loads(manifest.read_text(encoding="utf-8"))["restored"] is True

    repeated = _run_preflight(
        root, fake_bin, script, call_log, "--restore", str(manifest)
    )

    assert repeated.returncode == 0, repeated.stderr
    assert call_log.read_text(encoding="utf-8") == restored_calls
    assert "ya estaba restaurado" in repeated.stdout


def test_preflight_restores_nic_only_manifest_without_host_cidr(tmp_path: Path) -> None:
    root, fake_bin, script = _preflight_sandbox(tmp_path)
    call_log = tmp_path / "calls.log"
    manifest = tmp_path / "changes" / "nic-only.json"

    configured = _run_preflight(
        root,
        fake_bin,
        script,
        call_log,
        "--interface",
        "fake0",
        "--no-host-cidr",
        "--timeout",
        "1",
        "--configure",
        "--manifest",
        str(manifest),
    )

    assert configured.returncode in {0, 2}, configured.stderr
    payload = json.loads(manifest.read_text(encoding="utf-8"))
    assert payload["host_cidr"] == ""
    assert payload["changes"]["host_cidr_added"] is False

    restored = _run_preflight(
        root, fake_bin, script, call_log, "--restore", str(manifest)
    )

    assert restored.returncode == 0, restored.stderr
    assert "ip link set fake0 down" in call_log.read_text(encoding="utf-8")
    assert json.loads(manifest.read_text(encoding="utf-8"))["restored"] is True
