#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

"$repo_root/scripts/smoke_gateway.sh"
"$repo_root/scripts/run_mock_campaigns.sh"
