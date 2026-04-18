#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
deps_root="${1:-$repo_root/.deps/unitree}"
manifest="$repo_root/deps/robot.repos"

mkdir -p "$deps_root"
vcs import "$deps_root" < "$manifest"

echo "Dependencias externas sincronizadas en $deps_root"
