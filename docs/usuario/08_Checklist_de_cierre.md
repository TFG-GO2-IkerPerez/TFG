# Checklist de cierre

## Maquina Windows lista

- `bootstrap_wsl_tfg.ps1 -Distro Ubuntu-22.04` completado
- `validate_repo.ps1` en verde
- `validate_mock_campaigns.ps1` en verde
- `collect_diagnostics.ps1` genera `var/diagnostics/bundles/latest.zip`
- `doctor_tfg_host.ps1` sin fallos duros
- WSL2 listo para `rviz2` y utilidades graficas

## Maquina Ubuntu nativa lista

- Ubuntu 22.04.5 Desktop instalado
- `bootstrap_native_tfg.sh` completado
- `doctor_ubuntu_host.sh` y `doctor_ros_graphics.sh` ejecutados
- `collect_ubuntu_audit_bundle.sh` genera evidencia reutilizable
- `validate_repo.sh` y `validate_ghcr_release.sh` en verde

## Antes de hardware real

- `ROS_DOMAIN_ID` fijado
- `RMW_IMPLEMENTATION=rmw_cyclonedds_cpp`
- `ros2 multicast receive` y `ros2 multicast send` probados
- `sudo ufw status` revisado
- `CYCLONEDDS_URI` fijado solo si hace falta anclar interfaz
- `run_hw_release.sh` reservado al host Ubuntu nativo

## Antes de una demo o entrega

- README y docs tecnicas actualizados
- `docs/status/CURRENT_STATUS.md` coherente con el estado real
- imagen `stable` consumible desde GHCR
- rollback y comandos de validacion claros
- no hay secretos, caches ni artefactos de trabajo versionados
