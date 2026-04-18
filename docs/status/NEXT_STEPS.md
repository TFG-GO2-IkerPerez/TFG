# Next Steps

## Prioridad inmediata

1. en una Ubuntu 22.04 nueva, ejecutar `tfg_cold_ssh.sh`,
2. entrar por SSH desde el PC controlador,
3. subir y lanzar `tfg_cold_start_v2.sh`,
4. completar `gh auth login` y cerrar con `./scripts/doctor_bootstrap_ready.sh`,
5. despues abrir DDS real, `rviz2`, `Gazebo` y mas tarde `hw-release`.

## Bloque tecnico inmediato

- seguir usando Windows para campanas mock, release y bundles,
- conservar `validate_repo` como validacion base,
- usar `validate_mock_campaigns` para la pasada amplia,
- usar `doctor_bootstrap_ready.sh` como validacion Linux corta,
- mantener bundle y metricas como evidencia minima.

## Bloque de laboratorio inmediato

- host Ubuntu nativo instalado,
- SSH frio y cold-start completados,
- login GitHub y GHCR operativo,
- preflight DDS ejecutado,
- interfaz de CycloneDDS fijada si hace falta,
- primera validacion real del camino nativo.
