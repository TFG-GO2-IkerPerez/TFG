# Pruebas de laboratorio

## Prueba rapida

```powershell
python tools\pre_push_check.py
```

Debe comprobar:

- tests Python
- compilacion Python
- configuracion Compose con perfiles reales
- build ROS 2 dentro del contenedor

## Prueba completa

```powershell
.\scripts\validate_repo.ps1
```

Debe comprobar:

- tests Python
- build de la cadena Docker
- imagen `robot-release`
- Compose `sim`
- smoke del gateway de voz

## Resultado esperado

El endpoint `/api/health` debe devolver `status: ok` con transcriptor `mock`.
