# Codex continuity

This folder is the session handoff for Codex. It must stay short, operational, and aligned with the live state of the repo.

## Read first

1. `SESSION_BOOTSTRAP.md`
2. `DECISIONS.md`
3. `WORKFLOW_AND_RULES.md`
4. `PENDING_AND_BLOCKERS.md`
5. `COMMANDS.md`
6. `SECRETS_AND_ACCESS.md`

## Scope

- Canonical stack: `Ubuntu 22.04 + ROS 2 Humble + CycloneDDS`
- Development stack: `Windows + Docker Desktop` for `dev`, `voice`, and `sim`
- Hardware stack: `Ubuntu 22.04 native + Docker Engine` for `hw`
- Repo model: private work repo plus official org repo
- User-visible blockers and tutorials live in `docs/usuario/`

## Ownership

- `codex/**` is owned exclusively by `@ikerperez12`
- Do not use this folder for user-facing manuals
- Do not put secrets here

