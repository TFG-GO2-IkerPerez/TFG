#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
python_bin="${PYTHON:-$repo_root/.venv/bin/python}"
if [[ ! -x "$python_bin" ]]; then
  python_bin="python3"
fi

exec "$python_bin" - "$repo_root" "$@" <<'PY'
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import re
import stat
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


RECORD_VERSION = "2026.05.go2-gate-evidence-v1"
SESSION_VERSION = "2026.05.go2-gate-session-v1"
REPORT_SCHEMA = "tfg.go2.gate-report.v2"
SESSION_PATTERN = re.compile(r"^[A-Za-z0-9._-]+$")
GIT_COMMIT_PATTERN = re.compile(r"[0-9a-f]{40}")
SHA256_PATTERN = re.compile(r"[0-9a-f]{64}")
DEFAULT_SAFE_PROFILE = "HARDWARE_SAFE_LAB"
DEFAULT_MAX_EVIDENCE_AGE_SECONDS = 900
EVIDENCE_DIGEST_FORMAT = "tfg.go2.evidence-content.v1"
TRACKED_WORKTREE_DIGEST_FORMAT = "tfg.go2.tracked-worktree.v1"
MAX_EVIDENCE_FILE_BYTES = 1024 * 1024 * 1024
MAX_EVIDENCE_DIRECTORY_BYTES = 4 * 1024 * 1024 * 1024
MAX_EVIDENCE_FILES = 10_000
MAX_EVIDENCE_DIRECTORIES = 10_000


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace(
        "+00:00", "Z"
    )


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=True) + "\n",
        encoding="utf-8",
    )


def write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        write_json(temporary, payload)
        temporary.replace(path)
    finally:
        if temporary.exists():
            temporary.unlink()


def load_json(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        fail(f"JSON ilegible en {path}: {exc}")
    if not isinstance(payload, dict):
        fail(f"JSON debe ser un objeto en {path}")
    return payload


def fail(message: str) -> None:
    raise SystemExit(f"[FAIL] {message}")


def parse_iso_datetime(value: object, *, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        fail(f"{field} debe ser ISO-8601 con zona horaria")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        fail(f"{field} debe ser ISO-8601 con zona horaria")
    if parsed.tzinfo is None:
        fail(f"{field} debe incluir zona horaria")
    return parsed.astimezone(timezone.utc)


def max_evidence_age_seconds() -> int:
    raw_value = os.environ.get(
        "TFG_GO2_GATE_MAX_AGE_SECONDS", str(DEFAULT_MAX_EVIDENCE_AGE_SECONDS)
    ).strip()
    try:
        value = int(raw_value)
    except ValueError:
        fail("TFG_GO2_GATE_MAX_AGE_SECONDS debe ser un entero positivo")
    if value <= 0:
        fail("TFG_GO2_GATE_MAX_AGE_SECONDS debe ser mayor que cero")
    return value


def canonical_payload_sha256(payload: dict[str, Any]) -> str:
    canonical = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def path_signature(path: Path) -> tuple[int, int, int, int, int, int]:
    try:
        metadata = path.lstat()
    except OSError as exc:
        fail(f"evidencia inaccesible: {path}: {exc}")
    return (
        metadata.st_dev,
        metadata.st_ino,
        metadata.st_mode,
        metadata.st_size,
        metadata.st_mtime_ns,
        metadata.st_ctime_ns,
    )


def safe_evidence_path(value: str) -> Path:
    candidate = Path(value).expanduser()
    if not candidate.is_absolute():
        candidate = Path.cwd() / candidate
    path = Path(os.path.abspath(str(candidate)))
    for ancestor in (path, *path.parents):
        if ancestor.is_symlink():
            fail(f"evidencia insegura: no se admiten enlaces simbolicos: {ancestor}")
    return path


def hash_regular_file(path: Path) -> tuple[str, int]:
    before = path_signature(path)
    if not stat.S_ISREG(before[2]):
        fail(f"evidencia insegura: se esperaba un archivo regular: {path}")
    size = before[3]
    if size > MAX_EVIDENCE_FILE_BYTES:
        fail(
            "evidencia demasiado grande "
            f"({size} bytes > {MAX_EVIDENCE_FILE_BYTES}): {path}"
        )
    digest = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError as exc:
        fail(f"evidencia ilegible: {path}: {exc}")
    if before != path_signature(path):
        fail(f"evidencia modificada durante el digest: {path}")
    return digest.hexdigest(), size


def digest_evidence(path: Path) -> dict[str, Any]:
    root_signature = path_signature(path)
    if stat.S_ISREG(root_signature[2]):
        digest, size = hash_regular_file(path)
        return {
            "algorithm": "sha256",
            "format": EVIDENCE_DIGEST_FORMAT,
            "kind": "file",
            "sha256": digest,
            "file_count": 1,
            "total_bytes": size,
        }
    if not stat.S_ISDIR(root_signature[2]):
        fail(f"evidencia insegura: se esperaba archivo o directorio: {path}")

    entries: list[dict[str, Any]] = []
    directory_signatures: dict[Path, tuple[int, int, int, int, int, int]] = {
        path: root_signature
    }
    file_count = 0
    directory_count = 1
    total_bytes = 0

    def walk(directory: Path, relative_directory: Path) -> None:
        nonlocal file_count, directory_count, total_bytes
        try:
            children = sorted(os.scandir(directory), key=lambda child: child.name)
        except OSError as exc:
            fail(f"directorio de evidencia ilegible: {directory}: {exc}")
        for child in children:
            child_path = Path(child.path)
            relative_path = relative_directory / child.name
            try:
                metadata = child_path.lstat()
            except OSError as exc:
                fail(f"evidencia inaccesible: {child_path}: {exc}")
            if stat.S_ISLNK(metadata.st_mode):
                fail(
                    "evidencia insegura: no se admiten enlaces simbolicos en directorios: "
                    f"{child_path}"
                )
            if stat.S_ISDIR(metadata.st_mode):
                directory_count += 1
                if directory_count > MAX_EVIDENCE_DIRECTORIES:
                    fail(
                        "directorio de evidencia excede el limite de directorios "
                        f"({MAX_EVIDENCE_DIRECTORIES})"
                    )
                directory_signatures[child_path] = path_signature(child_path)
                entries.append({"path": relative_path.as_posix(), "type": "directory"})
                walk(child_path, relative_path)
                continue
            if not stat.S_ISREG(metadata.st_mode):
                fail(f"evidencia insegura: tipo de archivo no admitido: {child_path}")
            file_count += 1
            if file_count > MAX_EVIDENCE_FILES:
                fail(
                    "directorio de evidencia excede el limite de archivos "
                    f"({MAX_EVIDENCE_FILES})"
                )
            digest, size = hash_regular_file(child_path)
            total_bytes += size
            if total_bytes > MAX_EVIDENCE_DIRECTORY_BYTES:
                fail(
                    "directorio de evidencia demasiado grande "
                    f"({total_bytes} bytes > {MAX_EVIDENCE_DIRECTORY_BYTES})"
                )
            entries.append(
                {
                    "path": relative_path.as_posix(),
                    "type": "file",
                    "sha256": digest,
                    "size": size,
                }
            )

    walk(path, Path("."))
    if file_count == 0:
        fail(f"directorio de evidencia sin archivos: {path}")
    for directory, signature in directory_signatures.items():
        if signature != path_signature(directory):
            fail(f"directorio de evidencia modificado durante el digest: {directory}")
    manifest = {
        "format": EVIDENCE_DIGEST_FORMAT,
        "kind": "directory",
        "entries": entries,
    }
    return {
        "algorithm": "sha256",
        "format": EVIDENCE_DIGEST_FORMAT,
        "kind": "directory",
        "sha256": canonical_payload_sha256(manifest),
        "file_count": file_count,
        "total_bytes": total_bytes,
    }


def validate_evidence_digest(value: object, *, location: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        fail(f"registro PASS sin evidence_digest valido en {location}")
    expected = {
        "algorithm": "sha256",
        "format": EVIDENCE_DIGEST_FORMAT,
    }
    for field, expected_value in expected.items():
        if value.get(field) != expected_value:
            fail(f"evidence_digest.{field} invalido en {location}")
    if value.get("kind") not in {"file", "directory"}:
        fail(f"evidence_digest.kind invalido en {location}")
    if not isinstance(value.get("sha256"), str) or not SHA256_PATTERN.fullmatch(
        value["sha256"]
    ):
        fail(f"evidence_digest.sha256 invalido en {location}")
    for field in ("file_count", "total_bytes"):
        field_value = value.get(field)
        if isinstance(field_value, bool) or not isinstance(field_value, int) or field_value < 0:
            fail(f"evidence_digest.{field} invalido en {location}")
    if value["kind"] == "file" and value["file_count"] != 1:
        fail(f"evidence_digest.file_count invalido para archivo en {location}")
    return dict(value)


def evidence_digest_matches(
    expected: dict[str, Any], actual: dict[str, Any]
) -> bool:
    return (
        expected.get("algorithm") == actual.get("algorithm")
        and expected.get("format") == actual.get("format")
        and expected.get("kind") == actual.get("kind")
        and expected.get("file_count") == actual.get("file_count")
        and expected.get("total_bytes") == actual.get("total_bytes")
        and isinstance(expected.get("sha256"), str)
        and isinstance(actual.get("sha256"), str)
        and hmac.compare_digest(expected["sha256"], actual["sha256"])
    )


def verify_evidence_binding(
    *,
    evidence_path: object,
    evidence_digest: object,
    evidence_sha256: object,
    location: str,
) -> dict[str, Any]:
    if not isinstance(evidence_path, str) or not evidence_path.strip():
        fail(f"evidencia PASS sin ruta valida en {location}")
    expected = validate_evidence_digest(evidence_digest, location=location)
    if evidence_sha256 != expected["sha256"]:
        fail(f"evidence_sha256 no coincide con evidence_digest en {location}")
    actual = digest_evidence(safe_evidence_path(evidence_path))
    if not evidence_digest_matches(expected, actual):
        fail(f"evidencia PASS modificada o sustituida desde record en {location}")
    return expected


def git_output(*arguments: str) -> str:
    try:
        completed = subprocess.run(
            ["git", "-C", str(repo_root), *arguments],
            check=False,
            capture_output=True,
            text=True,
        )
    except OSError:
        return ""
    return completed.stdout.strip() if completed.returncode == 0 else ""


def git_metadata() -> dict[str, str]:
    return {
        "commit": git_output("rev-parse", "HEAD"),
        "branch": git_output("branch", "--show-current"),
    }


def tracked_worktree_digest(*, commit: str) -> dict[str, Any]:
    """Fingerprint the exact working bytes of every tracked path, in Git order."""
    try:
        completed = subprocess.run(
            ["git", "-C", str(repo_root), "ls-files", "-z"],
            check=False,
            capture_output=True,
        )
    except OSError as exc:
        fail(f"no se pudo enumerar el arbol Git rastreado: {exc}")
    if completed.returncode != 0:
        fail("no se pudo enumerar el arbol Git rastreado")

    digest = hashlib.sha256()
    digest.update(f"{TRACKED_WORKTREE_DIGEST_FORMAT}\0".encode("ascii"))
    file_count = 0
    for raw_path in sorted(path for path in completed.stdout.split(b"\0") if path):
        try:
            relative_path = raw_path.decode("utf-8", errors="surrogateescape")
        except UnicodeDecodeError:
            fail("ruta rastreada Git no valida para el digest")
        path = repo_root / relative_path
        try:
            metadata = path.lstat()
        except OSError as exc:
            fail(f"archivo rastreado inaccesible para el digest: {relative_path}: {exc}")
        if stat.S_ISREG(metadata.st_mode):
            try:
                content = path.read_bytes()
            except OSError as exc:
                fail(f"archivo rastreado ilegible para el digest: {relative_path}: {exc}")
            kind = b"file"
        elif stat.S_ISLNK(metadata.st_mode):
            try:
                content = os.readlink(path).encode("utf-8", errors="surrogateescape")
            except OSError as exc:
                fail(f"enlace rastreado ilegible para el digest: {relative_path}: {exc}")
            kind = b"symlink"
        else:
            fail(f"tipo de archivo rastreado no admitido para el digest: {relative_path}")
        try:
            after = path.lstat()
        except OSError as exc:
            fail(f"archivo rastreado inaccesible tras el digest: {relative_path}: {exc}")
        if (
            metadata.st_mode,
            metadata.st_size,
            metadata.st_mtime_ns,
            metadata.st_ctime_ns,
        ) != (
            after.st_mode,
            after.st_size,
            after.st_mtime_ns,
            after.st_ctime_ns,
        ):
            fail(f"archivo rastreado modificado durante el digest: {relative_path}")
        digest.update(len(raw_path).to_bytes(8, "big"))
        digest.update(raw_path)
        digest.update(len(kind).to_bytes(1, "big"))
        digest.update(kind)
        digest.update((metadata.st_mode & 0o7777).to_bytes(4, "big"))
        digest.update(len(content).to_bytes(8, "big"))
        digest.update(content)
        file_count += 1
    return {
        "format": TRACKED_WORKTREE_DIGEST_FORMAT,
        "algorithm": "sha256",
        "commit": commit,
        "sha256": digest.hexdigest(),
        "tracked_file_count": file_count,
    }


def validate_actuating_source_binding(report: dict[str, Any], *, report_path: Path) -> None:
    profile = report.get("profile")
    if not isinstance(profile, dict) or profile.get("actuating") is not True:
        return
    git = report.get("git")
    binding = report.get("tracked_worktree")
    if not isinstance(git, dict) or not isinstance(binding, dict):
        fail(f"informe actuante sin binding Git/worktree valido: {report_path}")
    report_commit = git.get("commit")
    if not isinstance(report_commit, str) or not GIT_COMMIT_PATTERN.fullmatch(report_commit):
        fail(f"informe actuante sin commit Git valido: {report_path}")
    if binding.get("format") != TRACKED_WORKTREE_DIGEST_FORMAT or binding.get("algorithm") != "sha256":
        fail(f"informe actuante con formato de worktree no admitido: {report_path}")
    if binding.get("commit") != report_commit:
        fail(f"informe actuante con commit worktree incoherente: {report_path}")
    if not isinstance(binding.get("sha256"), str) or not SHA256_PATTERN.fullmatch(binding["sha256"]):
        fail(f"informe actuante con digest worktree invalido: {report_path}")
    if isinstance(binding.get("tracked_file_count"), bool) or not isinstance(binding.get("tracked_file_count"), int) or binding["tracked_file_count"] < 1:
        fail(f"informe actuante con numero de archivos rastreados invalido: {report_path}")

    current_git = git_metadata()
    if current_git["commit"] != report_commit:
        fail(f"informe actuante no corresponde al commit actual: {report_path}")
    current_binding = tracked_worktree_digest(commit=current_git["commit"])
    if binding != current_binding:
        fail(f"informe actuante no corresponde al worktree rastreado actual: {report_path}")


def normalize_profile_name(value: str) -> str:
    return value.strip().upper()


def dedupe(sequence: list[str]) -> list[str]:
    ordered: list[str] = []
    seen: set[str] = set()
    for item in sequence:
        if item in seen:
            continue
        seen.add(item)
        ordered.append(item)
    return ordered


repo_root = Path(sys.argv[1]).resolve()
evidence_root = Path(
    os.environ.get(
        "TFG_GO2_GATE_EVIDENCE_ROOT",
        str(repo_root / "var" / "go2_lab_safe" / "gate_evidence"),
    )
).resolve()
manifest_path = repo_root / "config" / "lab" / "go2_real_adapter_contract.json"
manifest = load_json(manifest_path)
gate_by_id = {
    str(item["id"]): item
    for item in manifest.get("activation_gates", [])
    if isinstance(item, dict) and item.get("id")
}
if not gate_by_id:
    fail("manifest sin activation_gates")

profile_by_name = {
    str(name): profile
    for name, profile in manifest.get("profiles", {}).items()
    if isinstance(profile, dict)
}
if not profile_by_name:
    fail("manifest sin perfiles Go2")

global_required_gates = dedupe(
    [
        str(gate_id)
        for gate_id in manifest.get("global_required_gates", [])
        if str(gate_id).strip()
    ]
)
if not global_required_gates:
    fail("manifest sin global_required_gates")

unknown_global_gates = sorted(
    gate_id for gate_id in global_required_gates if gate_id not in gate_by_id
)
if unknown_global_gates:
    fail(f"global_required_gates desconocidos en manifest: {unknown_global_gates}")


def profile_required_gates(profile_name: str) -> list[str]:
    profile = profile_by_name.get(profile_name)
    if profile is None:
        fail(f"perfil desconocido en manifest: {profile_name}")
    values = profile.get("required_runtime_gates", [])
    if not isinstance(values, list) or not values:
        fail(f"perfil sin required_runtime_gates explicito: {profile_name}")
    gate_ids = [str(value) for value in values if str(value).strip()]
    if len(gate_ids) != len(values):
        fail(f"perfil con gate vacio en required_runtime_gates: {profile_name}")
    if len(gate_ids) != len(set(gate_ids)):
        duplicates = sorted(
            {gate_id for gate_id in gate_ids if gate_ids.count(gate_id) > 1}
        )
        fail(
            "perfil con gates duplicados en required_runtime_gates: "
            f"{profile_name} -> {duplicates}"
        )
    unknown = sorted(gate_id for gate_id in gate_ids if gate_id not in gate_by_id)
    if unknown:
        fail(
            "perfil con gates desconocidos en required_runtime_gates: "
            f"{profile_name} -> {unknown}"
        )
    missing_global = sorted(
        gate_id for gate_id in global_required_gates if gate_id not in gate_ids
    )
    if missing_global:
        fail(
            "perfil sin gates globales obligatorios: "
            f"{profile_name} -> {missing_global}"
        )
    canonical_target = normalize_profile_name(
        str(profile.get("canonical_target_profile", profile_name))
    )
    if canonical_target != profile_name:
        fail(
            "perfil con canonical_target_profile incoherente: "
            f"{profile_name} -> {canonical_target}"
        )
    return gate_ids


for known_profile in sorted(profile_by_name):
    profile_required_gates(known_profile)


parser = argparse.ArgumentParser(
    description="Registra evidencia presencial Go2 sin habilitar publicacion fisica."
)
subparsers = parser.add_subparsers(dest="command", required=True)

init_parser = subparsers.add_parser(
    "init",
    help="Inicia una sesion de evidencia append-only.",
)
init_parser.add_argument("--session", required=True)
init_parser.add_argument("--operator", required=True)
init_parser.add_argument(
    "--profile",
    choices=sorted(profile_by_name),
    default=DEFAULT_SAFE_PROFILE,
    help=(
        "Perfil canonico de destino. SAFE es el valor por defecto; "
        "los perfiles actuantes deben declararse de forma explicita."
    ),
)
init_parser.add_argument("--note", default="")

record_parser = subparsers.add_parser(
    "record",
    help="Anade evidencia explicita para un gate.",
)
record_parser.add_argument("--session", required=True)
record_parser.add_argument("--gate", required=True, choices=sorted(gate_by_id))
record_parser.add_argument("--status", required=True, choices=("PENDING", "PASS", "FAIL"))
record_parser.add_argument("--operator", required=True)
record_parser.add_argument("--witness", default="")
record_parser.add_argument("--evidence", default="")
record_parser.add_argument("--note", default="")

report_parser = subparsers.add_parser(
    "report",
    help="Resume la ultima evidencia de cada gate.",
)
report_parser.add_argument("--session")
report_parser.add_argument(
    "--profile",
    choices=sorted(profile_by_name),
    help="Perfil canonico de destino. Es obligatorio en perfiles actuantes.",
)

validate_parser = subparsers.add_parser(
    "validate",
    help="Valida de forma read-only el sello y los digest de un informe v2.",
)
validate_parser.add_argument("--report", required=True)

args = parser.parse_args(sys.argv[2:])
evidence_root.mkdir(parents=True, exist_ok=True)


def session_dir(session_id: str) -> Path:
    if not SESSION_PATTERN.fullmatch(session_id):
        fail(
            "session debe usar solo letras, numeros, punto, punto medio, "
            "subrayado o separador corto"
        )
    return evidence_root / session_id


def latest_session_id() -> str:
    sessions = [
        path for path in evidence_root.iterdir() if (path / "session.json").is_file()
    ]
    if not sessions:
        fail("no hay sesiones; ejecuta init primero")
    return max(
        sessions,
        key=lambda path: (path / "session.json").stat().st_mtime_ns,
    ).name


def load_session(directory: Path) -> dict[str, Any]:
    session_path = directory / "session.json"
    if not session_path.is_file():
        fail(f"sesion no inicializada: {directory.name}")
    session = load_json(session_path)
    if not isinstance(session, dict):
        fail(f"session.json invalido en {directory}")
    if session.get("version") != SESSION_VERSION:
        fail(f"session.json con version no admitida en {directory}")
    if session.get("session_id") != directory.name:
        fail(f"session.json no coincide con el directorio de sesion: {directory.name}")
    parse_iso_datetime(session.get("created_at"), field="session.created_at")
    if not isinstance(session.get("operator"), str) or not session["operator"].strip():
        fail(f"session.json sin operator valido en {directory}")
    policy = session.get("policy")
    if not isinstance(policy, dict):
        fail(f"session.json sin policy valida en {directory}")
    if policy.get("control_publish_remains_disabled") is not True:
        fail(f"session.json debe mantener control publish deshabilitado en {directory}")
    if policy.get("activation_effect") != "none":
        fail(f"session.json debe mantener activation_effect=none en {directory}")
    return session


def session_profile_name(session: dict[str, Any]) -> str:
    profile_name = normalize_profile_name(
        str(session.get("canonical_target_profile", DEFAULT_SAFE_PROFILE))
    )
    if profile_name not in profile_by_name:
        fail(f"perfil canonico de sesion desconocido: {profile_name}")
    return profile_name


def session_profile_is_actuating(session: dict[str, Any]) -> bool:
    return bool(profile_by_name[session_profile_name(session)].get("actuating", False))


def resolve_report_profile(*, requested_profile: str | None, session: dict[str, Any]) -> str:
    session_profile = session_profile_name(session)
    normalized_requested = (
        normalize_profile_name(requested_profile) if requested_profile else ""
    )
    if normalized_requested:
        if normalized_requested not in profile_by_name:
            fail(f"perfil de informe desconocido: {normalized_requested}")
        if normalized_requested != session_profile:
            fail(
                "perfil solicitado no coincide con la sesion: "
                f"{normalized_requested} != {session_profile}"
            )
        return normalized_requested
    if session_profile_is_actuating(session):
        fail(
            "report exige --profile explicito para perfiles actuantes; "
            f"sesion={session_profile}"
        )
    return session_profile


def validate_record(
    record: object,
    *,
    session_id: str,
    location: str,
) -> dict[str, Any]:
    if not isinstance(record, dict):
        fail(f"registro invalido en {location}")
    if record.get("version") != RECORD_VERSION:
        fail(f"registro con version no admitida en {location}")
    if record.get("session_id") != session_id:
        fail(f"registro de otra sesion en {location}")
    gate_id = record.get("gate_id")
    if not isinstance(gate_id, str) or gate_id not in gate_by_id:
        fail(f"registro con gate_id invalido en {location}")
    status = record.get("status")
    if status not in {"PENDING", "PASS", "FAIL"}:
        fail(f"registro con status invalido en {location}")
    parse_iso_datetime(record.get("recorded_at"), field=f"{location}.recorded_at")
    if not isinstance(record.get("operator"), str) or not record["operator"].strip():
        fail(f"registro sin operator valido en {location}")
    if not isinstance(record.get("witness"), str):
        fail(f"registro con witness invalido en {location}")
    if not isinstance(record.get("evidence_path"), str):
        fail(f"registro con evidence_path invalido en {location}")
    if record.get("activation_effect") != "none":
        fail(f"registro debe mantener activation_effect=none en {location}")
    if status == "PASS" and (
        not record["witness"].strip() or not record["evidence_path"].strip()
    ):
        fail(f"registro PASS sin testigo o evidencia en {location}")
    if status == "PASS":
        evidence_digest = validate_evidence_digest(
            record.get("evidence_digest"), location=location
        )
        if record.get("evidence_sha256") != evidence_digest["sha256"]:
            fail(f"registro PASS con evidence_sha256 invalido en {location}")
    elif record.get("evidence_digest") is not None or record.get("evidence_sha256") is not None:
        fail(f"registro no PASS no puede incluir evidence_digest en {location}")
    return record


def latest_records_for_session(
    directory: Path,
    *,
    session_id: str,
) -> dict[str, dict[str, Any]]:
    records_path = directory / "records.jsonl"
    latest_records: dict[str, dict[str, Any]] = {}
    if not records_path.is_file():
        return latest_records
    try:
        lines = records_path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError) as exc:
        fail(f"records.jsonl ilegible en {directory}: {exc}")
    for line_number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            raw_record = json.loads(line)
        except json.JSONDecodeError as exc:
            fail(f"records.jsonl invalido en linea {line_number}: {exc.msg}")
        record = validate_record(
            raw_record,
            session_id=session_id,
            location=f"records.jsonl:{line_number}",
        )
        latest_records[record["gate_id"]] = record
    return latest_records


def validate_session_contract(
    session: dict[str, Any],
    *,
    profile_name: str,
    required_gate_ids: list[str],
    profile_required_gate_ids: list[str],
) -> None:
    if session_profile_name(session) != profile_name:
        fail("perfil canonico de sesion no coincide con el informe")
    if session.get("required_gates") != required_gate_ids:
        fail("session.required_gates no coincide con el manifiesto actual")
    if session.get("global_required_gates") != global_required_gates:
        fail("session.global_required_gates no coincide con el manifiesto actual")
    if session.get("profile_required_gates") != profile_required_gate_ids:
        fail("session.profile_required_gates no coincide con el manifiesto actual")
    expected_actuating = bool(profile_by_name[profile_name].get("actuating", False))
    if session.get("profile_is_actuating") is not expected_actuating:
        fail("session.profile_is_actuating no coincide con el manifiesto actual")


def validate_current_report(report_path: Path) -> None:
    report = load_json(report_path)
    if report.get("schema") != REPORT_SCHEMA:
        fail(f"informe con schema no admitido: {report_path}")
    integrity = report.get("integrity")
    if not isinstance(integrity, dict):
        fail(f"informe sin integrity SHA-256: {report_path}")
    claimed_digest = integrity.get("canonical_payload_sha256")
    if integrity.get("algorithm") != "sha256" or not isinstance(
        claimed_digest, str
    ) or not SHA256_PATTERN.fullmatch(claimed_digest):
        fail(f"integrity invalida en informe: {report_path}")
    canonical_payload = {
        key: value for key, value in report.items() if key != "integrity"
    }
    if not hmac.compare_digest(
        claimed_digest, canonical_payload_sha256(canonical_payload)
    ):
        fail(f"integrity.canonical_payload_sha256 no coincide con el informe: {report_path}")

    required_results = report.get("required_results")
    evidences = report.get("evidences")
    gates = report.get("gates")
    if not isinstance(required_results, dict) or not isinstance(evidences, dict):
        fail(f"informe sin required_results/evidences validos: {report_path}")
    if not isinstance(gates, list):
        fail(f"informe sin gates validos: {report_path}")
    gate_results: dict[str, dict[str, Any]] = {}
    for gate in gates:
        if isinstance(gate, dict) and isinstance(gate.get("id"), str):
            gate_results[gate["id"]] = gate

    def validate_report_binding(
        binding: object,
        *,
        gate_id: str,
        location: str,
    ) -> None:
        if not isinstance(binding, dict):
            fail(f"binding de evidencia invalido para {gate_id} en {location}")
        if binding.get("status") != "PASS":
            return
        digest = verify_evidence_binding(
            evidence_path=binding.get("evidence_path"),
            evidence_digest=binding.get("evidence_digest"),
            evidence_sha256=binding.get("evidence_sha256"),
            location=f"{location}[{gate_id}]",
        )
        evidence = evidences.get(gate_id)
        if location == "required_results":
            if not isinstance(evidence, dict):
                fail(f"evidences sin entrada valida para {gate_id}")
            if (
                evidence.get("path") != binding.get("evidence_path")
                or evidence.get("sha256") != digest["sha256"]
                or evidence.get("digest") != digest
            ):
                fail(f"evidences no coincide con required_results para {gate_id}")

    for gate_id, result in required_results.items():
        if not isinstance(gate_id, str):
            fail(f"required_results con gate invalido en {report_path}")
        validate_report_binding(
            result, gate_id=gate_id, location="required_results"
        )
    for gate_id, result in gate_results.items():
        validate_report_binding(result, gate_id=gate_id, location="gates")
    validate_actuating_source_binding(report, report_path=report_path)


if args.command == "init":
    directory = session_dir(args.session)
    directory.mkdir(parents=True, exist_ok=True)
    session_path = directory / "session.json"
    if session_path.exists():
        fail(f"la sesion ya existe: {args.session}")
    selected_profile = normalize_profile_name(args.profile)
    required_gates = profile_required_gates(selected_profile)
    global_required_set = set(global_required_gates)
    profile_specific_gates = [
        gate_id for gate_id in required_gates if gate_id not in global_required_set
    ]
    payload = {
        "version": SESSION_VERSION,
        "session_id": args.session,
        "created_at": now_iso(),
        "operator": args.operator,
        "note": args.note,
        "canonical_target_profile": selected_profile,
        "profile_is_actuating": bool(
            profile_by_name[selected_profile].get("actuating", False)
        ),
        "policy": {
            "append_only_records": True,
            "control_publish_remains_disabled": True,
            "activation_effect": "none",
        },
        "manifest_version": manifest["version"],
        "global_required_gates": global_required_gates,
        "profile_required_gates": profile_specific_gates,
        "required_gates": required_gates,
    }
    write_json(session_path, payload)
    (directory / "records.jsonl").touch(exist_ok=True)
    print(f"[PASS] sesion de evidencia creada: {directory}")
    print("[INFO] Esta sesion no habilita publishers ni movimiento real.")
elif args.command == "record":
    directory = session_dir(args.session)
    load_session(directory)
    if args.status == "PASS":
        if not args.witness.strip():
            fail("PASS exige --witness")
        if not args.evidence.strip():
            fail("PASS exige --evidence")
        evidence_path = safe_evidence_path(args.evidence)
        evidence_digest = digest_evidence(evidence_path)
    else:
        evidence_path = (
            safe_evidence_path(args.evidence) if args.evidence else None
        )
        evidence_digest = None
    record = {
        "version": RECORD_VERSION,
        "session_id": args.session,
        "recorded_at": now_iso(),
        "gate_id": args.gate,
        "status": args.status,
        "operator": args.operator,
        "witness": args.witness,
        "evidence_path": str(evidence_path) if evidence_path else "",
        "evidence_digest": evidence_digest,
        "evidence_sha256": evidence_digest["sha256"] if evidence_digest else None,
        "note": args.note,
        "activation_effect": "none",
    }
    with (directory / "records.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=True) + "\n")
    print(f"[PASS] evidencia anadida: {args.gate}={args.status}")
    print("[INFO] El registro es informativo: publish_control sigue deshabilitado.")
elif args.command == "report":
    selected_session = args.session or latest_session_id()
    directory = session_dir(selected_session)
    session = load_session(directory)
    selected_profile = resolve_report_profile(
        requested_profile=args.profile,
        session=session,
    )
    selected_profile_data = profile_by_name[selected_profile]
    required_gate_ids = profile_required_gates(selected_profile)
    global_required_set = set(global_required_gates)
    profile_required_gates_only = [
        gate_id for gate_id in required_gate_ids if gate_id not in global_required_set
    ]
    validate_session_contract(
        session,
        profile_name=selected_profile,
        required_gate_ids=required_gate_ids,
        profile_required_gate_ids=profile_required_gates_only,
    )
    latest_records = latest_records_for_session(
        directory,
        session_id=selected_session,
    )
    maximum_age_seconds = max_evidence_age_seconds()
    generated_at = now_iso()
    generated = parse_iso_datetime(generated_at, field="generated_at")
    current_time = datetime.now(timezone.utc)

    def gate_result(gate_id: str) -> dict[str, Any]:
        record = latest_records.get(gate_id)
        if record is None:
            return {
                "status": "PENDING",
                "recorded_at": None,
                "age_seconds": None,
                "fresh": False,
                "operator": None,
                "witness": None,
                "evidence_path": None,
                "evidence_exists": False,
                "evidence_digest": None,
                "evidence_sha256": None,
            }

        recorded_at = parse_iso_datetime(
            record.get("recorded_at"), field=f"record[{gate_id}].recorded_at"
        )
        age_seconds = int((current_time - recorded_at).total_seconds())
        if age_seconds < -60:
            fail(f"registro {gate_id} con timestamp mas de 60 segundos en el futuro")
        age_seconds = max(0, age_seconds)
        evidence_path = record["evidence_path"]
        evidence_digest = record.get("evidence_digest")
        evidence_sha256 = record.get("evidence_sha256")
        evidence_exists = bool(evidence_path) and safe_evidence_path(evidence_path).exists()
        if record["status"] == "PASS":
            evidence_digest = verify_evidence_binding(
                evidence_path=evidence_path,
                evidence_digest=evidence_digest,
                evidence_sha256=evidence_sha256,
                location=f"record[{gate_id}]",
            )
        return {
            "status": record["status"],
            "recorded_at": record["recorded_at"],
            "age_seconds": age_seconds,
            "fresh": age_seconds <= maximum_age_seconds,
            "operator": record["operator"],
            "witness": record["witness"],
            "evidence_path": evidence_path or None,
            "evidence_exists": evidence_exists,
            "evidence_digest": evidence_digest,
            "evidence_sha256": evidence_sha256,
        }

    gate_results = {gate_id: gate_result(gate_id) for gate_id in gate_by_id}
    required_results = {
        gate_id: gate_results[gate_id] for gate_id in required_gate_ids
    }
    evidences = {
        gate_id: {
            "path": result["evidence_path"],
            "exists": result["evidence_exists"],
            "digest": result["evidence_digest"],
            "sha256": result["evidence_sha256"],
            "recorded_at": result["recorded_at"],
            "operator": result["operator"],
            "witness": result["witness"],
        }
        for gate_id, result in required_results.items()
    }

    gates = []
    for gate_id, gate in gate_by_id.items():
        gates.append(
            {
                "id": gate_id,
                "required": gate["required"],
                "required_globally": gate_id in global_required_set,
                "required_for_profile": gate_id in required_gate_ids,
                **gate_results[gate_id],
                "latest_record": latest_records.get(gate_id),
            }
        )
    gates_by_id = {item["id"]: item for item in gates}
    global_gate_items = [gates_by_id[gate_id] for gate_id in global_required_gates]
    profile_gate_items = [
        gates_by_id[gate_id] for gate_id in profile_required_gates_only
    ]
    def result_passes(result: dict[str, Any]) -> bool:
        return bool(
            result["status"] == "PASS"
            and result["evidence_exists"]
            and result["fresh"]
        )

    all_global_pass = all(result_passes(item) for item in global_gate_items)
    all_profile_pass = all(result_passes(item) for item in profile_gate_items)
    all_pass = all(result_passes(result) for result in required_results.values())
    required_records_fresh = all(
        bool(result["fresh"]) for result in required_results.values()
    )
    git = git_metadata()
    git_commit_present = bool(GIT_COMMIT_PATTERN.fullmatch(git["commit"]))
    worktree_binding = (
        tracked_worktree_digest(commit=git["commit"])
        if bool(selected_profile_data.get("actuating", False)) and git_commit_present
        else None
    )
    generated_age_seconds = max(
        0, int((datetime.now(timezone.utc) - generated).total_seconds())
    )
    timestamps_fresh = (
        generated_age_seconds <= maximum_age_seconds and required_records_fresh
    )
    complete = all_pass and git_commit_present and timestamps_fresh
    report = {
        "schema": REPORT_SCHEMA,
        "status": "complete" if complete else "incomplete",
        "complete": complete,
        "generated_at": generated_at,
        "session_id": selected_session,
        "operator": session["operator"],
        "session": session,
        "canonical_target_profile": selected_profile,
        "profile": {
            "canonical_target_profile": selected_profile,
            "actuating": bool(selected_profile_data.get("actuating", False)),
            "explicit_report_profile_required": bool(
                selected_profile_data.get("actuating", False)
            ),
            "global_required_gates": global_required_gates,
            "profile_required_gates": profile_required_gates_only,
            "required_gate_ids": required_gate_ids,
        },
        "gates": gates,
        "global_gates": global_gate_items,
        "profile_gates": profile_gate_items,
        "required_results": required_results,
        "evidences": evidences,
        "all_required_global_gates_passed": all_global_pass,
        "all_required_profile_gates_passed": all_profile_pass,
        "all_required_evidence_passed": all_pass,
        "ready_for_adapter_implementation_review": complete,
        "control_publish_remains_disabled": True,
        "activation_effect": "none",
        "git": {
            "branch": git["branch"],
            "commit": git["commit"],
        },
        "tracked_worktree": worktree_binding,
        "freshness": {
            "age_seconds": generated_age_seconds,
            "max_age_seconds": maximum_age_seconds,
            "is_fresh": timestamps_fresh,
            "required_records_fresh": required_records_fresh,
        },
        "next_step": (
            "review evidence with supervisors before enabling the validated adapter profile"
            if complete
            else "complete supervised physical evidence"
        ),
    }
    report["integrity"] = {
        "algorithm": "sha256",
        "canonical_payload_sha256": canonical_payload_sha256(report),
        "git_commit_present": git_commit_present,
        "timestamps_fresh": timestamps_fresh,
    }
    report_path = directory / "report_latest.json"
    write_json_atomic(report_path, report)
    write_json_atomic(evidence_root / "report_latest.json", report)
    print(json.dumps(report, indent=2, ensure_ascii=True))
    print(f"[PASS] informe generado: {report_path}", file=sys.stderr)
    print("[INFO] El informe nunca activa control fisico.", file=sys.stderr)
elif args.command == "validate":
    report_path = safe_evidence_path(args.report)
    if not report_path.is_file():
        fail(f"informe no encontrado: {report_path}")
    validate_current_report(report_path)
    print(f"[PASS] informe v2 y contenido de evidencia validado: {report_path}")
    print("[INFO] La validacion es read-only y no habilita movimiento real.")
PY
