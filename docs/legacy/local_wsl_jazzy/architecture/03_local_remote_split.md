# Reparto local y remoto

## Objetivo

Dejar claro qué vive en el robot, en el PC local y fuera del camino crítico.

## Cuándo aplica

- decisiones de despliegue
- justificación de arquitectura
- delimitación de responsabilidades

## Reparto

### Robot

- firmware
- controladores nativos
- telemetría
- servicios de movimiento

### PC local

- ROS 2
- SDKs de Unitree
- ASR
- parser
- supervisor de seguridad
- task manager
- backend web
- logging y validación

### Smartphone

- botón de hablar
- captura de audio
- fallback por texto
- estado básico

### Remoto

- benchmarking
- comparativas
- experimentos

## Validación esperada

- ninguna parte crítica de la demo depende de nube

## Bloqueos

- la red del laboratorio y el modo de control del robot deben confirmarse

