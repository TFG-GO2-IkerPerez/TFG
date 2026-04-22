#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
output_dir="$repo_root/var/host_audit/latest"
mkdir -p "$output_dir"

python3 - "$output_dir" <<'PY'
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
from pathlib import Path


def run(command: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def detail_from(result: subprocess.CompletedProcess[str]) -> str:
    text = (result.stdout or result.stderr).strip()
    return text or "<sin salida>"


def append_check(checks: list[dict[str, str]], name: str, status: str, detail: str) -> None:
    checks.append({"name": name, "status": status, "detail": detail})


def sudo_ready() -> bool:
    if os.geteuid() == 0:
        return True
    return run(["sudo", "-n", "true"]).returncode == 0


def managed_sshd_config_path() -> str:
    candidates = (
        Path("/etc/ssh/sshd_config.d/90-tfg-cold-ssh.conf"),
        Path("/etc/ssh/sshd_config.d/90-tfg-remote.conf"),
    )
    for candidate in candidates:
        if candidate.exists():
            return str(candidate)
    return str(candidates[0])


def read_sshd_config_fallback() -> str:
    paths = [Path("/etc/ssh/sshd_config")]
    config_dir = Path("/etc/ssh/sshd_config.d")
    if config_dir.is_dir():
        paths.extend(sorted(config_dir.glob("*.conf")))

    chunks: list[str] = []
    for path in paths:
        try:
            chunks.append(path.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
    return "\n".join(chunks).lower()


def main() -> int:
    output_dir = Path(sys.argv[1])
    checks: list[dict[str, str]] = []
    can_use_sudo = sudo_ready()

    ssh_active = run(["systemctl", "is-active", "ssh"])
    append_check(
        checks,
        "ssh_service_active",
        "PASS" if ssh_active.returncode == 0 else "FAIL",
        detail_from(ssh_active),
    )

    ssh_enabled = run(["systemctl", "is-enabled", "ssh"])
    append_check(
        checks,
        "ssh_service_enabled",
        "PASS" if ssh_enabled.returncode == 0 else "WARN",
        detail_from(ssh_enabled),
    )

    if can_use_sudo:
        sshd_test = run(["sudo", "-n", "sshd", "-t"] if os.geteuid() != 0 else ["sshd", "-t"])
        append_check(
            checks,
            "sshd_syntax",
            "PASS" if sshd_test.returncode == 0 else "FAIL",
            detail_from(sshd_test),
        )

        sshd_dump = run(["sudo", "-n", "sshd", "-T"] if os.geteuid() != 0 else ["sshd", "-T"])
        sshd_text = sshd_dump.stdout.lower()
    else:
        sshd_dump = subprocess.CompletedProcess(args=["sshd", "-T"], returncode=1, stdout="", stderr="sudo no interactivo no disponible")
        sshd_text = read_sshd_config_fallback()
        append_check(
            checks,
            "sshd_syntax",
            "SKIP",
            "sudo no interactivo no disponible; se omite sshd -t en esta sesion",
        )

    append_check(
        checks,
        "pubkey_authentication",
        "PASS" if "pubkeyauthentication yes" in sshd_text else ("WARN" if not can_use_sudo else "FAIL"),
        "pubkeyauthentication yes" if "pubkeyauthentication yes" in sshd_text else (
            "No se pudo resolver pubkeyauthentication sin sudo no interactivo"
            if not can_use_sudo
            else detail_from(sshd_dump)
        ),
    )
    if "passwordauthentication no" in sshd_text:
        password_auth_status = "PASS"
        password_auth_detail = "passwordauthentication no"
    elif "passwordauthentication yes" in sshd_text:
        password_auth_status = "PASS"
        password_auth_detail = "passwordauthentication yes (rescate habilitado)"
    else:
        password_auth_status = "WARN"
        password_auth_detail = detail_from(sshd_dump)
    append_check(
        checks,
        "password_authentication",
        password_auth_status,
        password_auth_detail,
    )

    allow_users = next(
        (line for line in sshd_text.splitlines() if line.startswith("allowusers")),
        "",
    )
    append_check(
        checks,
        "allow_users",
        "PASS" if allow_users else "WARN",
        allow_users or "No se encontro AllowUsers efectivo",
    )

    if can_use_sudo:
        ufw_status = run(["sudo", "-n", "ufw", "status", "verbose"] if os.geteuid() != 0 else ["ufw", "status", "verbose"])
        ufw_text = detail_from(ufw_status)
    else:
        ufw_text = "sudo no interactivo no disponible; se omite ufw status en esta sesion"
    append_check(
        checks,
        "ufw_status",
        "PASS" if "status: active" in ufw_text.lower() else ("SKIP" if not can_use_sudo else "WARN"),
        ufw_text,
    )

    append_check(checks, "hostname", "PASS", socket.gethostname())

    hostname_f = run(["hostname", "-f"])
    append_check(
        checks,
        "hostname_fqdn",
        "PASS" if hostname_f.returncode == 0 else "WARN",
        detail_from(hostname_f),
    )

    ip_brief = run(["ip", "-4", "-brief", "address"])
    append_check(
        checks,
        "lan_ipv4",
        "PASS" if ip_brief.returncode == 0 else "WARN",
        detail_from(ip_brief),
    )

    overall = "PASS"
    if any(check["status"] == "FAIL" for check in checks):
        overall = "FAIL"
    elif any(check["status"] == "WARN" for check in checks):
        overall = "WARN"

    report = {
        "overall_status": overall,
        "checks": checks,
        "paths": {
            "sshd_config": "/etc/ssh/sshd_config",
            "sshd_config_managed": managed_sshd_config_path(),
            "output_dir": str(output_dir),
        },
    }

    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "ssh_access_summary.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (output_dir / "ssh_access_summary.txt").write_text(
        "\n".join(
            f"[{check['status']}] {check['name']}: {check['detail']}"
            for check in checks
        )
        + "\n",
        encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if overall == "FAIL" else 0


if __name__ == "__main__":
    raise SystemExit(main())
PY
