from __future__ import annotations

import argparse
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

from doctor_tfg_host import collect_doctor_report
from inventory_tfg_stack import collect_inventory
from tfg_diagnostics_lib import (
    http_get_json,
    read_jsonl_tail,
    repo_root,
    resolve_host_path,
    run_command,
    sanitize_env_file,
    write_json,
)


def collect_bundle(profile: str, base_url: str, output_root: Path) -> dict[str, object]:
    resolved_repo_root = repo_root()
    diagnostics_root = output_root
    snapshots_root = diagnostics_root / "snapshots"
    bundles_root = diagnostics_root / "bundles"
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    snapshot_dir = snapshots_root / timestamp
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    bundles_root.mkdir(parents=True, exist_ok=True)

    inventory = collect_inventory(base_url)
    doctor = collect_doctor_report(profile, base_url)
    write_json(snapshot_dir / "inventory.json", inventory)
    write_json(snapshot_dir / "doctor_summary.json", doctor)

    for endpoint_name, endpoint_path in (
        ("health", "/api/health"),
        ("status", "/api/status"),
        ("metrics", "/api/metrics"),
        ("diagnostics_summary", "/api/diagnostics/summary"),
        ("recent_activity", "/api/activity/recent?limit=10"),
    ):
        payload = http_get_json(f"{base_url.rstrip('/')}{endpoint_path}")
        write_json(snapshot_dir / f"{endpoint_name}.json", payload)

    env_file = resolved_repo_root / ".env"
    env_example = resolved_repo_root / ".env.example"
    (snapshot_dir / "env.sanitized").write_text(
        "\n".join(sanitize_env_file(env_file if env_file.exists() else env_example))
        + "\n",
        encoding="utf-8",
    )
    (snapshot_dir / "env.example.sanitized").write_text(
        "\n".join(sanitize_env_file(env_example)) + "\n",
        encoding="utf-8",
    )

    status_payload = inventory["gateway"]["status"]
    status_body = (
        status_payload.get("body", {}) if isinstance(status_payload, dict) else {}
    )
    command_log_path = resolve_host_path(
        str(
            status_body.get(
                "command_log_path",
                resolved_repo_root / "var" / "mock_hw" / "command_log.jsonl",
            )
        ),
        repo_root_path=resolved_repo_root,
    )
    activity_root = resolve_host_path(
        str(
            status_body.get(
                "activity_root", resolved_repo_root / "var" / "voice_gateway_activity"
            )
        ),
        repo_root_path=resolved_repo_root,
    )
    diagnostics_path = resolve_host_path(
        str(status_body.get("diagnostics_root", diagnostics_root)),
        repo_root_path=resolved_repo_root,
    )

    write_json(
        snapshot_dir / "command_log_tail.json",
        read_jsonl_tail(command_log_path, limit=50),
    )

    events_dir = activity_root / "events"
    if events_dir.exists():
        recent_events = sorted(events_dir.glob("*.json"), reverse=True)[:10]
        events_out_dir = snapshot_dir / "activity_events"
        events_out_dir.mkdir(parents=True, exist_ok=True)
        for event_path in recent_events:
            shutil.copy2(event_path, events_out_dir / event_path.name)

    for path_name, source_path in (
        ("metrics.json", diagnostics_path / "metrics.json"),
        ("metrics.prom", diagnostics_path / "metrics.prom"),
    ):
        if source_path.exists():
            shutil.copy2(source_path, snapshot_dir / path_name)

    raw_commands = {
        "docker_compose_ps.txt": run_command(
            [
                "docker",
                "compose",
                "-f",
                str(resolved_repo_root / "compose" / "compose.yaml"),
                "ps",
            ],
            timeout_seconds=20,
        ),
        "docker_images.txt": run_command(["docker", "image", "ls"], timeout_seconds=20),
        "docker_networks.txt": run_command(
            ["docker", "network", "ls"], timeout_seconds=20
        ),
        "docker_volumes.txt": run_command(
            ["docker", "volume", "ls"], timeout_seconds=20
        ),
    }
    for filename, command_result in raw_commands.items():
        (snapshot_dir / filename).write_text(
            f"$ {' '.join(command_result['command'])}\n{command_result['stdout']}{command_result['stderr']}",
            encoding="utf-8",
        )

    archive_base = bundles_root / timestamp
    archive_path = Path(
        shutil.make_archive(str(archive_base), "zip", root_dir=snapshot_dir)
    )
    latest_zip = bundles_root / "latest.zip"
    shutil.copy2(archive_path, latest_zip)

    result = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "profile": profile,
        "snapshot_dir": str(snapshot_dir),
        "archive_path": str(archive_path),
        "latest_archive_path": str(latest_zip),
        "doctor_overall_status": doctor["overall_status"],
        "gateway_mode": status_body.get("mode"),
    }
    write_json(snapshot_dir / "bundle_summary.json", result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Collect a reusable diagnostics bundle for the TFG host and stack."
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
        "--output-root",
        default=str(repo_root() / "var" / "diagnostics"),
        help="Diagnostics output root. Default: var/diagnostics",
    )
    args = parser.parse_args()

    result = collect_bundle(args.profile, args.base_url, Path(args.output_root))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
