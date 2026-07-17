#!/usr/bin/env python3
"""Build and query a local TFG context index for coding agents.

This tool is intentionally outside the ROS runtime. It indexes documentation,
private handoff notes and selected config/source descriptors so a new agent can
recover project context quickly. TurboVec is optional; the JSONL chunk index and
lexical/vector-hash search work with the Python standard library.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

TOKEN_RE = re.compile(r"(?u)[\w./:-]{2,}")
DEFAULT_DIM = 384
MAX_FILE_BYTES = 350_000

DEFAULT_INCLUDE_GLOBS = [
    "README.md",
    "docs/**/*.md",
    "scripts/README.md",
    "base fria/README.md",
    "config/hri/*.json",
    "config/perception/**/*",
    "ros2_ws/src/apps/control_center/control_center/*.py",
    "ros2_ws/src/apps/voice_gateway/voice_gateway/*.py",
    "ros2_ws/src/core/intent_parser/intent_parser/*.py",
    "ros2_ws/src/core/safety_supervisor/safety_supervisor/*.py",
    "ros2_ws/src/core/task_manager/task_manager/*.py",
    "ros2_ws/src/mocks/mock_hw/mock_hw/*.py",
    "tools/*.py",
]

PRIVATE_INCLUDE_GLOBS = [
    "privado/00_MIGRACION_HECHA_DESDE_WINDOWS_WSL.md",
    "privado/00_NUEVO_AGENTE_START_HERE_2026-06-26.md",
    "privado/03_CONTEXTO_NUEVO_CODEX.md",
    "privado/04_PASOS_MANUALES_UBUNTU_NUEVO.md",
    "privado/05_PROMPT_NUEVO_AGENT_CODEX_TFG.md",
    "privado/PROMPT_NUEVO_AGENTE_TFG.md",
    "privado/GOAL_COMPLETION_AUDIT_2026-06-26.md",
    "privado/AGENT_HANDOFF_TFG_COMPLETO.md",
    "privado/MIGRATION_COMMIT_PLAN_2026-06-26.md",
    "privado/RUNBOOK_DIA_GO2_REAL.md",
    "privado/migration/*.md",
    "privado/migration/NO_SECRETS_COPIED.txt",
]

EXCLUDE_PARTS = {
    ".git",
    ".venv",
    ".deps",
    "build",
    "install",
    "log",
    "var",
    "node_modules",
    "__pycache__",
}


@dataclass(frozen=True)
class Chunk:
    chunk_id: int
    path: str
    title: str
    start_line: int
    end_line: int
    text: str


def tokenize(text: str) -> list[str]:
    return [token.lower() for token in TOKEN_RE.findall(text)]


def hash_vector(text: str, dim: int = DEFAULT_DIM) -> list[float]:
    values = [0.0] * dim
    for token in tokenize(text):
        digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
        number = int.from_bytes(digest, "little")
        index = number % dim
        sign = -1.0 if (number >> 63) & 1 else 1.0
        values[index] += sign
    norm = math.sqrt(sum(value * value for value in values))
    if norm:
        values = [value / norm for value in values]
    return values


def cosine(left: list[float], right: list[float]) -> float:
    return sum(a * b for a, b in zip(left, right))


def is_excluded(path: Path) -> bool:
    return any(part in EXCLUDE_PARTS for part in path.parts)


def iter_files(repo: Path, include_private: bool) -> list[Path]:
    globs = list(DEFAULT_INCLUDE_GLOBS)
    if include_private:
        globs.extend(PRIVATE_INCLUDE_GLOBS)
    files: dict[str, Path] = {}
    for pattern in globs:
        for path in repo.glob(pattern):
            if path.is_file() and not is_excluded(path.relative_to(repo)):
                try:
                    if path.stat().st_size <= MAX_FILE_BYTES:
                        files[str(path.relative_to(repo))] = path
                except OSError:
                    continue
    return [files[key] for key in sorted(files)]


def heading_title(lines: list[str], fallback: str) -> str:
    for line in lines[:80]:
        stripped = line.strip()
        if stripped.startswith("#"):
            return stripped.lstrip("#").strip() or fallback
    return fallback


def chunk_lines(
    path: Path, repo: Path, next_id: int, max_chars: int
) -> tuple[list[Chunk], int]:
    rel = path.relative_to(repo).as_posix()
    try:
        content = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return [], next_id
    lines = content.splitlines()
    title = heading_title(lines, Path(rel).name)
    chunks: list[Chunk] = []
    current: list[str] = []
    start_line = 1
    current_chars = 0
    for index, line in enumerate(lines, start=1):
        if current and current_chars + len(line) + 1 > max_chars:
            chunks.append(
                Chunk(
                    next_id,
                    rel,
                    title,
                    start_line,
                    index - 1,
                    "\n".join(current).strip(),
                )
            )
            next_id += 1
            current = []
            current_chars = 0
            start_line = index
        current.append(line)
        current_chars += len(line) + 1
    if current:
        chunks.append(
            Chunk(
                next_id, rel, title, start_line, len(lines), "\n".join(current).strip()
            )
        )
        next_id += 1
    return chunks, next_id


def write_jsonl(path: Path, records: Iterable[dict]) -> None:
    with path.open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")


def chunk_to_record(chunk: Chunk, dim: int) -> dict:
    return {
        "chunk_id": chunk.chunk_id,
        "path": chunk.path,
        "title": chunk.title,
        "start_line": chunk.start_line,
        "end_line": chunk.end_line,
        "text": chunk.text,
        "tokens": tokenize(chunk.text)[:5000],
        "hash_vector": hash_vector(chunk.text, dim),
    }


def try_write_turbovec(output: Path, records: list[dict], dim: int) -> dict:
    try:
        import numpy as np  # type: ignore
        import turbovec  # type: ignore
    except Exception as exc:  # pragma: no cover - optional dependency
        return {"available": False, "reason": f"import failed: {exc}"}

    vectors = np.array([record["hash_vector"] for record in records], dtype="float32")
    ids = np.array([record["chunk_id"] for record in records], dtype="uint64")
    index_path = output / "context.turbovec"
    errors: list[str] = []

    for factory_name in ("IdMapIndex", "FlatIndex", "Index"):
        factory = getattr(turbovec, factory_name, None)
        if factory is None:
            continue
        try:
            index = factory(dim) if factory_name != "IdMapIndex" else factory(dim)
            if hasattr(index, "add_with_ids"):
                index.add_with_ids(vectors, ids)
            elif hasattr(index, "add"):
                index.add(vectors)
            else:
                errors.append(f"{factory_name}: no add method")
                continue
            if hasattr(index, "write"):
                index.write(str(index_path))
            elif hasattr(index, "save"):
                index.save(str(index_path))
            else:
                errors.append(f"{factory_name}: no save/write method")
                continue
            return {"available": True, "factory": factory_name, "path": str(index_path)}
        except Exception as exc:  # pragma: no cover - optional dependency
            errors.append(f"{factory_name}: {exc}")
    return {
        "available": False,
        "reason": "; ".join(errors) or "unsupported turbovec API",
    }


def load_records(index_dir: Path) -> list[dict]:
    chunks_path = index_dir / "chunks.jsonl"
    records: list[dict] = []
    with chunks_path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                records.append(json.loads(line))
    return records


def command_build(args: argparse.Namespace) -> int:
    repo = Path(args.repo).resolve()
    output = Path(args.output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    chunks: list[Chunk] = []
    next_id = 0
    files = iter_files(repo, args.include_private)
    for path in files:
        new_chunks, next_id = chunk_lines(path, repo, next_id, args.max_chars)
        chunks.extend(new_chunks)

    records = [chunk_to_record(chunk, args.dim) for chunk in chunks if chunk.text]
    write_jsonl(output / "chunks.jsonl", records)
    manifest = {
        "schema": "tfg.agent_context_index.v1",
        "repo": str(repo),
        "output": str(output),
        "include_private": args.include_private,
        "file_count": len(files),
        "chunk_count": len(records),
        "dim": args.dim,
        "max_chars": args.max_chars,
        "turbovec": (
            try_write_turbovec(output, records, args.dim)
            if args.try_turbovec
            else {"available": False, "reason": "disabled"}
        ),
        "runtime_policy": "offline agent/tooling only; do not import from ROS runtime nodes",
    }
    (output / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return 0


def command_search(args: argparse.Namespace) -> int:
    index_dir = Path(args.index).resolve()
    records = load_records(index_dir)
    query_vector = hash_vector(
        args.query,
        int(
            json.loads((index_dir / "manifest.json").read_text()).get(
                "dim", DEFAULT_DIM
            )
        ),
    )
    query_terms = set(tokenize(args.query))
    scored: list[tuple[float, dict]] = []
    for record in records:
        vector_score = cosine(query_vector, record.get("hash_vector", []))
        terms = set(record.get("tokens", []))
        lexical = len(query_terms & terms) / max(1, len(query_terms))
        score = vector_score + 0.35 * lexical
        scored.append((score, record))
    scored.sort(key=lambda item: item[0], reverse=True)
    for score, record in scored[: args.k]:
        snippet = re.sub(r"\s+", " ", record["text"]).strip()[: args.snippet]
        print(
            f"[{score:.4f}] {record['path']}:{record['start_line']}-{record['end_line']} {record['title']}"
        )
        print(f"  {snippet}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    build = sub.add_parser("build", help="Build context index")
    build.add_argument("--repo", default=".")
    build.add_argument("--output", default="var/agent_context/latest")
    build.add_argument("--include-private", action="store_true")
    build.add_argument("--max-chars", type=int, default=2200)
    build.add_argument("--dim", type=int, default=DEFAULT_DIM)
    build.add_argument("--try-turbovec", action="store_true")
    build.set_defaults(func=command_build)

    search = sub.add_parser("search", help="Search context index")
    search.add_argument("--index", default="var/agent_context/latest")
    search.add_argument("--query", required=True)
    search.add_argument("-k", type=int, default=8)
    search.add_argument("--snippet", type=int, default=260)
    search.set_defaults(func=command_search)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
