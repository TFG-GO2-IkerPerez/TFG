# Promocion al repo oficial

## Objetivo

Promover cambios al repo oficial sin arrastrar historia experimental ni texto interno que no deba quedar en revision externa.

## Flujo recomendado

1. trabajar en `LOCALTFG` en una rama `feat/*`, `spike/*` o `chore/*`
2. limpiar commits con squash o commits manuales pequenos
3. revisar el diff tecnico y el diff documental
4. crear una rama `promote/*` en el repo oficial
5. pasar solo el diff curado
6. abrir PR hacia `integration`
7. promover `integration -> main` solo tras CI y validacion

## Gate documental antes de promover

- retirar historia de trabajo, notas internas y referencias a herramientas de asistencia
- dejar solo hechos, comandos y arquitectura soportada
- comprobar que el texto tiene tono neutro y verificable
- comprobar que los pasos manuales utiles queden en `docs/usuario`

## No hacer

- no copiar carpetas manualmente al repo oficial
- no subir ramas largas de experimentacion al oficial
- no mezclar capturas, caches, modelos o entornos virtuales
