# Next Steps

1. decidir si los paquetes GHCR `stable` van a ser publicos o privados con login documentado
2. si siguen privados, renovar `gh` con `read:packages`, autenticar `docker login ghcr.io` y repetir `validate_ghcr_release`
3. preparar Ubuntu 22.04 nativo para `validate_ghcr_release.sh`
4. mantener `LOCAL` sincronizado como laboratorio privado y espejo documental
5. ejecutar `run_hw_release.sh` en Ubuntu 22.04 nativo
6. cerrar contratos con vision, brazo y orquestacion
7. registrar la primera validacion con robot real
