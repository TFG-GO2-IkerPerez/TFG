# Next Steps

## Prioridad inmediata

1. instalar Ubuntu 22.04.5 Desktop amd64 en dual boot,
2. ejecutar `bootstrap_ubuntu_host.sh` y `bootstrap_ubuntu_tfg.sh`,
3. correr `doctor_ubuntu_host.sh` y `collect_ubuntu_audit_bundle.sh`,
4. validar DDS real y preparar el camino gráfico con `rviz2`, `Gazebo` y `MoveIt`,
5. abrir después `hw-release` y adaptadores reales.

## Bloque técnico inmediato

- seguir usando Windows para campañas mock, release y bundles,
- conservar `validate_repo` como validación base,
- usar `validate_mock_campaigns` para la pasada amplia,
- mantener bundle y métricas como evidencia mínima.

## Bloque de laboratorio inmediato

- host Ubuntu nativo instalado,
- login GitHub y GHCR operativo,
- preflight DDS ejecutado,
- interfaz de CycloneDDS fijada si hace falta,
- primera validación real del camino nativo.
