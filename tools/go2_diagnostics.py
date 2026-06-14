"""Diagnostico one-shot read-only del Go2 (pre-laboratorio). Logica pura, offline.

Dado un snapshot ya parseado del robot (bateria, temperatura de motor, fallo, edad
del ultimo heartbeat del enlace), produce un informe consolidado de "esta el robot
sano para moverse" REUTILIZANDO los mismos guards de la capa de seguridad
(`RobotHealthGuard`, `LinkWatchdog`), de modo que los umbrales no pueden divergir
de los reales. NO conecta ni publica nada.

Uso como modulo (testeable) o como CLI con un snapshot JSON:
    python tools/go2_diagnostics.py --snapshot estado.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from task_manager.link_watchdog import LinkWatchdog
from task_manager.robot_health_guard import RobotHealthGuard


def diagnose(
    *,
    battery_soc: float | None = None,
    motor_temp_c: float | None = None,
    fault: bool = False,
    link_age_s: float | None = None,
) -> dict[str, object]:
    """Informe consolidado de salud/enlace usando los guards reales.

    `link_age_s` es la edad (s) del ultimo heartbeat del enlace (None = nunca).
    """
    health = RobotHealthGuard()
    health.update(battery_soc=battery_soc, motor_temp_c=motor_temp_c, fault=fault)

    # Reutiliza LinkWatchdog con reloj inyectado para mapear edad -> estado, sin
    # duplicar sus umbrales.
    clock = {"t": 0.0}
    watchdog = LinkWatchdog(clock=lambda: clock["t"])
    if link_age_s is not None:
        watchdog.heartbeat()
        clock["t"] = float(link_age_s)
    link_state = watchdog.state().value
    link_ok = watchdog.allows_motion()

    health_status = health.status()
    motion_ready = bool(health_status["allows_motion"]) and link_ok

    reasons: list[str] = list(health_status["critical_reasons"])
    if not link_ok:
        reasons.append(f"enlace {link_state}")
    warnings = list(health_status["warnings"])

    if reasons:
        overall = "FAIL"
    elif warnings:
        overall = "WARN"
    else:
        overall = "PASS"

    return {
        "overall": overall,
        "motion_ready": motion_ready,
        "battery_soc": battery_soc,
        "motor_temp_c": motor_temp_c,
        "fault": bool(fault),
        "health_allows_motion": bool(health_status["allows_motion"]),
        "link": {
            "age_s": link_age_s,
            "state": link_state,
            "allows_motion": link_ok,
        },
        "warnings": warnings,
        "blocking_reasons": reasons,
        "note": "Diagnostico read-only; no acciona ni publica al robot.",
    }


def _load_snapshot(path: str | None) -> dict[str, object]:
    if not path:
        return {}
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def _optional_float(value: object, field_name: str) -> float | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError(f"{field_name} debe ser numerico, no booleano.")
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} debe ser numerico o null.") from exc


def _optional_bool(value: object, field_name: str) -> bool:
    if value is None or value == "":
        return False
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in {0, 1}:
        return bool(value)
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"true", "1", "yes", "si", "sí"}:
            return True
        if normalized in {"false", "0", "no"}:
            return False
    raise ValueError(f"{field_name} debe ser booleano.")


def _diagnose_kwargs_from_snapshot(snapshot: dict[str, object]) -> dict[str, object]:
    return {
        "battery_soc": _optional_float(snapshot.get("battery_soc"), "battery_soc"),
        "motor_temp_c": _optional_float(
            snapshot.get("motor_temp_c"), "motor_temp_c"
        ),
        "fault": _optional_bool(snapshot.get("fault", False), "fault"),
        "link_age_s": _optional_float(snapshot.get("link_age_s"), "link_age_s"),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Diagnostico read-only del Go2")
    parser.add_argument(
        "--snapshot", help="JSON con battery_soc/motor_temp_c/fault/link_age_s"
    )
    args = parser.parse_args(argv)
    try:
        snap = _load_snapshot(args.snapshot)
        report = diagnose(**_diagnose_kwargs_from_snapshot(snap))
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        report = {
            "overall": "FAIL",
            "motion_ready": False,
            "blocking_reasons": [f"snapshot invalido: {exc}"],
            "note": "Diagnostico read-only; no acciona ni publica al robot.",
        }
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report["overall"] != "FAIL" else 1


if __name__ == "__main__":
    sys.exit(main())
