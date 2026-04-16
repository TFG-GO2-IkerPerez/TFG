from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen


SECRET_PATTERNS = ("token", "password", "secret", "key")


def repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def run_command(
    command: list[str],
    *,
    cwd: Path | None = None,
    timeout_seconds: int = 30,
) -> dict[str, object]:
    try:
        completed = subprocess.run(
            command,
            cwd=str(cwd) if cwd else None,
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            encoding="utf-8",
            errors="replace",
        )
    except FileNotFoundError as exc:
        return {
            "ok": False,
            "returncode": None,
            "command": command,
            "stdout": "",
            "stderr": str(exc),
        }
    except subprocess.TimeoutExpired as exc:
        return {
            "ok": False,
            "returncode": None,
            "command": command,
            "stdout": exc.stdout or "",
            "stderr": f"Timeout after {timeout_seconds}s",
        }

    return {
        "ok": completed.returncode == 0,
        "returncode": completed.returncode,
        "command": command,
        "stdout": completed.stdout,
        "stderr": completed.stderr,
    }


def json_lines_command(
    command: list[str], *, cwd: Path | None = None
) -> list[dict[str, object]]:
    result = run_command(command, cwd=cwd)
    if not result["ok"]:
        return []
    rows: list[dict[str, object]] = []
    for line in str(result["stdout"]).splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def json_command(
    command: list[str], *, cwd: Path | None = None
) -> dict[str, object] | list[object] | None:
    result = run_command(command, cwd=cwd)
    if not result["ok"]:
        return None
    stdout = str(result["stdout"]).strip()
    if not stdout:
        return None
    try:
        return json.loads(stdout)
    except json.JSONDecodeError:
        return None


def http_get_json(url: str, *, timeout_seconds: int = 5) -> dict[str, object]:
    request = Request(url, headers={"Accept": "application/json"})
    try:
        with urlopen(request, timeout=timeout_seconds) as response:  # noqa: S310
            payload = response.read().decode("utf-8")
    except URLError as exc:
        return {"ok": False, "error": str(exc), "url": url}
    except OSError as exc:
        return {"ok": False, "error": str(exc), "url": url}

    try:
        body = json.loads(payload)
    except json.JSONDecodeError:
        return {
            "ok": False,
            "error": "Invalid JSON response",
            "url": url,
            "raw": payload,
        }

    return {"ok": True, "url": url, "body": body}


def write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def sanitize_env_file(path: Path) -> list[str]:
    if not path.exists():
        return []

    sanitized: list[str] = []
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#") or "=" not in raw_line:
            sanitized.append(raw_line)
            continue
        key, value = raw_line.split("=", 1)
        lower_key = key.strip().lower()
        if any(pattern in lower_key for pattern in SECRET_PATTERNS):
            sanitized.append(f"{key}=<redacted>")
        else:
            sanitized.append(f"{key}={value}")
    return sanitized


def read_jsonl_tail(path: Path, *, limit: int = 20) -> list[dict[str, object]]:
    if not path.exists():
        return []
    rows: list[dict[str, object]] = []
    for raw_line in path.read_text(encoding="utf-8").splitlines()[-limit:]:
        line = raw_line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            rows.append({"raw": line})
    return rows


def command_exists(name: str) -> bool:
    return shutil.which(name) is not None


def load_dotenv_map(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    env_map: dict[str, str] = {}
    pattern = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)=(.*)$")
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        match = pattern.match(raw_line)
        if not match:
            continue
        env_map[match.group(1)] = match.group(2).strip()
    return env_map


def host_summary() -> dict[str, object]:
    return {
        "platform": platform.system(),
        "platform_release": platform.release(),
        "platform_version": platform.version(),
        "machine": platform.machine(),
        "python": sys.version,
        "cwd": os.getcwd(),
    }


def resolve_host_path(
    raw_path: str | Path, *, repo_root_path: Path | None = None
) -> Path:
    repo_base = repo_root_path or repo_root()
    candidate = Path(str(raw_path))
    raw_text = str(raw_path)
    if raw_text.startswith("/workspace/"):
        return repo_base / raw_text.removeprefix("/workspace/")
    if raw_text == "/workspace":
        return repo_base
    return candidate
