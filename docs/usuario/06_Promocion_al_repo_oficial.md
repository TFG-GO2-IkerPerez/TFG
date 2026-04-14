# Promocion al repo oficial

## Objetivo

Promover desde el laboratorio privado al repo oficial sin arrastrar historia experimental.

## Flujo recomendado

1. trabajar en `LOCALTFG` en una rama `feat/*`, `spike/*` o `chore/*`
2. limpiar commits con squash o commits manuales pequenos
3. crear una rama `promote/*` en el repo oficial
4. pasar solo el diff curado
5. abrir PR hacia `integration`
6. promover `integration -> main` solo tras CI y validacion

## No hacer

- no copiar carpetas manualmente al repo oficial
- no subir ramas largas de experimentacion al oficial
- no mezclar capturas, caches, modelos o entornos virtuales
