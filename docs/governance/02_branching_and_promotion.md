# Ramas y promocion

## Ramas del repo oficial

- `main`
- `integration`
- `hotfix/*`
- `release/*`
- `promote/*`

## Flujo

1. desarrollar en repo privado
2. limpiar y cerrar la feature
3. promover a `promote/*` en el repo oficial
4. abrir PR revisable hacia `integration` o `main`, segun alcance
5. merge a `main` cuando el snapshot ya sea compartible

## Regla

No se arrastra historial experimental innecesario al repo oficial.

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
