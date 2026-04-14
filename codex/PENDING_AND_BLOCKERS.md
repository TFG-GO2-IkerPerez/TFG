# Pending and blockers

## Real pending work

- Create or grant access to the private working repo. Current `LOCAL` remote is `https://github.com/ikerperez12/TFG.git`, but `git ls-remote origin` returns `Repository not found`.
- Wire the dual remote setup after the private repo is reachable.
- Apply branch protection in the official repository.
- Publish the first image flow to GHCR.
- Validate `Go2W + D1` on a native Ubuntu host.
- Close the final ROS 2 contracts with the rest of the project teams.

## Current operational notes

- Docker daemon is available in this session.
- `docker compose -f compose/compose.yaml config` is already valid.
- `scripts/validate_repo.ps1` now passes end to end on this machine.
- `TFG_COLCON_*` variables are expanded inside the container shell, not by host-side Compose interpolation.

## Manual items

- Anything that needs human action or credentials goes to `docs/usuario/`.
- Anything that is only a temporary lab note should not be promoted to the official docs.
