# Modelo de repositorio

## Repositorio canonico

El repositorio canonico del TFG es:

```text
https://github.com/TFG-GO2-IkerPerez/TFG
```

Este repositorio contiene:

- codigo del producto
- bootstrap y validacion
- documentacion publica
- gobierno y operaciones
- configuracion reproducible sin secretos
- contratos HRI, simulacion, mapas y tests

## Material local no versionado

El material que no pertenece al entregable publico debe quedar fuera de Git y
cubierto por `.gitignore`:

- tooling de desarrollo remoto privado
- memoria operativa local de agentes
- instrucciones locales y ayudas no publicables
- credenciales y ficheros `.env` reales
- logs, bags, capturas y bundles generados
- indices de herramientas locales

## Regla

Si una decision, script o guia es necesaria para repetir el TFG, debe estar en
`TFG`. Si es credencial, cache, sesion local o ayuda privada, no debe estar
rastreada.
