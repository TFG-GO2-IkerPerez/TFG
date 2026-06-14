# Known Issues

- el acceso a `ghcr.io/tfg-go2-ikerperez/*:stable` debe quedar resuelto para validacion desde host limpio
- `gh` no puede listar paquetes GHCR privados sin `read:packages`
- el perfil hardware real todavia no esta validado fisicamente con el Go2:
  `main` ya incluye las capas Go2 P0-P5 como software offline/gated, pero falta
  confirmar `api_id`, topics, sensores, geofence y parada con rosbag en laboratorio
- cualquier nueva rama que toque movimiento real debe pasar pruebas offline,
  auditoria de runtime y validacion presencial de parada/canal de movimiento antes
  de activar publishers reales
- los scripts que se ejecuten desde worktrees sin `.venv` deben invocarse con
  `PYTHON=<ruta-al-venv>/python` o fallar con mensaje claro si faltan
  dependencias
