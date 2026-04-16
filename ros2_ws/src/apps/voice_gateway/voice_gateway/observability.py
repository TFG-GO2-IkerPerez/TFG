from __future__ import annotations

import json
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from uuid import uuid4


def utc_timestamp() -> str:
    return datetime.now(timezone.utc).isoformat()


def build_run_id() -> str:
    return f"run-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')}-{uuid4().hex[:8]}"


def build_command_id() -> str:
    return f"cmd-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')}-{uuid4().hex[:8]}"


def dominant_stage(durations: dict[str, float]) -> str | None:
    filtered = {key: value for key, value in durations.items() if value > 0}
    if not filtered:
        return None
    return max(filtered.items(), key=lambda item: item[1])[0]


def diagnostics_bundle_path(diagnostics_root: Path) -> Path:
    return diagnostics_root / "bundles" / "latest.zip"


class MetricsStore:
    def __init__(self, diagnostics_root: Path) -> None:
        self.diagnostics_root = diagnostics_root
        self.diagnostics_root.mkdir(parents=True, exist_ok=True)
        self.metrics_json_path = diagnostics_root / "metrics.json"
        self.metrics_prom_path = diagnostics_root / "metrics.prom"
        self._lock = Lock()
        self._snapshot: dict[str, object] = {
            "generated_at_utc": utc_timestamp(),
            "totals": {
                "commands": 0,
                "errors": 0,
                "requires_confirmation": 0,
            },
            "by_source": {},
            "by_action": {},
            "by_mode": {},
            "by_error_code": {},
            "by_dominant_stage": {},
            "durations": {
                "transcription_seconds_total": 0.0,
                "transcription_seconds_count": 0,
                "parsing_seconds_total": 0.0,
                "parsing_seconds_count": 0,
                "execution_seconds_total": 0.0,
                "execution_seconds_count": 0,
                "total_seconds_total": 0.0,
                "total_seconds_count": 0,
            },
        }
        self._persist()

    def record_command(
        self,
        *,
        source: str,
        mode: str,
        action: str | None,
        requires_confirmation: bool,
        error_code: str | None,
        durations: dict[str, float],
    ) -> None:
        with self._lock:
            totals = self._snapshot["totals"]
            durations_snapshot = self._snapshot["durations"]
            totals["commands"] += 1
            if requires_confirmation:
                totals["requires_confirmation"] += 1
            if error_code:
                totals["errors"] += 1

            self._increment("by_source", source)
            self._increment("by_mode", mode)
            if action:
                self._increment("by_action", action)
            if error_code:
                self._increment("by_error_code", error_code)

            dominant = dominant_stage(durations)
            if dominant:
                self._increment("by_dominant_stage", dominant)

            self._add_duration(
                durations_snapshot,
                "transcription_seconds",
                durations.get("transcription_seconds", 0.0),
            )
            self._add_duration(
                durations_snapshot,
                "parsing_seconds",
                durations.get("parsing_seconds", 0.0),
            )
            self._add_duration(
                durations_snapshot,
                "execution_seconds",
                durations.get("execution_seconds", 0.0),
            )
            self._add_duration(
                durations_snapshot,
                "total_seconds",
                durations.get("total_seconds", 0.0),
            )

            self._snapshot["generated_at_utc"] = utc_timestamp()
            self._persist_locked()

    def snapshot(self) -> dict[str, object]:
        with self._lock:
            return self._snapshot_payload()

    def prom_text(self) -> str:
        return self._prom_text(self.snapshot())

    def _prom_text(self, snapshot: dict[str, object]) -> str:
        lines = [
            "# HELP tfg_gateway_commands_total Total processed gateway commands.",
            "# TYPE tfg_gateway_commands_total counter",
            f"tfg_gateway_commands_total {snapshot['totals']['commands']}",
            "# HELP tfg_gateway_errors_total Total gateway errors.",
            "# TYPE tfg_gateway_errors_total counter",
            f"tfg_gateway_errors_total {snapshot['totals']['errors']}",
            "# HELP tfg_gateway_requires_confirmation_total Total commands requiring confirmation.",
            "# TYPE tfg_gateway_requires_confirmation_total counter",
            (
                "tfg_gateway_requires_confirmation_total "
                f"{snapshot['totals']['requires_confirmation']}"
            ),
        ]

        for label, mapping in (
            ("source", snapshot["by_source"]),
            ("action", snapshot["by_action"]),
            ("mode", snapshot["by_mode"]),
            ("error_code", snapshot["by_error_code"]),
            ("dominant_stage", snapshot["by_dominant_stage"]),
        ):
            for key, value in mapping.items():
                escaped_key = str(key).replace("\\", "\\\\").replace('"', '\\"')
                metric_name = f"tfg_gateway_by_{label}_total"
                lines.append(f'{metric_name}{{{label}="{escaped_key}"}} {value}')

        averages = snapshot["averages"]
        lines.extend(
            [
                "# HELP tfg_gateway_average_transcription_seconds Average transcription duration.",
                "# TYPE tfg_gateway_average_transcription_seconds gauge",
                f"tfg_gateway_average_transcription_seconds {averages['transcription_seconds']}",
                "# HELP tfg_gateway_average_parsing_seconds Average parsing duration.",
                "# TYPE tfg_gateway_average_parsing_seconds gauge",
                f"tfg_gateway_average_parsing_seconds {averages['parsing_seconds']}",
                "# HELP tfg_gateway_average_execution_seconds Average execution duration.",
                "# TYPE tfg_gateway_average_execution_seconds gauge",
                f"tfg_gateway_average_execution_seconds {averages['execution_seconds']}",
                "# HELP tfg_gateway_average_total_seconds Average end-to-end duration.",
                "# TYPE tfg_gateway_average_total_seconds gauge",
                f"tfg_gateway_average_total_seconds {averages['total_seconds']}",
            ]
        )
        return "\n".join(lines) + "\n"

    def _persist(self) -> None:
        with self._lock:
            self._persist_locked()

    def _persist_locked(self) -> None:
        payload = self._snapshot_payload()
        self.metrics_json_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        self.metrics_prom_path.write_text(self._prom_text(payload), encoding="utf-8")

    def _snapshot_payload(self) -> dict[str, object]:
        payload = deepcopy(self._snapshot)
        durations = payload["durations"]
        payload["averages"] = {
            "transcription_seconds": self._average(
                durations["transcription_seconds_total"],
                durations["transcription_seconds_count"],
            ),
            "parsing_seconds": self._average(
                durations["parsing_seconds_total"],
                durations["parsing_seconds_count"],
            ),
            "execution_seconds": self._average(
                durations["execution_seconds_total"],
                durations["execution_seconds_count"],
            ),
            "total_seconds": self._average(
                durations["total_seconds_total"],
                durations["total_seconds_count"],
            ),
        }
        payload["paths"] = {
            "metrics_json": str(self.metrics_json_path),
            "metrics_prom": str(self.metrics_prom_path),
        }
        return payload

    def _increment(self, section: str, key: str) -> None:
        bucket = self._snapshot[section]
        bucket[key] = bucket.get(key, 0) + 1

    def _add_duration(
        self, durations_snapshot: dict[str, float | int], prefix: str, value: float
    ) -> None:
        total_key = f"{prefix}_total"
        count_key = f"{prefix}_count"
        durations_snapshot[total_key] += float(value)
        durations_snapshot[count_key] += 1

    @staticmethod
    def _average(total: float, count: int) -> float:
        if count <= 0:
            return 0.0
        return round(float(total) / float(count), 6)
