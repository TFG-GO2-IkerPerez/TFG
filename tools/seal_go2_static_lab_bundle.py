#!/usr/bin/env python3
"""Seal a static Go2 laboratory session without contacting ROS or the network.

The generated ``offline_package`` is intentionally a *shareable index*, not an
archive of laboratory evidence.  Raw observations remain in the original
session tree and are classified in the manifest as private evidence.  This
keeps PCAPs, camera captures, rosbags, device serials, secrets and heavyweight
models out of the package by default while retaining enough hashes and local
Git provenance to reproduce an audit offline.
"""

from __future__ import annotations

import argparse
import errno
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Iterable
from uuid import uuid4


REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CAPTURE_ROOT = REPO_ROOT / "var" / "go2_lab_capture"
PACKAGE_NAME = "offline_package"
SCHEMA = "tfg.go2.static-lab-offline-package.v2"
CHUNK_SIZE = 1024 * 1024
TEXT_SCAN_LIMIT = 1024 * 1024

MODEL_SUFFIXES = {
    ".bin",
    ".ckpt",
    ".engine",
    ".gguf",
    ".onnx",
    ".pt",
    ".pth",
    ".safetensors",
    ".tflite",
    ".torchscript",
}
PRIVATE_SUFFIXES = {
    ".avi",
    ".bag",
    ".db3",
    ".mcap",
    ".pcap",
    ".pcapng",
    ".png",
    ".jpeg",
    ".jpg",
    ".webm",
    ".mp4",
    ".wav",
}
SECRET_NAME_PATTERN = re.compile(
    r"(?:^|[._-])(?:api[_-]?key|credential|password|secret|token|private[_-]?key)(?:$|[._-])",
    re.IGNORECASE,
)
SERIAL_NAME_PATTERN = re.compile(r"(?:^|[._-])serial(?:$|[._-])", re.IGNORECASE)
SECRET_CONTENT_PATTERN = re.compile(
    r"(?:api[_-]?key|authorization|credential|password|secret|token)\s*[:=]\s*[^\s]+"
    r"|-----BEGIN (?:[A-Z ]+ )?PRIVATE KEY-----",
    re.IGNORECASE,
)
MAC_CONTENT_PATTERN = re.compile(
    r"\b(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}\b", re.IGNORECASE
)
DEVICE_IDENTIFIER_PATTERN = re.compile(
    r"[\"']?(?:serial(?:[_ -]?(?:number|no))?|device[_ -]?id|hardware[_ -]?id)[\"']?\s*[:=]",
    re.IGNORECASE,
)
PERSONAL_DATA_PATTERN = re.compile(
    r"\b(?:email|e-mail|phone|telephone|dni|passport|operator[_ -]?name|"
    r"participant[_ -]?name|full[_ -]?name|address)\b\s*[:=]"
    r"|\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b",
    re.IGNORECASE,
)
SENSITIVE_PATH_PATTERN = re.compile(
    r"(?:api[_-]?key|credential|password|secret|token|private[_-]?key|serial|"
    r"device[_-]?id|hardware[_-]?id|(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2})",
    re.IGNORECASE,
)
VENDOR_REPOSITORIES = (
    ".deps/unitree/unitree_ros2",
    ".deps/unitree/unitree_sdk2",
    ".deps/unitree/unitree_sdk2_python",
)


def _stat_signature(stat_result: os.stat_result) -> tuple[int, int, int, int, int, int]:
    return (
        stat_result.st_dev,
        stat_result.st_ino,
        stat_result.st_mode,
        stat_result.st_size,
        stat_result.st_mtime_ns,
        stat_result.st_ctime_ns,
    )


def _require_regular_file(path: Path) -> os.stat_result:
    try:
        metadata = path.lstat()
    except OSError as error:
        raise ValueError(f"cannot inspect evidence file: {path}") from error
    if stat.S_ISLNK(metadata.st_mode):
        raise ValueError(f"symbolic links are not allowed in a sealed session: {path}")
    if not stat.S_ISREG(metadata.st_mode):
        raise ValueError(f"only regular files can be sealed: {path}")
    return metadata


def inspect_file_stably(path: Path, *, inspect_text: bool = False) -> dict[str, Any]:
    """Hash one regular file and reject a path or content race while it is read."""

    before = _require_regular_file(path)
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(path, flags)
    except OSError as error:
        if error.errno == errno.ELOOP:
            raise ValueError(
                f"symbolic links are not allowed in a sealed session: {path}"
            ) from error
        raise ValueError(f"cannot read evidence file: {path}") from error

    digest = hashlib.sha256()
    text_chunks: list[bytes] | None = (
        [] if inspect_text and before.st_size <= TEXT_SCAN_LIMIT else None
    )
    try:
        opened = os.fstat(descriptor)
        if _stat_signature(opened) != _stat_signature(before):
            raise ValueError(f"evidence file changed before hashing: {path}")
        with os.fdopen(descriptor, "rb", closefd=False) as stream:
            for chunk in iter(lambda: stream.read(CHUNK_SIZE), b""):
                digest.update(chunk)
                if text_chunks is not None:
                    text_chunks.append(chunk)
        after_open = os.fstat(descriptor)
    finally:
        os.close(descriptor)

    after_path = _require_regular_file(path)
    if _stat_signature(before) != _stat_signature(after_open) or _stat_signature(
        before
    ) != _stat_signature(after_path):
        raise ValueError(f"evidence file changed while hashing: {path}")

    text: str | None = None
    if text_chunks is not None:
        try:
            text = b"".join(text_chunks).decode("utf-8")
        except UnicodeDecodeError:
            text = None
    return {"bytes": before.st_size, "sha256": digest.hexdigest(), "text": text}


def sha256_file(path: Path) -> str:
    return str(inspect_file_stably(path)["sha256"])


def _relative_path_id(relative: Path) -> str:
    return "sha256:" + hashlib.sha256(relative.as_posix().encode("utf-8")).hexdigest()


def _require_within(path: Path, root: Path, *, label: str) -> None:
    try:
        path.resolve().relative_to(root.resolve())
    except ValueError as error:
        raise ValueError(f"{label} resolves outside this repository: {path}") from error


def git_output(repo_root: Path, *arguments: str) -> str | None:
    """Read local Git metadata only; no fetch, remote, ROS or network command."""

    try:
        result = subprocess.run(
            ["git", "-C", str(repo_root), *arguments],
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    return result.stdout.strip()


def collect_git_metadata(repo_root: Path) -> dict[str, Any]:
    return {
        "repository": ".",
        "commit": git_output(repo_root, "rev-parse", "HEAD"),
        "dirty": bool(git_output(repo_root, "status", "--porcelain")),
    }


def collect_vendor_artifacts(repo_root: Path) -> list[dict[str, Any]]:
    artifacts: list[dict[str, Any]] = []
    for relative in VENDOR_REPOSITORIES:
        path = repo_root / relative
        if path.exists():
            _require_within(path, repo_root, label="vendor artifact")
            if path.is_symlink():
                raise ValueError(
                    f"symbolic links are not allowed for vendor provenance: {path}"
                )
        entry: dict[str, Any] = {
            "path": relative,
            "present": path.is_dir(),
            "included_in_package": False,
            "reason": "vendor source is referenced by exact local Git provenance only",
            "commit": None,
            "dirty": None,
        }
        if path.is_dir():
            entry.update(
                {
                    "commit": git_output(path, "rev-parse", "HEAD"),
                    "dirty": bool(git_output(path, "status", "--porcelain")),
                }
            )
        artifacts.append(entry)

    lockfile = repo_root / "deps" / "robot.repos"
    if lockfile.exists():
        _require_within(lockfile, repo_root, label="vendor lockfile")
        _require_regular_file(lockfile)
        lockfile_metadata = inspect_file_stably(lockfile)
    else:
        lockfile_metadata = None
    artifacts.append(
        {
            "path": "deps/robot.repos",
            "present": lockfile.is_file(),
            "included_in_package": False,
            "reason": "vendor source lockfile is referenced by hash only",
            "bytes": lockfile_metadata["bytes"] if lockfile_metadata else None,
            "sha256": lockfile_metadata["sha256"] if lockfile_metadata else None,
        }
    )
    return artifacts


def has_sensitive_content(text: str | None) -> bool:
    return bool(
        text
        and (
            SECRET_CONTENT_PATTERN.search(text)
            or MAC_CONTENT_PATTERN.search(text)
            or DEVICE_IDENTIFIER_PATTERN.search(text)
            or PERSONAL_DATA_PATTERN.search(text)
        )
    )


def classify_file(path: Path, relative: Path, *, text: str | None) -> tuple[str, str]:
    """Return ``shareable`` or ``private_evidence`` and a non-sensitive reason."""

    parts = {part.lower() for part in relative.parts}
    filename = path.name
    suffix = path.suffix.lower()
    if PACKAGE_NAME in parts:
        return "excluded", "generated package output is not part of its own input"
    if suffix in MODEL_SUFFIXES or "model" in parts or "weights" in parts:
        return "private_evidence", "heavyweight model artifact is not copied or shared"
    if (
        suffix in PRIVATE_SUFFIXES
        or {"rosbag", "telemetry", "front", "orbital"} & parts
    ):
        return "private_evidence", "raw laboratory observation remains private"
    if SECRET_NAME_PATTERN.search(filename) or path.name == ".env":
        return "private_evidence", "potential secret filename is excluded"
    if SERIAL_NAME_PATTERN.search(filename) or SENSITIVE_PATH_PATTERN.search(
        relative.as_posix()
    ):
        return "private_evidence", "sensitive identifier path is excluded"
    if has_sensitive_content(text):
        return "private_evidence", "potential secret or personal metadata is excluded"
    if suffix in {".json", ".md", ".txt", ".yaml", ".yml", ".csv"}:
        if text is None:
            return "private_evidence", "undecodable text candidate remains private"
        return "shareable", "sanitized text or structured metadata candidate"
    return "private_evidence", "unclassified artifact remains private by default"


def shareable_entry(
    relative: Path, evidence: dict[str, Any], reason: str
) -> dict[str, Any]:
    return {
        "path": relative.as_posix(),
        "bytes": evidence["bytes"],
        "sha256": evidence["sha256"],
        "reason": reason,
    }


def private_entry(
    relative: Path, evidence: dict[str, Any], reason: str
) -> dict[str, Any]:
    """Keep private evidence auditable without disclosing source filenames."""

    return {
        "artifact_id": _relative_path_id(relative),
        "bytes": evidence["bytes"],
        "sha256": evidence["sha256"],
        "reason": reason,
    }


def walk_session_files(
    session_dir: Path, repo_root: Path
) -> Iterable[tuple[Path, Path]]:
    for root, directories, filenames in os.walk(session_dir, followlinks=False):
        root_path = Path(root)
        _require_within(root_path, session_dir, label="session path")
        _require_within(root_path, repo_root, label="session path")
        retained_directories: list[str] = []
        for directory in sorted(directories):
            path = root_path / directory
            relative = path.relative_to(session_dir)
            if path.is_symlink():
                raise ValueError(
                    f"symbolic links are not allowed in a sealed session: {path}"
                )
            _require_within(path, session_dir, label="session path")
            _require_within(path, repo_root, label="session path")
            if relative.parts[0] == PACKAGE_NAME:
                continue
            retained_directories.append(directory)
        directories[:] = retained_directories
        for filename in sorted(filenames):
            path = root_path / filename
            relative = path.relative_to(session_dir)
            if relative.parts[0] == PACKAGE_NAME:
                continue
            if path.is_symlink():
                raise ValueError(
                    f"symbolic links are not allowed in a sealed session: {path}"
                )
            _require_within(path, session_dir, label="session path")
            _require_within(path, repo_root, label="session path")
            _require_regular_file(path)
            yield path, relative


def build_manifest(session_dir: Path, repo_root: Path) -> dict[str, Any]:
    shareable: list[dict[str, Any]] = []
    private_evidence: list[dict[str, Any]] = []
    source_snapshot: list[dict[str, Any]] = []
    initial_files = list(walk_session_files(session_dir, repo_root))
    for path, relative in initial_files:
        evidence = inspect_file_stably(path, inspect_text=True)
        classification, reason = classify_file(path, relative, text=evidence["text"])
        source_snapshot.append(
            {
                "artifact_id": _relative_path_id(relative),
                "classification": classification,
                "bytes": evidence["bytes"],
                "sha256": evidence["sha256"],
            }
        )
        if classification == "shareable":
            shareable.append(shareable_entry(relative, evidence, reason))
        elif classification == "private_evidence":
            private_evidence.append(private_entry(relative, evidence, reason))

    final_files = list(walk_session_files(session_dir, repo_root))
    if [relative.as_posix() for _, relative in initial_files] != [
        relative.as_posix() for _, relative in final_files
    ]:
        raise ValueError("session contents changed while sealing")

    return {
        "schema": SCHEMA,
        "offline_only": True,
        "network_contacted": False,
        "ros_contacted": False,
        "source_session_id": _relative_path_id(session_dir.relative_to(repo_root)),
        "source_snapshot_sha256": hashlib.sha256(
            json.dumps(source_snapshot, sort_keys=True, separators=(",", ":")).encode(
                "utf-8"
            )
        ).hexdigest(),
        "package_contract": {
            "contains_raw_evidence": False,
            "contains_vendor_source": False,
            "contains_heavy_models": False,
            "contains_secrets": False,
            "shareable_by_default": True,
        },
        "git": collect_git_metadata(repo_root),
        "vendor_artifacts": collect_vendor_artifacts(repo_root),
        "shareable": shareable,
        "private_evidence": private_evidence,
        "counts": {
            "shareable_files": len(shareable),
            "private_evidence_files": len(private_evidence),
            "shareable_bytes": sum(item["bytes"] for item in shareable),
            "private_evidence_bytes": sum(item["bytes"] for item in private_evidence),
        },
    }


def build_readme(manifest: dict[str, Any]) -> str:
    counts = manifest["counts"]
    git = manifest["git"]
    return "\n".join(
        (
            "# Go2 Static Lab Offline Package",
            "",
            "This directory is a shareable, offline-only audit index. It does not",
            "contain raw laboratory evidence, vendor source trees, heavyweight models,",
            "device serials or secrets. The original session remains the private source",
            "of evidence.",
            "",
            "## Provenance",
            "",
            f"- Source session identifier: `{manifest['source_session_id']}`",
            f"- Source snapshot SHA256: `{manifest['source_snapshot_sha256']}`",
            f"- Repository commit: `{git['commit'] or 'unavailable'}`",
            f"- Worktree dirty when sealed: `{git['dirty']}`",
            "- Network contacted: `false`",
            "- ROS contacted: `false`",
            "",
            "## Contents",
            "",
            f"- Shareable indexed files: `{counts['shareable_files']}`",
            f"- Private-evidence indexed files: `{counts['private_evidence_files']}`",
            "- Shareable paths, private artifact identifiers, byte counts, SHA256 hashes",
            "  and vendor revisions: `manifest.json`",
            "",
            "## Sharing Rule",
            "",
            "Share this `offline_package` directory only. Do not publish the parent",
            "session directory without a separate privacy review. The manifest records",
            "private evidence for audit traceability but never copies it into this package.",
            "",
        )
    )


def validate_session_dir(session_dir: Path, repo_root: Path) -> Path:
    provided = session_dir.expanduser()
    resolved_repo = repo_root.expanduser().resolve()
    if not resolved_repo.is_dir():
        raise ValueError(f"repository root does not exist: {resolved_repo}")
    if provided.is_symlink():
        raise ValueError(
            f"symbolic links are not allowed for a sealed session: {provided}"
        )
    resolved = provided.resolve()
    capture_root = (resolved_repo / "var" / "go2_lab_capture").resolve()
    if not resolved.is_dir():
        raise ValueError(f"session directory does not exist: {resolved}")
    try:
        resolved.relative_to(capture_root)
    except ValueError as error:
        raise ValueError(
            "session directory must be below var/go2_lab_capture in this repository"
        ) from error
    if resolved == capture_root:
        raise ValueError("a concrete session directory is required")
    _require_within(resolved, resolved_repo, label="session directory")
    return resolved


def validate_existing_package(output: Path) -> None:
    """Refuse to make a stale package appear shareable without inspecting it."""

    if output.is_symlink():
        raise ValueError("offline_package must be a regular directory")
    if not output.exists():
        return
    if not output.is_dir():
        raise ValueError("offline_package must be a regular directory")
    unexpected: list[str] = []
    for path in sorted(output.rglob("*")):
        relative = path.relative_to(output).as_posix()
        if path.is_symlink():
            raise ValueError(f"offline_package contains a symbolic link: {relative}")
        if not path.is_file() or relative not in {"manifest.json", "README.md"}:
            unexpected.append(relative)
    if unexpected:
        rendered = ", ".join(unexpected[:3])
        remainder = "" if len(unexpected) <= 3 else ", ..."
        raise ValueError(
            "offline_package contains unsealed files; move or review them before sealing: "
            f"{rendered}{remainder}"
        )


def _write_text_fsync(path: Path, content: str) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())


def _fsync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def replace_package_transactionally(
    output: Path, manifest_text: str, readme_text: str
) -> None:
    """Publish a complete two-file package or preserve the preceding package."""

    parent = output.parent
    stage = Path(tempfile.mkdtemp(prefix=f".{PACKAGE_NAME}-stage-", dir=parent))
    backup: Path | None = None
    published = False
    try:
        _write_text_fsync(stage / "manifest.json", manifest_text)
        _write_text_fsync(stage / "README.md", readme_text)
        _fsync_directory(stage)
        if output.exists():
            backup = parent / f".{PACKAGE_NAME}-backup-{uuid4().hex}"
            os.replace(output, backup)
        try:
            os.replace(stage, output)
            published = True
            _fsync_directory(parent)
        except OSError:
            if backup is not None and backup.exists() and not output.exists():
                os.replace(backup, output)
                _fsync_directory(parent)
            raise
        if backup is not None:
            shutil.rmtree(backup)
    finally:
        if stage.exists():
            shutil.rmtree(stage)
        if backup is not None and backup.exists() and published:
            shutil.rmtree(backup)


def seal_session(session_dir: Path, *, repo_root: Path = REPO_ROOT) -> Path:
    resolved_repo = repo_root.expanduser().resolve()
    resolved_session = validate_session_dir(session_dir, resolved_repo)
    output = resolved_session / PACKAGE_NAME
    validate_existing_package(output)
    manifest = build_manifest(resolved_session, resolved_repo)
    manifest_text = (
        json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=True) + "\n"
    )
    replace_package_transactionally(output, manifest_text, build_readme(manifest))
    return output


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "session_dir",
        type=Path,
        help="existing var/go2_lab_capture/<session> directory",
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=REPO_ROOT,
        help="repository root; defaults to the repository containing this tool",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    arguments = parse_args(argv)
    try:
        output = seal_session(arguments.session_dir, repo_root=arguments.repo_root)
    except ValueError as error:
        print(f"[FAIL] {error}", file=sys.stderr)
        return 2
    print(f"[PASS] offline package sealed: {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
