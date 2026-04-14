# Workflow de doble remoto

## Objetivo

Evitar mantener dos carpetas distintas del proyecto para privado y oficial.

## Modelo recomendado

Cuando exista el repo privado real:

```bash
git remote rename origin oficial
git remote add origin <URL_REPO_PRIVADO>
```

Resultado:

- `origin`: repo privado de trabajo
- `oficial`: repo estable de la organizacion

## Ventaja

La promocion se hace con Git, no copiando carpetas a mano.

## Promocion tipica

```bash
git push origin feat/voz-stack
git push oficial HEAD:promote/voz-stack
```

Luego el PR se abre en el repo oficial sobre `integration`.
