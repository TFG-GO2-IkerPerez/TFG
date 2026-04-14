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
