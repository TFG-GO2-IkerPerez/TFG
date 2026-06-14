"""Benchmark de seguridad de la parada (P2), estilo PawAI.

Calcula, de forma pura y determinista, dos metricas sobre una lista de eventos
de parada:

- `false_negatives`: paradas solicitadas que NUNCA se efectuaron (effected_ts
  None). DEBE ser 0; un solo falso-negativo invalida el benchmark.
- latencia de parada (effected_ts - requested_ts): P95, max y media.

No depende de ROS: en el laboratorio, `requested_ts` sale del log de auditoria de
comandos (StopMove) y `effected_ts` del instante en que la velocidad real cae a
~0 (sportmodestate). Aqui solo vive el calculo, validado offline.
"""

from __future__ import annotations

from typing import Iterable


def _percentile(sorted_values: list[float], pct: float) -> float:
    """Percentil por interpolacion lineal (pct en [0, 100])."""
    if not sorted_values:
        return 0.0
    if len(sorted_values) == 1:
        return sorted_values[0]
    rank = (pct / 100.0) * (len(sorted_values) - 1)
    low = int(rank)
    high = min(low + 1, len(sorted_values) - 1)
    frac = rank - low
    return sorted_values[low] + (sorted_values[high] - sorted_values[low]) * frac


def evaluate_stop_events(
    events: Iterable[dict[str, object]],
    max_latency_s: float = 0.5,
) -> dict[str, object]:
    """Evalua eventos de parada.

    Cada evento es {"requested_ts": float, "effected_ts": float | None}.
    Un evento sin `effected_ts` (None o ausente) cuenta como falso-negativo.
    """
    events = list(events)
    latencies: list[float] = []
    false_negatives = 0
    for event in events:
        requested = event.get("requested_ts")
        effected = event.get("effected_ts")
        if requested is None or effected is None:
            false_negatives += 1
            continue
        latency = float(effected) - float(requested)
        if latency < 0:
            # Un effected anterior al request es un dato corrupto: cuenta como FN.
            false_negatives += 1
            continue
        latencies.append(latency)

    latencies.sort()
    p95 = _percentile(latencies, 95.0)
    maximum = latencies[-1] if latencies else 0.0
    mean = sum(latencies) / len(latencies) if latencies else 0.0
    passed = false_negatives == 0 and p95 <= max_latency_s

    return {
        "samples": len(events),
        "effected": len(latencies),
        "false_negatives": false_negatives,
        "p95_latency_s": p95,
        "max_latency_s": maximum,
        "mean_latency_s": mean,
        "threshold_s": max_latency_s,
        "passed": passed,
    }


def extract_stop_events_from_audit(
    records: Iterable[dict[str, object]],
) -> list[dict[str, object]]:
    """Extrae solicitudes de parada (StopMove) de registros de auditoria.

    Devuelve eventos con `requested_ts` (de la marca del registro) y
    `effected_ts` None: el instante efectivo lo debe rellenar el smoke en vivo a
    partir de sportmodestate. Util para encadenar el benchmark con el log real.
    """
    from datetime import datetime

    events: list[dict[str, object]] = []
    for record in records:
        routing = record.get("vendor_routing")
        if not isinstance(routing, dict) or not routing.get("is_stop"):
            continue
        ts_raw = record.get("timestamp")
        requested_ts: float | None = None
        if isinstance(ts_raw, (int, float)):
            requested_ts = float(ts_raw)
        elif isinstance(ts_raw, str):
            try:
                requested_ts = datetime.fromisoformat(ts_raw).timestamp()
            except ValueError:
                requested_ts = None
        events.append({"requested_ts": requested_ts, "effected_ts": None})
    return events
