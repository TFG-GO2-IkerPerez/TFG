from __future__ import annotations

import argparse
import json
from pathlib import Path

from tfg_diagnostics_lib import (
    http_get_json,
    json_command,
    json_lines_command,
    repo_root,
    run_command,
    write_json,
)


def collect_inventory(base_url: str) -> dict[str, object]:
    resolved_repo_root = repo_root()
    compose_file = resolved_repo_root / "compose" / "compose.yaml"
    compose_services = [
        "dev-shell",
        "ros-mock-stack",
        "voice-gateway-mock",
        "voice-gateway-whisper",
        "voice-gateway-vosk",
        "ros-hw-stack",
        "voice-gateway-hw",
        "voice-gateway-release",
        "ros-hw-release",
        "voice-gateway-hw-release",
    ]

    compose_ps = json_command(
        ["docker", "compose", "-f", str(compose_file), "ps", "--format", "json"]
    )
    containers = json_lines_command(
        [
            "docker",
            "ps",
            "-a",
            "--filter",
            "label=com.docker.compose.project=tfg-go2",
            "--format",
            "{{json .}}",
        ]
    )
    images = [
        image
        for image in json_lines_command(
            ["docker", "image", "ls", "--format", "{{json .}}"]
        )
        if str(image.get("Repository", "")).startswith("tfg/")
        or "ghcr.io/tfg-go2-ikerperez" in str(image.get("Repository", ""))
    ]
    networks = json_lines_command(
        [
            "docker",
            "network",
            "ls",
            "--filter",
            "label=com.docker.compose.project=tfg-go2",
            "--format",
            "{{json .}}",
        ]
    )
    volumes = json_lines_command(
        [
            "docker",
            "volume",
            "ls",
            "--filter",
            "label=com.docker.compose.project=tfg-go2",
            "--format",
            "{{json .}}",
        ]
    )

    health = http_get_json(f"{base_url.rstrip('/')}/api/health")
    status = http_get_json(f"{base_url.rstrip('/')}/api/status")
    metrics = http_get_json(f"{base_url.rstrip('/')}/api/metrics")
    diagnostics = http_get_json(f"{base_url.rstrip('/')}/api/diagnostics/summary")
    recent_activity = http_get_json(
        f"{base_url.rstrip('/')}/api/activity/recent?limit=10"
    )

    ros_services = None
    running_service_names = {
        str(container.get("Service", "")) for container in containers
    }
    if "ros-mock-stack" in running_service_names:
        ros_services_result = run_command(
            [
                "docker",
                "compose",
                "-f",
                str(compose_file),
                "exec",
                "-T",
                "ros-mock-stack",
                "bash",
                "-lc",
                (
                    "source /opt/ros/humble/setup.bash && "
                    "if [ -f /opt/tfg_ws/install/setup.bash ]; then "
                    "source /opt/tfg_ws/install/setup.bash; fi && "
                    "ros2 service list"
                ),
            ],
            timeout_seconds=30,
        )
        if ros_services_result["ok"]:
            ros_services = [
                line.strip()
                for line in str(ros_services_result["stdout"]).splitlines()
                if line.strip()
            ]
        else:
            ros_services = {
                "error": ros_services_result["stderr"],
                "returncode": ros_services_result["returncode"],
            }

    return {
        "repo_root": str(resolved_repo_root),
        "compose_file": str(compose_file),
        "expected_services": compose_services,
        "docker": {
            "compose_ps": compose_ps,
            "containers": containers,
            "images": images,
            "networks": networks,
            "volumes": volumes,
        },
        "gateway": {
            "health": health,
            "status": status,
            "metrics": metrics,
            "diagnostics_summary": diagnostics,
            "recent_activity": recent_activity,
        },
        "ros": {
            "services": ros_services,
            "expected_orchestrator_service": "/hri/submit_high_level_command",
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Collect an operational inventory of the TFG stack."
    )
    parser.add_argument(
        "--base-url",
        default="http://127.0.0.1:8000",
        help="Voice Gateway base URL. Default: http://127.0.0.1:8000",
    )
    parser.add_argument(
        "--output",
        default="",
        help="Optional JSON file path used to persist the inventory.",
    )
    args = parser.parse_args()

    inventory = collect_inventory(args.base_url)
    if args.output:
        write_json(Path(args.output), inventory)
    print(json.dumps(inventory, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
