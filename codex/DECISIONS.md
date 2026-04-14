# Decisions

## Canonical technical stack

- Base image: `osrf/ros:humble-desktop`
- ROS: `ROS 2 Humble`
- RMW: `rmw_cyclonedds_cpp`
- Host OS for hardware: `Ubuntu 22.04 native`
- Host OS for development on Windows: `Docker Desktop` with the Linux backend

## Repository model

- Private repo: fast iteration, spikes, AI-assisted work, cleanup
- Official repo: integration, shared history, CI, releases, stable docs
- Promotion path: `private feat/* -> private main -> official promote/* -> integration -> main`
- No direct push to `main`

## Reproducibility rules

- Use `deps/robot.repos` for pinned external dependencies
- Do not use `latest` for images
- Publish and consume immutable tags by `sha-*` or release tags
- Keep code and environment separated during development through Compose volumes

## Documentation rules

- User blockers and step-by-step tutorials live in `docs/usuario/`
- Legacy WSL/Jazzy content stays archived only
- `codex/` is for continuity, decisions, commands, and pending work

## Ownership and review

- `codex/**` is exclusive to `@ikerperez12`
- Do not revert unrelated changes from other authors
- If a file already has external edits, adapt around them

