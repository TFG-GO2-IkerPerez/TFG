# Pending and blockers

## Real pending work

- Private working repo is populated and pushed at `https://github.com/ikerperez12/LOCALTFG.git`.
- Official branch `codex/bootstrap-docker-migration` is pushed.
- Official `integration` branch exists.
- Review and eventually delete `C:\TFG\LOCAL\_legacy_parent_content_20260414` after confirming no needed files are missing from `LOCALTFG`.
- Review and eventually delete `C:\TFG\LOCAL\_git_metadata_quarantine_20260414` after confirming the old parent repo is not needed.
- Do not use `C:\TFG\LOCAL` parent as a Git repo; old Git metadata was moved to local quarantine.
- Open the official PR from `codex/bootstrap-docker-migration` to `integration`.
- Apply branch protection in the official repository.
- Publish the first image flow to GHCR.
- Validate `Go2W + D1` on a native Ubuntu host.
- Close the final ROS 2 contracts with the rest of the project teams.

## Current operational notes

- Docker daemon is available in this session.
- `docker compose -f compose/compose.yaml config` is already valid.
- `scripts/validate_repo.ps1` now passes end to end on this machine.
- `TFG_COLCON_*` variables are expanded inside the container shell, not by host-side Compose interpolation.
- `LOCALTFG` now contains the ordered private bootstrap commits.

## Manual items

- Anything that needs human action or credentials goes to `docs/usuario/`.
- Anything that is only a temporary lab note should not be promoted to the official docs.
