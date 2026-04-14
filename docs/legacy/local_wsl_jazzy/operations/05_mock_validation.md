# Validación mock

## Objetivo

Establecer el protocolo mínimo para aceptar cambios antes de laboratorio.

## Cuándo aplica

- cada vez que cambie parser, seguridad, task manager o gateway

## Pasos

1. ejecutar `scripts/validate_repo.*`
2. revisar parser con comandos de locomoción, brazo, inspección y stop
3. revisar casos bloqueados y confirmaciones
4. comprobar que la UI web sigue alineada con los endpoints
5. verificar que no quedan caches ni artefactos temporales dentro del repo

## Validación esperada

- el mock se mantiene como referencia funcional estable

## Bloqueos

- no sustituye la validación en Ubuntu ni en laboratorio
