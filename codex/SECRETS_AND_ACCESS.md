# Secrets and access

## What is needed

- GitHub access for the official organization repo.
- GitHub access for the private working repo. Current remote: `https://github.com/ikerperez12/LOCALTFG.git`.
- `gh` authentication or SSH access for local GitHub operations.
- Future GHCR publishing access through GitHub Actions.

## Current blocker

`C:\TFG\LOCAL\LOCALTFG` exists and points to `https://github.com/ikerperez12/LOCALTFG.git`, but it needs to be populated with the ordered private bootstrap commits and pushed.

Extra verification from this session:

- `gh` is not installed.
- `MCP_DOCKER` is enabled, but no authenticated GitHub MCP server is available through it.
- No `GITHUB_TOKEN` or `GH_TOKEN` was available in the shell environment when checked.

Minimum unlock path:

1. Install and authenticate `gh`, or provide a temporary local-only GitHub token outside git.
2. Push `C:\TFG\LOCAL\LOCALTFG` to the private repository.
3. Add the private repo as a secondary remote from `C:\TFG\TFG` only after it has the ordered bootstrap.

## What must stay out of git

- Tokens
- SSH private keys
- Docker credentials
- `.env` files with real values
- Any host-specific credential file

## How to store it

- Keep runtime values in `.env` or `.env.local`.
- Keep examples in `.env.example`.
- Keep GitHub credentials in GitHub Secrets or local credential managers.

## If something is missing

- Do not invent secrets.
- Ask only for the minimal token or key required.
- Record the need in `docs/usuario/05_Bloqueos_actuales.md` when it blocks manual progress.
