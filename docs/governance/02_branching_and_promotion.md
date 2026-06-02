# Ramas y PRs

## Ramas del repo oficial

- `main`
- `hotfix/*`
- `release/*`
- `feat/*`
- `docs/*`
- `governance/*`

## Flujo

1. crear una rama corta desde `main`;
2. implementar, documentar y validar en esa rama;
3. abrir PR revisable hacia `main`;
4. esperar CI;
5. fusionar con `merge commit` o `rebase merge` segun convenga al historial.

## Regla

`main` es el estado canonico compartible. No se suben secretos, logs,
artefactos generados ni caches locales.

## Politica de historial

El repo oficial debe mostrar un flujo de desarrollo legible para revision
academica. Por defecto, una rama de trabajo con varios commits coherentes se
fusiona preservando historial mediante `merge commit` o `rebase merge`.

`squash merge` queda reservado para:

- PRs triviales de un solo commit;
- fixes mecanicos pequenos;
- ramas con commits de prueba, reintentos o ruido que no aportan lectura
  tecnica.

Si una rama contiene fases reales de implementacion, pruebas y documentacion,
esos commits deben conservarse siempre que no arrastren contenido privado ni
artefactos locales.
