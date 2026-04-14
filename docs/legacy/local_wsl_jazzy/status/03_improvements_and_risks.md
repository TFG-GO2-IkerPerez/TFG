# Mejoras y riesgos

## Objetivo

Tener una lista compacta de mejoras recomendadas y riesgos abiertos para priorizar con criterio.

## Cuando aplica

- al decidir el siguiente sprint
- al justificar por que se ataca una mejora antes que otra

## Mejoras prioritarias

### 1. Integracion con robot real

Impacto:

- convierte la PoC software en demostracion completa
- valida de verdad la utilidad del parser y del supervisor

### 2. Telemetria y feedback de hardware

Impacto:

- mostrar bateria, modo, pose y estado real en la UI
- mejorar la trazabilidad de la demo

### 3. Confirmaciones guiadas en acciones delicadas

Impacto:

- UX mas clara cuando una orden del brazo requiere confirmacion
- mas defendible desde el punto de vista de seguridad

### 4. Registro estructurado y evidencia de ensayos

Impacto:

- comparativa entre comandos, latencia y resultado
- mejor material para memoria y defensa

## Riesgos abiertos

### Riesgo 1. Incompatibilidad final Unitree

Descripcion:

- el desarrollo actual usa `ROS 2 Jazzy` en `Ubuntu 24.04`
- la validacion real puede exigir `Ubuntu 22.04 + Humble`

### Riesgo 2. Diferencia entre runtime mock y hardware real

Descripcion:

- la logica ya esta probada
- aun falta confirmar tiempos, errores y limites del robot real

### Riesgo 3. Dependencia del movil y del navegador

Descripcion:

- el microfono sigue condicionado por permisos del navegador
- Tailscale reduce mucho el problema de red, pero no elimina permisos locales

## Criterio actual de decision

Mientras no entre el robot real, la prioridad correcta es:

1. cerrar UI y flujo de demo
2. reforzar trazabilidad y feedback
3. mantener desacopladas las capas de dominio y hardware

## Bloqueos

- los riesgos asociados a hardware real solo se cerraran al conectar `Go2W + D1`
