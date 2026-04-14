# 05. Bloqueos actuales

## Objetivo

Dejar solo la lista real de bloqueos que ya no puedo cerrar sin una accion tuya o sin el robot fisico.

## Estado real comprobado hoy

- repositorio ordenado y validado
- Ubuntu disponible: `Ubuntu 24.04.4 LTS`
- modo WSL detectado: `WSL2`
- usuario Linux preparado: `tfg`
- ROS 2 Jazzy instalado en WSL
- workspace compilado en `~/TFG/repo/tfg_ws`
- gateway mock validado
- orquestador ROS validado
- puente HTTP -> ROS validado
- HTTPS local validado en `https://localhost:8443`
- `ffmpeg` instalado en WSL
- `vosk` validado en peticion real de audio
- `faster-whisper` validado en peticion real de audio con modelo `tiny`
- repos de Unitree descargados en `~/TFG/downloads/unitree`

## Bloqueos que siguen dependiendo de ti

1. Mantener Tailscale conectado en el movil cuando quieras usar la via recomendada.
2. Aceptar el permiso de microfono en el navegador del movil.
3. Conectar y validar `Go2W + D1` reales.
4. Confirmar la matriz final de hardware:
   - firmware
   - IP
   - modo de control
   - compatibilidad con el stack Unitree
5. Decidir si la demo final real se queda en WSL2 o se migra a Ubuntu nativo `22.04 + Humble`.

## Lo que ya no esta bloqueado

- `sudo` en Ubuntu
- instalacion base de ROS en WSL
- decision del distro ROS en este WSL: aqui el camino correcto es `Jazzy`
- estructura `~/TFG`
- compilacion del workspace
- organizacion del repo
- generacion de certificados
- descarga de repos Unitree
- runtime Linux para audio
- publicacion segura por Tailscale
- acceso web desde el movil por Tailscale
- UI movil refinada y validada con tabs, dock inferior, modo rapido por categorias y panel de texto bajo demanda
- lanzamiento unificado del stack con un solo script
- persistencia de audios y payloads en `C:\TFG\var\voice_gateway_activity`

## Siguiente lectura obligatoria

- [Estado del Ubuntu WSL actual](C:\TFG\docs\usuario\06_WSL_Ubuntu_actual.md)
- [HTTPS en movil](C:\TFG\docs\usuario\03_HTTPS_en_movil.md)
