# Secrets and access

## What is needed

- GitHub access for the official organization repo.
- GitHub access for the private working repo. Current candidate remote: `https://github.com/ikerperez12/TFG.git`.
- `gh` authentication or SSH access for local GitHub operations.
- Future GHCR publishing access through GitHub Actions.

## Current blocker

`C:\TFG\LOCAL` has `origin` set to `https://github.com/ikerperez12/TFG.git`, but `git ls-remote origin` returns `Repository not found`. Create the repo, fix the URL, or authenticate an account with access before pushing private work.

Extra verification from this session:

- `gh` is not installed.
- `MCP_DOCKER` is enabled, but no authenticated GitHub MCP server is available through it.
- No `GITHUB_TOKEN` or `GH_TOKEN` was available in the shell environment when checked.

Minimum unlock path:

1. Install and authenticate `gh`, or provide a temporary local-only GitHub token outside git.
2. Create or recover `ikerperez12/TFG` as a private repository.
3. Push `C:\TFG\LOCAL` to that repository.
4. Add the private repo as a secondary remote from `C:\TFG\TFG` only after it exists.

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
