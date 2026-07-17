#!/usr/bin/env python3
"""Run a semantic campaign with AC and GPU-temperature pause guards."""

from __future__ import annotations

import argparse
import os
import re
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
CAMPAIGN_WRAPPER = REPO_ROOT / "scripts" / "run_semantic_training_campaign.sh"
CAMPAIGN_RE = re.compile(r"[a-z0-9][a-z0-9._-]*")
VALID_PROFILES = {"all", "balanced", "capacity", "conservative", "final"}


def _timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _ac_power_online() -> bool | None:
    states: list[bool] = []
    for path in Path("/sys/class/power_supply").glob("*/online"):
        try:
            states.append(path.read_text(encoding="utf-8").strip() == "1")
        except OSError:
            continue
    return any(states) if states else None


def _gpu_temperature_c() -> int | None:
    try:
        result = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=temperature.gpu",
                "--format=csv,noheader,nounits",
            ],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=False,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    try:
        return int(result.stdout.splitlines()[0].strip())
    except (IndexError, ValueError):
        return None


def pause_reason(
    *, ac_online: bool | None, temperature_c: int | None, limit_c: int
) -> str | None:
    if ac_online is False:
        return "ac_power_offline"
    if temperature_c is not None and temperature_c >= limit_c:
        return f"gpu_temperature_{temperature_c}c"
    return None


def build_campaign_command(campaign: str, profile: str) -> list[str]:
    if CAMPAIGN_RE.fullmatch(campaign) is None:
        raise ValueError("invalid campaign name")
    if profile not in VALID_PROFILES:
        raise ValueError("invalid training profile")
    return [
        str(CAMPAIGN_WRAPPER),
        "--campaign",
        campaign,
        "--profile",
        profile,
        "--execute",
        "--resume",
    ]


def _signal_group(process: subprocess.Popen[bytes], signum: int) -> None:
    if process.poll() is None:
        os.killpg(process.pid, signum)


def run_guarded(args: argparse.Namespace) -> int:
    command = build_campaign_command(args.campaign, args.profile)
    process = subprocess.Popen(command, cwd=REPO_ROOT, start_new_session=True)
    paused = False

    def stop(_signum: int, _frame: object) -> None:
        if paused:
            _signal_group(process, signal.SIGCONT)
        _signal_group(process, signal.SIGINT)

    previous_handlers = {
        signum: signal.signal(signum, stop)
        for signum in (signal.SIGINT, signal.SIGTERM)
    }
    try:
        while process.poll() is None:
            ac_online = _ac_power_online()
            temperature_c = _gpu_temperature_c()
            reason = pause_reason(
                ac_online=ac_online,
                temperature_c=temperature_c,
                limit_c=args.temperature_limit_c,
            )
            if reason is not None and not paused:
                _signal_group(process, signal.SIGSTOP)
                paused = True
                print(f"[{_timestamp()}] [GUARD] paused: {reason}", flush=True)
            elif (
                paused
                and ac_online is not False
                and (
                    temperature_c is None or temperature_c <= args.temperature_resume_c
                )
            ):
                _signal_group(process, signal.SIGCONT)
                paused = False
                print(
                    f"[{_timestamp()}] [GUARD] resumed: resources_ready",
                    flush=True,
                )
            time.sleep(args.poll_seconds)
        return int(process.returncode or 0)
    finally:
        if process.poll() is None:
            if paused:
                _signal_group(process, signal.SIGCONT)
            _signal_group(process, signal.SIGINT)
            try:
                process.wait(timeout=150)
            except subprocess.TimeoutExpired:
                _signal_group(process, signal.SIGTERM)
                process.wait(timeout=30)
        for signum, handler in previous_handlers.items():
            signal.signal(signum, handler)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--campaign", required=True)
    parser.add_argument("--profile", default="final")
    parser.add_argument("--temperature-limit-c", type=int, default=86)
    parser.add_argument("--temperature-resume-c", type=int, default=78)
    parser.add_argument("--poll-seconds", type=float, default=5.0)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if (
        args.poll_seconds <= 0
        or args.temperature_resume_c < 0
        or args.temperature_limit_c <= args.temperature_resume_c
    ):
        print("invalid guard thresholds", file=sys.stderr)
        return 2
    try:
        return run_guarded(args)
    except (OSError, ValueError) as exc:
        print(f"semantic campaign guard failed: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
