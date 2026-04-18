#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

bash "$repo_root/scripts/smoke_gateway.sh"
bash "$repo_root/scripts/run_mock_campaigns.sh"
