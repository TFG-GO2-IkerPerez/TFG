#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

# shellcheck source=scripts/lib/git_worktree_env.sh
source "$repo_root/scripts/lib/git_worktree_env.sh"
tfg_normalize_git_worktree_env "$repo_root"

if ! git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  printf '[FAIL] No se pudo resolver el repositorio Git desde %s\n' "$repo_root" >&2
  exit 1
fi

fail_count=0

pass() {
  printf '[PASS] %s\n' "$*"
}

fail() {
  printf '[FAIL] %s\n' "$*"
  fail_count=$((fail_count + 1))
}

tracked_forbidden_regex='(^|/)(\.env|\.codex|\.agents|\.claude|\.gemini|\.cursor|\.mcp|\.understand-anything|\.codegraph|AGENTS\.md|LOGSPERSONALES|tmp_|_remote_edit|node_modules|ros2_ws/(build|install|log)|var/.+\.(log|db3|bag|wav|zip|tar|jsonl))($|/)'

if git ls-files | grep -E "$tracked_forbidden_regex" >/tmp/tfg_public_forbidden.$$ 2>/dev/null; then
  fail "Hay rutas privadas/generadas versionadas:"
  sed 's/^/  - /' /tmp/tfg_public_forbidden.$$
else
  pass "No hay rutas privadas de IA, .env, builds ROS, logs o artefactos pesados versionados."
fi
rm -f /tmp/tfg_public_forbidden.$$

secret_regex='((^|[^[:alnum:]_])(sk-[A-Za-z0-9_-]{20,}|ghp_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,}|xox[baprs]-[A-Za-z0-9-]{20,})|OPENAI_API_KEY=[^[:space:]<>"'\'']+|GEMINI_API_KEY=[^[:space:]<>"'\'']+|ANTHROPIC_API_KEY=[^[:space:]<>"'\'']+|TAILSCALE_AUTHKEY=[^[:space:]<>"'\'']+)'

if git grep -nI -E "$secret_regex" -- . ':(exclude).env.example' ':(exclude)scripts/audit_public_repo.sh' >/tmp/tfg_public_secrets.$$ 2>/dev/null; then
  fail "Posibles secretos reales en archivos versionados:"
  sed 's/^/  - /' /tmp/tfg_public_secrets.$$
else
  pass "No se detectan tokens/API keys reales por patrones basicos."
fi
rm -f /tmp/tfg_public_secrets.$$

if git check-ignore -q .env && git check-ignore -q .understand-anything/config.json; then
  pass ".env y configuracion local de Understand Anything estan ignorados."
else
  fail ".env o .understand-anything/config.json no estan correctamente ignorados."
fi

if git ls-files | grep -E '(^|/)var/' | grep -vE '/\.gitkeep$' >/tmp/tfg_public_var.$$ 2>/dev/null; then
  fail "Solo deben versionarse .gitkeep bajo var/:"
  sed 's/^/  - /' /tmp/tfg_public_var.$$
else
  pass "var/ solo versiona marcadores .gitkeep."
fi
rm -f /tmp/tfg_public_var.$$

if bash scripts/audit_docs_links.sh; then
  pass "Enlaces internos de documentacion auditados."
else
  fail "Hay enlaces internos rotos en documentacion."
fi

if (( fail_count > 0 )); then
  printf '\nFAIL: auditoria publica con %d fallo(s).\n' "$fail_count"
  exit 1
fi

printf '\nPASS: repositorio apto para revision publica basica.\n'
