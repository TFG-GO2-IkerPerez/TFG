from __future__ import annotations

import argparse
import json
import os
import shutil
from pathlib import Path

from tfg_diagnostics_lib import (
    command_exists,
    host_summary,
    http_get_json,
    load_dotenv_map,
    repo_root,
    run_command,
    write_json,
)


def _append_check(
    checks: list[dict[str, object]],
    *,
    name: str,
    status: str,
    detail: str,
) -> None:
    checks.append({"name": name, "status": status, "detail": detail})


def _status_from_checks(checks: list[dict[str, object]]) -> str:
    if any(check["status"] == "FAIL" for check in checks):
        return "FAIL"
    if any(check["status"] == "WARN" for check in checks):
        return "WARN"
    return "PASS"


def _count_active_non_loopback_interfaces() -> int:
    result = run_command(["ip", "-brief", "address"], timeout_seconds=10)
    if not result["ok"]:
        return 0

    count = 0
    ignored_prefixes = ("lo", "docker", "veth", "br-", "virbr")
    for raw_line in str(result["stdout"]).splitlines():
        parts = raw_line.split()
        if len(parts) < 2:
            continue
        iface = parts[0]
        state = parts[1]
        if iface.startswith(ignored_prefixes):
            continue
        if state == "UP":
            count += 1
    return count


def collect_doctor_report(
    profile: str,
    base_url: str,
    *,
    require_gateway: bool = False,
    require_ros_environment: bool = False,
    require_cyclonedds_uri: bool = False,
) -> dict[str, object]:
    resolved_repo_root = repo_root()
    compose_file = resolved_repo_root / "compose" / "compose.yaml"
    env_file = resolved_repo_root / ".env"
    env_example = resolved_repo_root / ".env.example"
    env_map = (
        load_dotenv_map(env_file) if env_file.exists() else load_dotenv_map(env_example)
    )
    checks: list[dict[str, object]] = []

    if resolved_repo_root.exists():
        _append_check(
            checks, name="repo_root", status="PASS", detail=str(resolved_repo_root)
        )
    else:
        _append_check(
            checks,
            name="repo_root",
            status="FAIL",
            detail="Repository root does not exist.",
        )

    _append_check(
        checks,
        name="compose_file",
        status="PASS" if compose_file.exists() else "FAIL",
        detail=str(compose_file),
    )

    command_matrix: list[tuple[str, bool]] = [
        ("git", True),
        ("docker", True),
        ("gh", False),
    ]
    if profile == "ubuntu":
        command_matrix.append(("jq", False))

    for command_name, required in command_matrix:
        exists = command_exists(command_name)
        _append_check(
            checks,
            name=f"command:{command_name}",
            status="PASS" if exists else ("FAIL" if required else "WARN"),
            detail="available" if exists else "not found in PATH",
        )

    docker_version = run_command(
        ["docker", "version", "--format", "{{json .}}"], timeout_seconds=20
    )
    _append_check(
        checks,
        name="docker_daemon",
        status="PASS" if docker_version["ok"] else "FAIL",
        detail=(docker_version["stdout"] or docker_version["stderr"]).strip()[:2000],
    )

    docker_compose = run_command(["docker", "compose", "version"], timeout_seconds=20)
    _append_check(
        checks,
        name="docker_compose",
        status="PASS" if docker_compose["ok"] else "FAIL",
        detail=(docker_compose["stdout"] or docker_compose["stderr"]).strip(),
    )

    python_exe = (
        os.environ.get("VIRTUAL_ENV")
        or os.environ.get("PYTHONHOME")
        or os.sys.executable
    )
    _append_check(checks, name="python", status="PASS", detail=str(python_exe))

    disk_usage = shutil.disk_usage(resolved_repo_root)
    free_gb = round(disk_usage.free / (1024**3), 2)
    _append_check(
        checks,
        name="disk_free",
        status="PASS" if free_gb >= 20 else "WARN",
        detail=f"{free_gb} GiB free",
    )

    rmw_value = os.environ.get("RMW_IMPLEMENTATION") or env_map.get(
        "RMW_IMPLEMENTATION", ""
    )
    _append_check(
        checks,
        name="rmw_implementation",
        status="PASS" if rmw_value else ("WARN" if require_ros_environment else "SKIP"),
        detail=(
            rmw_value
            or (
                "Missing RMW_IMPLEMENTATION for ROS-focused validation"
                if require_ros_environment
                else "Not exported in base host validation; loaded by ROS scenario scripts"
            )
        ),
    )

    ros_domain_id = os.environ.get("ROS_DOMAIN_ID") or env_map.get("ROS_DOMAIN_ID", "")
    _append_check(
        checks,
        name="ros_domain_id",
        status=(
            "PASS" if ros_domain_id else ("WARN" if require_ros_environment else "SKIP")
        ),
        detail=(
            ros_domain_id
            or (
                "Missing ROS_DOMAIN_ID for ROS-focused validation"
                if require_ros_environment
                else "Not exported in base host validation; selected per scenario"
            )
        ),
    )

    cyclonedds_uri = os.environ.get("CYCLONEDDS_URI") or env_map.get(
        "CYCLONEDDS_URI", ""
    )
    active_ifaces = _count_active_non_loopback_interfaces()
    if cyclonedds_uri:
        cyclonedds_status = "PASS"
        cyclonedds_detail = cyclonedds_uri
    elif require_cyclonedds_uri:
        cyclonedds_status = "WARN"
        cyclonedds_detail = "Missing CYCLONEDDS_URI for DDS-focused validation"
    elif active_ifaces > 1:
        cyclonedds_status = "WARN"
        cyclonedds_detail = (
            f"Empty CYCLONEDDS_URI with {active_ifaces} active non-loopback interfaces"
        )
    else:
        cyclonedds_status = "PASS"
        cyclonedds_detail = "Using default CycloneDDS discovery"
    _append_check(
        checks,
        name="cyclonedds_uri",
        status=cyclonedds_status,
        detail=cyclonedds_detail,
    )

    health = http_get_json(f"{base_url.rstrip('/')}/api/health")
    if health.get("ok"):
        _append_check(
            checks,
            name="gateway_health",
            status="PASS",
            detail=json.dumps(health["body"], ensure_ascii=False),
        )
    else:
        _append_check(
            checks,
            name="gateway_health",
            status="WARN" if require_gateway else "SKIP",
            detail=(
                str(health.get("error", "Gateway not reachable"))
                if require_gateway
                else "Gateway not running; skipped in base host validation"
            ),
        )

    if profile == "ubuntu":
        os_release = Path("/etc/os-release")
        ubuntu_release = (
            os_release.read_text(encoding="utf-8") if os_release.exists() else ""
        )
        is_supported_ubuntu = "ID=ubuntu" in ubuntu_release and (
            'VERSION_ID="22.04"' in ubuntu_release
            or 'VERSION_ID="24.04"' in ubuntu_release
        )
        _append_check(
            checks,
            name="ubuntu_release",
            status="PASS" if is_supported_ubuntu else "WARN",
            detail=ubuntu_release.strip()[:500] or "Unable to read /etc/os-release",
        )

        is_wsl = "microsoft" in ubuntu_release.lower()
        proc_version = Path("/proc/version")
        if (
            proc_version.exists()
            and "microsoft" in proc_version.read_text(encoding="utf-8").lower()
        ):
            is_wsl = True
        _append_check(
            checks,
            name="wsl_runtime",
            status="PASS",
            detail="WSL detected" if is_wsl else "Native Linux host",
        )

        docker_group = run_command(["id", "-nG"], timeout_seconds=10)
        groups_text = (docker_group["stdout"] or docker_group["stderr"]).strip()
        _append_check(
            checks,
            name="docker_group_membership",
            status="PASS" if "docker" in groups_text.split() else "WARN",
            detail=groups_text,
        )

        ip_route = run_command(["ip", "route"], timeout_seconds=10)
        _append_check(
            checks,
            name="ip_route",
            status="PASS" if ip_route["ok"] else "WARN",
            detail=(ip_route["stdout"] or ip_route["stderr"]).strip()[:500],
        )

        ip_address = run_command(["ip", "-brief", "address"], timeout_seconds=10)
        _append_check(
            checks,
            name="ip_address",
            status="PASS" if ip_address["ok"] else "WARN",
            detail=(ip_address["stdout"] or ip_address["stderr"]).strip()[:500],
        )

        if is_wsl:
            for env_name in (
                "WAYLAND_DISPLAY",
                "DISPLAY",
                "XDG_RUNTIME_DIR",
                "PULSE_SERVER",
            ):
                env_value = os.environ.get(env_name, "")
                _append_check(
                    checks,
                    name=f"wslg_env:{env_name.lower()}",
                    status="PASS" if env_value else "WARN",
                    detail=env_value or "Missing WSLg variable",
                )

    overall_status = _status_from_checks(checks)
    return {
        "overall_status": overall_status,
        "profile": profile,
        "host": host_summary(),
        "checks": checks,
        "paths": {
            "repo_root": str(resolved_repo_root),
            "compose_file": str(compose_file),
            "env_file": str(env_file if env_file.exists() else env_example),
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run daily PASS/WARN/FAIL checks for the TFG host."
    )
    parser.add_argument(
        "--profile",
        default="generic",
        choices=("generic", "ubuntu"),
        help="Host profile. Default: generic",
    )
    parser.add_argument(
        "--base-url",
        default="http://127.0.0.1:8000",
        help="Voice Gateway base URL. Default: http://127.0.0.1:8000",
    )
    parser.add_argument(
        "--require-gateway",
        action="store_true",
        help="Mark gateway health as WARN when the Voice Gateway is not reachable.",
    )
    parser.add_argument(
        "--require-ros-environment",
        action="store_true",
        help="Mark missing RMW_IMPLEMENTATION and ROS_DOMAIN_ID as WARN.",
    )
    parser.add_argument(
        "--require-cyclonedds-uri",
        action="store_true",
        help="Mark missing CYCLONEDDS_URI as WARN for DDS-focused validation.",
    )
    parser.add_argument(
        "--output-dir",
        default=str(repo_root() / "var" / "host_audit" / "latest"),
        help="Directory used for summary.json and summary.txt.",
    )
    args = parser.parse_args()

    report = collect_doctor_report(
        args.profile,
        args.base_url,
        require_gateway=args.require_gateway,
        require_ros_environment=args.require_ros_environment,
        require_cyclonedds_uri=args.require_cyclonedds_uri,
    )
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    write_json(output_dir / "summary.json", report)
    summary_lines = [
        f"[{check['status']}] {check['name']}: {check['detail']}"
        for check in report["checks"]
    ]
    (output_dir / "summary.txt").write_text(
        "\n".join(summary_lines) + "\n", encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if report["overall_status"] == "FAIL" else 0


if __name__ == "__main__":
    raise SystemExit(main())
