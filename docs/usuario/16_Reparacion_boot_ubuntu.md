# Reparacion de boot Ubuntu

## Diagnostico observado

La maquina arranca en UEFI, pero tenia entradas UEFI antiguas por delante de la
entrada real de Ubuntu. Ademas `nomodeset` se estaba introduciendo manualmente
en GRUB, pero no estaba persistido en `/etc/default/grub`.

Sintomas:

- varios reinicios antes de entrar en Ubuntu
- necesidad de pulsar `e` en GRUB y escribir `nomodeset`
- `llvmpipe` en OpenGL porque `nomodeset` desactiva KMS/DRI

## Reparacion oficial

```bash
cd ~/TFG/TFG
./scripts/repair_ubuntu_boot_nomodeset.sh --clean-efi
sudo reboot
```

El script:

- persiste `nomodeset quiet splash`
- deja GRUB visible unos segundos como via de rescate
- reinstala GRUB en `/boot/efi`
- instala fallback EFI en `EFI/BOOT/BOOTX64.EFI`
- crea una entrada UEFI limpia llamada `Ubuntu TFG`
- pone esa entrada primera en `BootOrder`
- elimina entradas UEFI antiguas si se usa `--clean-efi`

## Validacion

Despues del reinicio:

```bash
cd ~/TFG/TFG
./scripts/doctor_ubuntu_boot.sh
cat /proc/cmdline
```

El resultado esperado es:

- UEFI detectado
- `/boot/efi` montado
- `nomodeset` presente
- `BootCurrent` al principio de `BootOrder`
- `shimx64.efi` y fallback EFI presentes

## Nota sobre GPU

Mientras `nomodeset` sea necesario para arrancar, OpenGL puede quedar en
`llvmpipe`. La prioridad es tener un arranque estable. La aceleracion grafica
real se revisa despues, sin quitar `nomodeset` hasta confirmar que el equipo
arranca correctamente.
