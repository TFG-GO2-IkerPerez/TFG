# Integracion futura con laboratorio

## Objetivo

Fijar el orden de integracion con entorno real para no mezclar problemas de software, red y hardware.

## Cuando aplica

- transicion desde mock a hardware real

## Estado previo ya resuelto

- WSL2 con ROS Jazzy preparado
- gateway web y HTTPS preparados
- ASR local validado con `vosk` y `faster-whisper`
- orquestacion ROS validada sin hardware

## Pasos

1. validar SDK oficial sin el stack del TFG
2. validar conectividad Go2W
3. confirmar interfaz real del D1
4. decidir si la validacion final se hace en `WSL2 + Jazzy` o `Ubuntu 22.04 + Humble`
5. adaptar bridges a contratos existentes
6. integrar `go2_d1_interfaces`
7. conectar UI y voz al sistema real

## Validacion esperada

- cualquier fallo puede localizarse por capa

## Bloqueos

- firmware, modo de control, red y disponibilidad de laboratorio
