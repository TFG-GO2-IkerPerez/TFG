# Known Issues

- el acceso a `ghcr.io/tfg-go2-ikerperez/*:stable` debe quedar resuelto para validacion desde host limpio
- `gh` no puede listar paquetes GHCR privados sin `read:packages`
- el perfil `hw` todavia no esta validado con robot real
- las ramas de integracion Go2 real no deben fusionarse hasta cerrar pruebas
  offline, auditoria de runtime real y validacion presencial de parada/canal de
  movimiento
- los scripts que se ejecuten desde worktrees sin `.venv` deben invocarse con
  `PYTHON=<ruta-al-venv>/python` o fallar con mensaje claro si faltan
  dependencias
