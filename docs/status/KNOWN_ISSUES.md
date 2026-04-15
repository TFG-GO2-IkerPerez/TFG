# Known Issues

- `validate_ghcr_release` no puede consumir `ghcr.io/tfg-go2-ikerperez/*:stable` sin resolver la visibilidad/autenticacion de GHCR
- `gh` no puede listar paquetes GHCR ni alimentar `docker login ghcr.io` con la autenticacion actual sin `read:packages`
- el perfil `hw` no esta validado contra robot real
