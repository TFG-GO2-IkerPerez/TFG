# Politica editorial

## Objetivo

Mantener el repo oficial con un tono tecnico, estable y apto para revision academica.

## Reglas

- escribir con tono neutro, verificable y orientado al proyecto
- documentar solo el estado soportado, los comandos reales y los bloqueos actuales
- evitar lenguaje autobiografico, conversacional o de diario de cambios
- no mencionar herramientas de asistencia, sesiones de chat ni notas internas de trabajo
- no destacar tecnologias descartadas o decisiones historicas salvo que sigan teniendo impacto operativo real
- mover memoria de proceso, continuidad de sesion y reglas internas al repositorio privado

## README y docs publicas

- el `README` debe explicar el proyecto, los entornos soportados, el uso estable y la documentacion principal
- `docs/status` debe resumir capacidad actual y bloqueos tecnicos, no cronologia de PRs o limpieza interna
- `docs/usuario` debe contener solo tareas manuales utiles para operar el proyecto

## Regla de promocion documental

Antes de promover contenido desde el laboratorio privado al repo oficial:

- eliminar referencias a experimentos, ramas internas, descartes o historico de reorganizacion
- reescribir el texto para lectores externos
- comprobar que cada afirmacion operativa es verificable en el repositorio o en la infraestructura actual
