# Workflow de doble remoto

## Objetivo

Evitar mantener dos carpetas distintas del proyecto para privado y oficial.

## Modelo recomendado

Repo privado actual:

```text
https://github.com/ikerperez12/LOCALTFG.git
```

Si se decide usar una sola carpeta local conectada a ambos remotos:

```bash
git remote rename origin oficial
git remote add origin https://github.com/ikerperez12/LOCALTFG.git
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
