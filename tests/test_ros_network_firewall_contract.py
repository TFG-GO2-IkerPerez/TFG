from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest


REPO = Path(__file__).resolve().parents[1]
CONFIGURE = REPO / "scripts" / "configure_ros_sim_network.sh"
WORKSTATION = REPO / "scripts" / "tfg_ubuntu_workstation.sh"


def _write_executable(path: Path, source: str) -> None:
    path.write_text(source, encoding="utf-8")
    path.chmod(0o755)


def _fake_firewall_environment(tmp_path: Path) -> tuple[dict[str, str], Path]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    ufw_log = tmp_path / "ufw.log"
    ufw_log.touch()

    _write_executable(
        bin_dir / "sudo",
        """#!/usr/bin/env bash
set -euo pipefail
if [[ "${1:-}" == "-n" ]]; then
  shift
fi
if [[ "${1:-}" == "true" ]]; then
  exit 0
fi
exec "$@"
""",
    )
    _write_executable(
        bin_dir / "ufw",
        """#!/usr/bin/env bash
set -euo pipefail
printf 'ufw %s\n' "$*" >>"$UFW_LOG"
if [[ "${1:-}" == "status" ]]; then
  printf 'Status: active\n224.0.0.0/4/udp on lo ALLOW IN Anywhere\n'
fi
""",
    )

    environment = os.environ.copy()
    environment["PATH"] = f"{bin_dir}:{environment['PATH']}"
    environment["UFW_LOG"] = str(ufw_log)
    environment.pop("TFG_SUDO_PASSWORD", None)
    return environment, ufw_log


def _run_configure(
    tmp_path: Path,
    *arguments: str,
    stdin: int | None = None,
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    environment, ufw_log = _fake_firewall_environment(tmp_path)
    result = subprocess.run(
        [str(CONFIGURE), "--interface", "lo", *arguments],
        cwd=REPO,
        env=environment,
        check=False,
        text=True,
        stdin=stdin,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    return result, ufw_log.read_text(encoding="utf-8").splitlines()


@pytest.mark.parametrize("arguments", [(), ("--check-only",)])
def test_default_and_legacy_check_only_never_mutate_ufw(
    tmp_path: Path,
    arguments: tuple[str, ...],
) -> None:
    result, commands = _run_configure(tmp_path, *arguments)

    assert result.returncode == 0
    assert "comprobacion read-only" in result.stdout
    assert commands == ["ufw status"]


def test_apply_firewall_without_noninteractive_confirmation_fails_closed(
    tmp_path: Path,
) -> None:
    result, commands = _run_configure(
        tmp_path,
        "--apply-firewall",
        stdin=subprocess.DEVNULL,
    )

    assert result.returncode != 0
    assert "--apply-firewall --confirm-firewall" in result.stdout + result.stderr
    assert commands == []


def test_confirm_firewall_without_apply_is_rejected(tmp_path: Path) -> None:
    result, commands = _run_configure(tmp_path, "--confirm-firewall")

    assert result.returncode == 2
    assert "exige --apply-firewall" in result.stdout + result.stderr
    assert commands == []


def test_explicit_noninteractive_confirmation_applies_expected_ufw_rules(
    tmp_path: Path,
) -> None:
    result, commands = _run_configure(
        tmp_path,
        "--apply-firewall",
        "--confirm-firewall",
    )

    assert result.returncode == 0
    assert commands == [
        "ufw allow in on lo proto udp to 224.0.0.0/4",
        "ufw allow out on lo proto udp to 224.0.0.0/4",
        "ufw reload",
    ]


def test_workstation_defaults_and_forwarding_are_read_only_by_contract() -> None:
    source = WORKSTATION.read_text(encoding="utf-8")

    assert 'command_name="${1:-validate}"' in source
    assert 'apply_firewall="false"' in source
    assert 'confirm_firewall="false"' in source
    assert "local -a ros_sim_network_args=(--auto --check-only)" in source
    assert "ros_sim_network_args=(--auto --apply-firewall --confirm-firewall)" in source


@pytest.mark.parametrize(
    ("arguments", "expected_error"),
    [
        (("setup", "--apply-firewall"), "exige --apply-firewall --confirm-firewall"),
        (("setup", "--confirm-firewall"), "exige --apply-firewall"),
        (
            ("validate", "--apply-firewall", "--confirm-firewall"),
            "solo son validos con setup o all",
        ),
    ],
)
def test_workstation_rejects_incomplete_or_inapplicable_firewall_authority(
    arguments: tuple[str, ...],
    expected_error: str,
) -> None:
    result = subprocess.run(
        [str(WORKSTATION), *arguments],
        cwd=REPO,
        check=False,
        text=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    assert result.returncode == 1
    assert expected_error in result.stderr
