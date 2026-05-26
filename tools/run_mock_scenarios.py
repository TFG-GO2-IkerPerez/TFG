from __future__ import annotations

import argparse
import json
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import httpx

from tfg_diagnostics_lib import repo_root, resolve_host_path


@dataclass(frozen=True)
class ScenarioStep:
    name: str
    request_kind: str
    expect_action: str
    expect_target: str
    text: str | None = None
    mock_transcript: str | None = None
    auto_confirm: bool = False
    expect_accepted: bool = True
    expect_executed: bool = True
    expect_requires_confirmation: bool = False
    expect_transcription_backend: str | None = None


@dataclass(frozen=True)
class Campaign:
    name: str
    version: str
    description: str
    steps: tuple[ScenarioStep, ...]
    require_idle_state: bool = True
    tags: tuple[str, ...] = field(default_factory=tuple)


def _campaigns() -> dict[str, Campaign]:
    campaigns = (
        Campaign(
            name="baseline_contract",
            version="2026.04.15",
            description="Contrato base de texto para stop, avance, giro y regreso a estado estable.",
            steps=(
                ScenarioStep(
                    name="stop",
                    request_kind="text",
                    text="robot para",
                    expect_action="stop",
                    expect_target="system",
                ),
                ScenarioStep(
                    name="move_forward",
                    request_kind="text",
                    text="robot, avanza medio metro",
                    expect_action="move_forward",
                    expect_target="base",
                ),
                ScenarioStep(
                    name="turn_left",
                    request_kind="text",
                    text="gira 45 grados a la izquierda",
                    expect_action="turn_left",
                    expect_target="base",
                ),
                ScenarioStep(
                    name="stop_again",
                    request_kind="text",
                    text="robot para",
                    expect_action="stop",
                    expect_target="system",
                ),
            ),
            tags=("stable", "default"),
        ),
        Campaign(
            name="voice_text_smoke",
            version="2026.04.15",
            description="Smoke de texto con status y comando desconocido bloqueado.",
            steps=(
                ScenarioStep(
                    name="status",
                    request_kind="text",
                    text="estado",
                    expect_action="status",
                    expect_target="system",
                ),
                ScenarioStep(
                    name="unknown",
                    request_kind="text",
                    text="haz algo sorprendente",
                    expect_action="unknown",
                    expect_target="unknown",
                    expect_accepted=False,
                    expect_executed=False,
                ),
            ),
        ),
        Campaign(
            name="voice_audio_smoke",
            version="2026.04.15",
            description="Smoke de audio con backend mock y acciones básicas.",
            steps=(
                ScenarioStep(
                    name="audio_stop",
                    request_kind="audio",
                    mock_transcript="robot para",
                    expect_action="stop",
                    expect_target="system",
                    expect_transcription_backend="mock",
                ),
                ScenarioStep(
                    name="audio_forward",
                    request_kind="audio",
                    mock_transcript="robot, avanza medio metro",
                    expect_action="move_forward",
                    expect_target="base",
                    expect_transcription_backend="mock",
                ),
            ),
        ),
        Campaign(
            name="safety_confirmation",
            version="2026.04.15",
            description="Validación contractual de confirmaciones obligatorias y ejecución tras confirmación.",
            steps=(
                ScenarioStep(
                    name="arm_ready_needs_confirmation",
                    request_kind="text",
                    text="prepara brazo",
                    expect_action="arm_ready",
                    expect_target="arm",
                    expect_accepted=False,
                    expect_executed=False,
                    expect_requires_confirmation=True,
                ),
                ScenarioStep(
                    name="inspect_needs_confirmation",
                    request_kind="text",
                    text="inspecciona el panel electrico",
                    expect_action="inspect",
                    expect_target="task",
                    expect_accepted=False,
                    expect_executed=False,
                    expect_requires_confirmation=True,
                ),
                ScenarioStep(
                    name="arm_ready_confirmed",
                    request_kind="text",
                    text="prepara brazo",
                    auto_confirm=True,
                    expect_action="arm_ready",
                    expect_target="arm",
                ),
            ),
        ),
        Campaign(
            name="state_regression",
            version="2026.04.15",
            description="Secuencia de movimiento-stop-stop y giro-stop para detectar regresiones de estado.",
            steps=(
                ScenarioStep(
                    name="move_forward",
                    request_kind="text",
                    text="robot, avanza medio metro",
                    expect_action="move_forward",
                    expect_target="base",
                ),
                ScenarioStep(
                    name="stop_after_move",
                    request_kind="text",
                    text="robot para",
                    expect_action="stop",
                    expect_target="system",
                ),
                ScenarioStep(
                    name="stop_repeated",
                    request_kind="text",
                    text="robot para",
                    expect_action="stop",
                    expect_target="system",
                ),
                ScenarioStep(
                    name="turn_left",
                    request_kind="text",
                    text="gira 45 grados a la izquierda",
                    expect_action="turn_left",
                    expect_target="base",
                ),
                ScenarioStep(
                    name="stop_final",
                    request_kind="text",
                    text="robot para",
                    expect_action="stop",
                    expect_target="system",
                ),
            ),
        ),
        Campaign(
            name="mock_end_to_end",
            version="2026.04.15",
            description="Campaña amplia de texto+audio+confirmación+comando bloqueado para uso diario.",
            steps=(
                ScenarioStep(
                    name="text_stop",
                    request_kind="text",
                    text="robot para",
                    expect_action="stop",
                    expect_target="system",
                ),
                ScenarioStep(
                    name="audio_forward",
                    request_kind="audio",
                    mock_transcript="robot, avanza medio metro",
                    expect_action="move_forward",
                    expect_target="base",
                    expect_transcription_backend="mock",
                ),
                ScenarioStep(
                    name="arm_ready_needs_confirmation",
                    request_kind="text",
                    text="prepara brazo",
                    expect_action="arm_ready",
                    expect_target="arm",
                    expect_accepted=False,
                    expect_executed=False,
                    expect_requires_confirmation=True,
                ),
                ScenarioStep(
                    name="arm_ready_confirmed",
                    request_kind="text",
                    text="prepara brazo",
                    auto_confirm=True,
                    expect_action="arm_ready",
                    expect_target="arm",
                ),
                ScenarioStep(
                    name="inspect_confirmed",
                    request_kind="text",
                    text="inspecciona el panel electrico",
                    auto_confirm=True,
                    expect_action="inspect",
                    expect_target="task",
                ),
                ScenarioStep(
                    name="unknown_blocked",
                    request_kind="text",
                    text="haz algo sorprendente",
                    expect_action="unknown",
                    expect_target="unknown",
                    expect_accepted=False,
                    expect_executed=False,
                ),
                ScenarioStep(
                    name="stop_final",
                    request_kind="text",
                    text="robot para",
                    expect_action="stop",
                    expect_target="system",
                ),
            ),
            tags=("expanded",),
        ),
        Campaign(
            name="professor_visual_demo_text",
            version="2026.05.26",
            description=(
                "Demo visual de reunion sin audio sintetico: texto, seguridad, "
                "navegacion simulada, vision y tareas con marcador."
            ),
            steps=(
                ScenarioStep(
                    name="status_intro",
                    request_kind="text",
                    text="robot, estado",
                    expect_action="status",
                    expect_target="system",
                ),
                ScenarioStep(
                    name="front_snapshot",
                    request_kind="text",
                    text="robot, saca una foto",
                    expect_action="take_snapshot",
                    expect_target="vision",
                ),
                ScenarioStep(
                    name="external_snapshot",
                    request_kind="text",
                    text="robot, captura camara externa",
                    expect_action="take_snapshot",
                    expect_target="vision",
                ),
                ScenarioStep(
                    name="nav_goal_needs_confirmation",
                    request_kind="text",
                    text="robot, navega a x 1 y 2",
                    expect_action="go_to_pose",
                    expect_target="base",
                    expect_accepted=False,
                    expect_executed=False,
                    expect_requires_confirmation=True,
                ),
                ScenarioStep(
                    name="nav_goal_confirmed",
                    request_kind="text",
                    text="robot, navega a x 1 y 2",
                    auto_confirm=True,
                    expect_action="go_to_pose",
                    expect_target="base",
                ),
                ScenarioStep(
                    name="named_station_confirmed",
                    request_kind="text",
                    text="robot, ve a la zona de inspeccion",
                    auto_confirm=True,
                    expect_action="go_to_pose",
                    expect_target="base",
                ),
                ScenarioStep(
                    name="patrol_confirmed",
                    request_kind="text",
                    text="robot, patrulla la ruta de inspeccion",
                    auto_confirm=True,
                    expect_action="patrol_route",
                    expect_target="base",
                ),
                ScenarioStep(
                    name="approach_marker_confirmed",
                    request_kind="text",
                    text="robot, acercate al marcador aruco 23",
                    auto_confirm=True,
                    expect_action="approach_marker",
                    expect_target="base",
                ),
                ScenarioStep(
                    name="inspect_marker_confirmed",
                    request_kind="text",
                    text="robot, inspecciona el marcador 23",
                    auto_confirm=True,
                    expect_action="inspect_marker",
                    expect_target="task",
                ),
                ScenarioStep(
                    name="pick_marker_mock_confirmed",
                    request_kind="text",
                    text="robot, recoge la muestra del marcador aruco 23",
                    auto_confirm=True,
                    expect_action="pick_marker_object",
                    expect_target="task",
                ),
                ScenarioStep(
                    name="return_home_confirmed",
                    request_kind="text",
                    text="robot, vuelve al origen",
                    auto_confirm=True,
                    expect_action="return_home",
                    expect_target="base",
                ),
            ),
            tags=("demo", "professors", "visual", "simulation"),
        ),
        Campaign(
            name="professor_voice_demo",
            version="2026.05.26",
            description=(
                "Demo de reunion sin robot: voz/texto, seguridad, navegacion "
                "simulada, vision y tareas con marcador."
            ),
            steps=(
                ScenarioStep(
                    name="status_intro",
                    request_kind="text",
                    text="robot, estado",
                    expect_action="status",
                    expect_target="system",
                ),
                ScenarioStep(
                    name="front_snapshot",
                    request_kind="text",
                    text="robot, saca una foto",
                    expect_action="take_snapshot",
                    expect_target="vision",
                ),
                ScenarioStep(
                    name="external_snapshot",
                    request_kind="text",
                    text="robot, captura camara externa",
                    expect_action="take_snapshot",
                    expect_target="vision",
                ),
                ScenarioStep(
                    name="nav_goal_needs_confirmation",
                    request_kind="text",
                    text="robot, navega a x 1 y 2",
                    expect_action="go_to_pose",
                    expect_target="base",
                    expect_accepted=False,
                    expect_executed=False,
                    expect_requires_confirmation=True,
                ),
                ScenarioStep(
                    name="nav_goal_confirmed",
                    request_kind="text",
                    text="robot, navega a x 1 y 2",
                    auto_confirm=True,
                    expect_action="go_to_pose",
                    expect_target="base",
                ),
                ScenarioStep(
                    name="named_station_confirmed",
                    request_kind="text",
                    text="robot, ve a la zona de inspeccion",
                    auto_confirm=True,
                    expect_action="go_to_pose",
                    expect_target="base",
                ),
                ScenarioStep(
                    name="patrol_confirmed",
                    request_kind="text",
                    text="robot, patrulla la ruta de inspeccion",
                    auto_confirm=True,
                    expect_action="patrol_route",
                    expect_target="base",
                ),
                ScenarioStep(
                    name="approach_marker_confirmed",
                    request_kind="text",
                    text="robot, acercate al marcador aruco 23",
                    auto_confirm=True,
                    expect_action="approach_marker",
                    expect_target="base",
                ),
                ScenarioStep(
                    name="inspect_marker_confirmed",
                    request_kind="text",
                    text="robot, inspecciona el marcador 23",
                    auto_confirm=True,
                    expect_action="inspect_marker",
                    expect_target="task",
                ),
                ScenarioStep(
                    name="pick_marker_mock_confirmed",
                    request_kind="text",
                    text="robot, recoge la muestra del marcador aruco 23",
                    auto_confirm=True,
                    expect_action="pick_marker_object",
                    expect_target="task",
                ),
                ScenarioStep(
                    name="return_home_confirmed",
                    request_kind="text",
                    text="robot, vuelve al origen",
                    auto_confirm=True,
                    expect_action="return_home",
                    expect_target="base",
                ),
                ScenarioStep(
                    name="audio_stop",
                    request_kind="audio",
                    mock_transcript="robot para",
                    expect_action="stop",
                    expect_target="system",
                    expect_transcription_backend="mock",
                ),
            ),
            tags=("demo", "professors", "voice", "simulation"),
        ),
    )
    return {campaign.name: campaign for campaign in campaigns}


def _assert_equal(actual: object, expected: object, *, label: str) -> None:
    if actual != expected:
        raise RuntimeError(f"{label}: expected {expected!r}, got {actual!r}")


def _request_with_retries(
    client: httpx.Client, method: str, url: str, **kwargs: object
) -> httpx.Response:
    last_error: Exception | None = None
    for _ in range(15):
        try:
            response = client.request(method, url, **kwargs)
            if response.status_code >= 500:
                last_error = RuntimeError(
                    f"{method} {url} returned {response.status_code}: {response.text}"
                )
                time.sleep(2)
                continue
            response.raise_for_status()
            return response
        except Exception as exc:  # noqa: BLE001 - external stack retries are deliberate
            last_error = exc
            time.sleep(2)

    raise RuntimeError(f"Request {method} {url} failed after retries: {last_error}")


def _submit_step(
    client: httpx.Client, base_url: str, campaign_name: str, step: ScenarioStep
) -> dict[str, object]:
    if step.request_kind == "text":
        response = _request_with_retries(
            client,
            "POST",
            f"{base_url}/api/text-command",
            json={
                "text": step.text,
                "auto_confirm": step.auto_confirm,
                "source": f"scenario_runner:{campaign_name}",
            },
        )
    elif step.request_kind == "audio":
        response = _request_with_retries(
            client,
            "POST",
            f"{base_url}/api/audio-command",
            data={
                "mock_transcript": step.mock_transcript,
                "auto_confirm": str(step.auto_confirm).lower(),
            },
            files={"audio": ("scenario.webm", b"fake-audio", "audio/webm")},
        )
    else:
        raise RuntimeError(f"Unsupported request kind: {step.request_kind}")

    payload = response.json()
    _assert_equal(payload["command"]["action"], step.expect_action, label="action")
    _assert_equal(payload["command"]["target"], step.expect_target, label="target")
    _assert_equal(
        payload["outcome"]["accepted"], step.expect_accepted, label="accepted"
    )
    _assert_equal(
        payload["outcome"]["executed"], step.expect_executed, label="executed"
    )
    _assert_equal(
        payload["outcome"]["requires_confirmation"],
        step.expect_requires_confirmation,
        label="requires_confirmation",
    )
    if step.expect_transcription_backend is not None:
        _assert_equal(
            payload["transcription"]["backend"],
            step.expect_transcription_backend,
            label="transcription.backend",
        )
    return payload


def _load_jsonl(path: Path) -> list[dict[str, object]]:
    if not path.exists():
        return []
    rows: list[dict[str, object]] = []
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        rows.append(json.loads(line))
    return rows


def _write_report(output_dir: Path, report: dict[str, object]) -> dict[str, str]:
    output_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    timestamped_path = output_dir / f"{timestamp}-{report['campaign_selection']}.json"
    latest_path = output_dir / "latest.json"
    serialized = json.dumps(report, ensure_ascii=False, indent=2)
    timestamped_path.write_text(serialized, encoding="utf-8")
    latest_path.write_text(serialized, encoding="utf-8")
    return {
        "timestamped_report": str(timestamped_path),
        "latest_report": str(latest_path),
    }


def _event_file_count(activity_root: Path) -> int:
    events_dir = activity_root / "events"
    if not events_dir.exists():
        return 0
    return len(list(events_dir.glob("*.json")))


def _resolve_runtime_paths(status_payload: dict[str, object]) -> tuple[Path, Path]:
    resolved_repo_root = repo_root()
    activity_root = resolve_host_path(
        str(
            status_payload.get(
                "activity_root",
                resolved_repo_root / "var" / "voice_gateway_activity",
            )
        ),
        repo_root_path=resolved_repo_root,
    )
    command_log_path = resolve_host_path(
        str(
            status_payload.get(
                "command_log_path",
                resolved_repo_root / "var" / "mock_hw" / "command_log.jsonl",
            )
        ),
        repo_root_path=resolved_repo_root,
    )
    return activity_root, command_log_path


def _optional_json_endpoint(client: httpx.Client, url: str) -> dict[str, object]:
    response = client.get(url)
    if response.status_code == 404:
        return {
            "available": False,
            "status_code": response.status_code,
            "detail": response.text,
        }
    response.raise_for_status()
    return {
        "available": True,
        "status_code": response.status_code,
        "body": response.json(),
    }


def run_campaigns(
    base_url: str, campaign_selection: str, output_dir: Path
) -> dict[str, object]:
    campaigns = _campaigns()
    if campaign_selection == "all":
        selected = list(campaigns.values())
    else:
        try:
            selected = [campaigns[campaign_selection]]
        except KeyError as exc:
            raise RuntimeError(
                f"Unknown campaign {campaign_selection!r}. Available: {', '.join(sorted(campaigns))}"
            ) from exc

    base_url = base_url.rstrip("/")
    with httpx.Client(timeout=20.0, verify=False) as client:
        health_payload = _request_with_retries(
            client, "GET", f"{base_url}/api/health"
        ).json()
        if health_payload.get("status") != "ok":
            raise RuntimeError(f"Gateway unhealthy: {health_payload}")

        status_before = _request_with_retries(
            client, "GET", f"{base_url}/api/status"
        ).json()
        mode_name = status_before.get("mode")
        activity_root, command_log_path = _resolve_runtime_paths(status_before)
        command_log_delta_checked = "command_log_path" in status_before
        initial_log_rows = _load_jsonl(command_log_path)
        initial_activity = _request_with_retries(
            client, "GET", f"{base_url}/api/activity/recent", params={"limit": 50}
        ).json()
        initial_activity_count = len(initial_activity.get("items", []))
        initial_event_count = _event_file_count(activity_root)
        event_file_delta_checked = (
            "activity_root" in status_before and "command_log_path" in status_before
        )

        campaign_results: list[dict[str, object]] = []
        total_expected_executed = 0

        for campaign in selected:
            step_results: list[dict[str, object]] = []
            expected_executed = 0
            for step in campaign.steps:
                payload = _submit_step(client, base_url, campaign.name, step)
                if step.expect_executed:
                    expected_executed += 1

                recent_payload = _request_with_retries(
                    client,
                    "GET",
                    f"{base_url}/api/activity/recent",
                    params={"limit": 5},
                ).json()
                recent_item = recent_payload["items"][0]
                _assert_equal(
                    recent_item["command"]["action"],
                    payload["command"]["action"],
                    label="recent.command.action",
                )
                _assert_equal(
                    recent_item["command"]["target"],
                    payload["command"]["target"],
                    label="recent.command.target",
                )
                _assert_equal(
                    recent_item["outcome"]["executed"],
                    payload["outcome"]["executed"],
                    label="recent.outcome.executed",
                )
                if (
                    health_payload.get("run_id") is not None
                    and recent_item.get("run_id") is not None
                    and recent_item["run_id"] != health_payload["run_id"]
                ):
                    raise RuntimeError("recent.run_id does not match gateway run_id")

                command_id = recent_item.get("command_id")
                durations = recent_item.get("durations")

                event_payload: dict[str, object] | None = None
                event_url = recent_item.get("event_url")
                if isinstance(event_url, str) and event_url:
                    event_payload = _request_with_retries(
                        client,
                        "GET",
                        f"{base_url}{event_url}",
                    ).json()
                    _assert_equal(
                        event_payload["event_id"],
                        recent_item["event_id"],
                        label="event_id",
                    )
                    if (
                        command_id is not None
                        and event_payload.get("command_id") is not None
                    ):
                        _assert_equal(
                            event_payload["command_id"], command_id, label="command_id"
                        )

                step_results.append(
                    {
                        "step": step.name,
                        "request_kind": step.request_kind,
                        "action": payload["command"]["action"],
                        "target": payload["command"]["target"],
                        "accepted": payload["outcome"]["accepted"],
                        "executed": payload["outcome"]["executed"],
                        "requires_confirmation": payload["outcome"][
                            "requires_confirmation"
                        ],
                        "event_id": recent_item["event_id"],
                        "command_id": command_id,
                        "dominant_stage": isinstance(durations, dict)
                        and durations
                        and max(
                            durations,
                            key=lambda key: float(durations.get(key, 0.0)),
                        ),
                    }
                )

            status_after = _request_with_retries(
                client, "GET", f"{base_url}/api/status"
            ).json()
            if (
                mode_name is not None
                and status_after.get("mode") is not None
                and status_after.get("mode") != mode_name
            ):
                raise RuntimeError("Gateway mode changed during campaign execution")
            if campaign.require_idle_state and mode_name == "mock_runtime":
                _assert_equal(status_after.get("state"), "idle", label="status.state")

            campaign_results.append(
                {
                    "campaign": campaign.name,
                    "version": campaign.version,
                    "description": campaign.description,
                    "expected_executed_count": expected_executed,
                    "steps": step_results,
                    "status_after": status_after,
                }
            )
            total_expected_executed += expected_executed

        final_log_rows = _load_jsonl(command_log_path)
        final_activity = _request_with_retries(
            client, "GET", f"{base_url}/api/activity/recent", params={"limit": 50}
        ).json()
        final_event_count = _event_file_count(activity_root)
        metrics_payload = _optional_json_endpoint(client, f"{base_url}/api/metrics")
        diagnostics_payload = _optional_json_endpoint(
            client, f"{base_url}/api/diagnostics/summary"
        )

    executed_delta = len(final_log_rows) - len(initial_log_rows)
    if command_log_delta_checked and executed_delta != total_expected_executed:
        raise RuntimeError(
            f"command_log delta mismatch: expected {total_expected_executed}, got {executed_delta}"
        )

    expected_activity_delta = sum(len(campaign.steps) for campaign in selected)
    actual_activity_delta = final_event_count - initial_event_count
    if event_file_delta_checked and actual_activity_delta < expected_activity_delta:
        raise RuntimeError(
            f"activity event delta too small: expected at least {expected_activity_delta}, got {actual_activity_delta}"
        )

    report: dict[str, object] = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "base_url": base_url,
        "campaign_selection": campaign_selection,
        "gateway": {
            "health": health_payload,
            "status_before": status_before,
            "metrics": metrics_payload,
            "diagnostics_summary": diagnostics_payload,
        },
        "campaigns": campaign_results,
        "validation": {
            "command_log_path": str(command_log_path),
            "command_log_rows_before": len(initial_log_rows),
            "command_log_rows_after": len(final_log_rows),
            "command_log_delta": executed_delta,
            "command_log_delta_checked": command_log_delta_checked,
            "expected_executed_delta": total_expected_executed,
            "recent_activity_before": initial_activity_count,
            "recent_activity_after": len(final_activity.get("items", [])),
            "event_files_before": initial_event_count,
            "event_files_after": final_event_count,
            "event_files_delta": actual_activity_delta,
            "event_files_delta_checked": event_file_delta_checked,
        },
    }
    report["reports"] = _write_report(output_dir, report)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run versioned mock campaigns against the Voice Gateway."
    )
    parser.add_argument(
        "--base-url",
        default="http://127.0.0.1:8000",
        help="Voice Gateway base URL. Default: http://127.0.0.1:8000",
    )
    parser.add_argument(
        "--campaign",
        default="baseline_contract",
        help="Campaign name or 'all'. Default: baseline_contract",
    )
    parser.add_argument(
        "--output-dir",
        default=str(Path(__file__).resolve().parents[1] / "var" / "mock_reports"),
        help="Directory used for latest.json and timestamped reports.",
    )
    parser.add_argument(
        "--list-campaigns",
        action="store_true",
        help="List available campaign names and exit.",
    )
    args = parser.parse_args()

    if args.list_campaigns:
        print(json.dumps(sorted(_campaigns().keys()), ensure_ascii=False, indent=2))
        return 0

    result = run_campaigns(
        base_url=args.base_url,
        campaign_selection=args.campaign,
        output_dir=Path(args.output_dir),
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
