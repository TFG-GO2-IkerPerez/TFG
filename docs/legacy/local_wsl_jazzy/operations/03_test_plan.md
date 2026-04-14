# Plan de pruebas

## Objetivo

Definir cómo se valida la lógica del proyecto antes y durante la integración real.

## Cuándo aplica

- cambios de código
- validación antes de laboratorio
- preparación de evidencias para memoria

## Pruebas actuales

- parser por reglas
- supervisor de seguridad
- endpoints web del mock
- sintaxis de todos los módulos Python

## Pruebas futuras

- compilación del workspace ROS 2
- interacción con `go2_d1_interfaces`
- HTTPS real en móvil
- conectividad Go2W y D1
- stop seguro y restricciones de brazo

## Métricas

- latencia
- tasa de acierto
- comandos no entendidos
- casos que exigen confirmación

## Validación esperada

- un cambio de lógica no rompe parser ni seguridad

## Bloqueos

- falta entorno real para mediciones finales

