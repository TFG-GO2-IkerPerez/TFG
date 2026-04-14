# Snapshot actual

## Objetivo

Fijar el punto exacto de desarrollo del proyecto a fecha de la ultima actualizacion.

## Cuando aplica

- al abrir el repo y necesitar contexto rapido
- al preparar una sesion de trabajo o una demo

## Estado general

El proyecto ya tiene una cadena software completa y demostrable para control de alto nivel por voz:

- UI movil tipo app servida por HTTPS
- entrada por texto y por audio
- parser de intencion por reglas
- supervisor de seguridad desacoplado
- orquestacion ROS local
- runtime mock para validar logica sin robot real

## Stack activo validado

- Windows + WSL2
- Ubuntu `24.04.4 LTS`
- usuario Linux `tfg`
- ROS 2 `Jazzy`
- backend web `FastAPI`
- ASR validado en WSL: `mock`, `vosk`, `faster-whisper`
- publicacion movil recomendada: `Tailscale`

## Lo que ya esta preparado para demo

- acceso desde movil por `https://iker.tail36b7c1.ts.net/`
- panel principal limpio con tabs `Control` y `Actividad`
- modo rapido por categorias `Base`, `Brazo` y `Sistema`
- dock inferior fijo con `Estado`, `Rapido`, `Texto` y `STOP`
- historial reutilizable de comandos
- payload tecnico visible para debug
- feed de trazas recientes dentro de la UI
- lanzador unico de stack en Windows
- audios y payloads persistidos en `var/voice_gateway_activity`
- suite local en Windows validada con `15/15` tests

## Punto real del TFG

La PoC software esta madura. El proyecto ya no esta en fase de idea ni de arquitectura base; esta en fase de:

- estabilizacion de interfaz y flujo de demo
- consolidacion de contratos
- preparacion de integracion con hardware real

## Lo que todavia no esta cerrado

- integracion efectiva con `Go2W + D1`
- validacion final de compatibilidad Unitree en entorno real
- decision final sobre demo en `WSL2 + Jazzy` o `Ubuntu 22.04 + Humble`

## Bloqueos

- hardware real no conectado en esta sesion
- permisos y acciones fisicas del movil siguen siendo manuales del usuario y se documentan solo en `docs/usuario`
