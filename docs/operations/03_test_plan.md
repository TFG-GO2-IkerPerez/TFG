# Plan de pruebas

## Nivel 1. Host rapido

- `pytest`
- `py_compile`
- hooks `pre-commit` y `pre-push`

## Nivel 2. Docker

- build de la cadena de imagenes
- `docker compose config`
- smoke del gateway mock
- inventario de imagenes TFG y poda selectiva de residuos `<none>`

## Nivel 3. ROS 2

- `colcon build` rapido en `dev-shell`
- smoke del orquestador mock

## Nivel 4. Hardware

- robot y red reales
- CycloneDDS
- validacion de bridges
