# Tooling local y hooks

## Host

- Python con `requirements-dev.txt`
- `pre-commit`
- Docker y Compose

## Hooks

### pre-commit

- `black`
- `flake8`
- validacion YAML
- validacion XML

### pre-push

- `pytest`
- `py_compile`
- `colcon build` rapido en contenedor `dev-shell`

## Objetivo

Frenar errores triviales antes de que lleguen a `integration` o `main`.

## Auditoria publica

Antes de abrir el repositorio a profesores o sincronizar una promocion publica, ejecuta:

```bash
make repo-audit
```

El target llama a `scripts/audit_public_repo.sh` y `git diff --check`. La auditoria comprueba que no haya `.env`, caches privados de IA, builds ROS, logs, bags ni patrones basicos de tokens en archivos versionados.

La politica completa esta en [10_public_repo_hygiene.md](10_public_repo_hygiene.md).
