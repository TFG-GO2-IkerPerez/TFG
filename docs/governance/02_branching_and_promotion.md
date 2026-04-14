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
4. merge a `integration`
5. merge a `main` cuando el snapshot ya sea compartible

## Regla

No se arrastra historial experimental innecesario al repo oficial.
