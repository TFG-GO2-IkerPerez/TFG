# Promocion al repo oficial

## Objetivo

Promover cambios al repo oficial sin arrastrar historia experimental, texto interno ni artefactos de trabajo.

## Flujo recomendado

1. trabajar en una rama de trabajo corta (`feat/*`, `fix/*`, `chore/*`);
2. limpiar commits y separar diff tecnico de diff documental;
3. crear una rama `promote/*` en el repo oficial;
4. pasar solo el diff curado;
5. ejecutar `validate_repo` y, si aplica, `validate_ghcr_release`;
6. abrir PR hacia `integration`;
7. promover `integration -> main` solo tras CI y validacion.

## Gate documental antes de promover

- retirar historia de trabajo, notas internas y referencias a herramientas de asistencia
- dejar solo hechos, comandos y arquitectura soportada
- comprobar que el texto tiene tono neutro y verificable
- comprobar que los pasos manuales utiles queden en `docs/usuario`

## No hacer

- no copiar caches, bundles, entornos virtuales ni artefactos temporales
- no subir ramas largas de experimentacion al oficial
- no mezclar capturas, logs o material de laboratorio no reproducible
