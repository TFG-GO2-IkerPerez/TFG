# 08. Lanzamiento unico y revision de audios

## Objetivo

Dejar en un solo sitio el unico paso manual recomendado para arrancar el stack completo y donde revisar despues los audios y payloads generados.

## Cuando aplica

- al empezar una sesion de pruebas desde cero
- al querer dejar listo el movil sin varios comandos separados
- al revisar que audio entro realmente al sistema

## Paso manual recomendado

Ejecuta en PowerShell:

```powershell
.\scripts\launch_voice_control_stack.ps1
```

## Que te debe dejar listo

- WSL sincronizado
- certificados HTTPS preparados
- stack `ROS + gateway + HTTPS` levantado
- URL Tailscale impresa en consola
- smoke test basico ejecutado
- carpeta de actividad creada en Windows

## Donde mirar audios y payloads

Abre estas carpetas:

- `C:\TFG\var\voice_gateway_activity\audio`
- `C:\TFG\var\voice_gateway_activity\events`

## Lo que veras

- cada audio real enviado desde el movil queda como fichero
- cada peticion queda con su payload JSON
- en los eventos veras transcript, comando, outcome, origen y marca de tiempo

## Validacion esperada

- el script termina sin error
- la URL movil responde
- aparecen eventos dentro de `voice_gateway_activity`

## Bloqueos

- seguiras teniendo que aceptar microfono en el movil
- el robot real sigue siendo una accion fisica tuya
