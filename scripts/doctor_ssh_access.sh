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


def main() -> int:
    output_dir = Path(sys.argv[1])
    checks: list[dict[str, str]] = []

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

    sshd_test = run(["sudo", "sshd", "-t"])
    append_check(
        checks,
        "sshd_syntax",
        "PASS" if sshd_test.returncode == 0 else "FAIL",
        detail_from(sshd_test),
    )

    sshd_dump = run(["sudo", "sshd", "-T"])
    sshd_text = sshd_dump.stdout.lower()
    append_check(
        checks,
        "pubkey_authentication",
        "PASS" if "pubkeyauthentication yes" in sshd_text else "FAIL",
        "pubkeyauthentication yes" if "pubkeyauthentication yes" in sshd_text else detail_from(sshd_dump),
    )
    append_check(
        checks,
        "password_authentication",
        "PASS" if "passwordauthentication no" in sshd_text else "WARN",
        "passwordauthentication no" if "passwordauthentication no" in sshd_text else (
            "passwordauthentication yes" if "passwordauthentication yes" in sshd_text else detail_from(sshd_dump)
        ),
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

    ufw_status = run(["sudo", "ufw", "status", "verbose"])
    ufw_text = detail_from(ufw_status)
    append_check(
        checks,
        "ufw_status",
        "PASS" if "status: active" in ufw_text.lower() else "WARN",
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
            "sshd_config_managed": "/etc/ssh/sshd_config.d/90-tfg-remote.conf",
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
