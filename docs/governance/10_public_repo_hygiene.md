# Higiene del repositorio publico

## Objetivo

El repositorio `TFG` debe poder abrirse a revision externa sin arrastrar credenciales, caches, historiales privados de agentes, logs locales, artefactos pesados ni reparaciones especificas de una maquina.

La regla de publicacion es:

```text
TFG = codigo + docs tecnicas + guias reproducibles + configuracion ejemplo
entorno local = credenciales + logs + sesiones privadas + tooling personal ignorado
```

## Material que no debe versionarse

- `.env`, `.env.local`, `compose/.env` y variantes con secretos.
- Directorios privados de agentes o asistentes: `.codex/`, `.agents/`, `.claude/`, `.gemini/`, `.cursor/`, `.mcp/`, `.understand-anything/`, `.codegraph/`.
- `AGENTS.md` y cualquier instruccion local para agentes.
- Bags, logs, bases `db3`, audio, capturas temporales y bundles generados.
- `ros2_ws/build/`, `ros2_ws/install/`, `ros2_ws/log/`, `.venv/`, `node_modules/`, `dist/`.
- Reparaciones de boot/GRUB, passwords, auth keys, tokens GitHub/Tailscale/OpenAI/Gemini.

## Material que si debe versionarse

- Scripts frios de `base fria/` y `scripts/usb/`.
- Entry points estables de `scripts/`.
- Configuracion reproducible de ROS/Gazebo/Nav2/RViz/DDS sin credenciales.
- Plantillas `.env.example` sin valores reales.
- Catalogos de acciones, contratos HRI, mapas de simulacion, perfiles RViz y launchers.
- Documentacion publica de instalacion, uso, estado, riesgos, validacion y entrega tecnica.

## Auditoria local antes de invitar revisores

Ejecuta:

```bash
make repo-audit
git status --short --ignored
git diff --check
```

Aceptacion:

- `audit_public_repo.sh` termina en `PASS`.
- `audit_docs_links.sh` no detecta enlaces internos rotos en `docs/` ni
  `README.md`.
- `git status --short` no muestra archivos privados listos para commit.
- Los ignorados pueden existir localmente, pero no deben estar rastreados.
- `git diff --check` no detecta espacios conflictivos.

## Politica sobre herramientas de IA

Las herramientas locales de desarrollo pueden usarse para acelerar el proyecto, pero no forman parte del entregable publico salvo que se conviertan en una dependencia explicitamente documentada del TFG.

- Codegraph, AgentMemory, Skill Router y Understand Anything quedan como tooling local bajo demanda.
- Sus caches, indices, configuraciones y skills privadas se ignoran por defecto.
- Las decisiones relevantes se trasladan a `docs/` con lenguaje tecnico neutral, no como historiales de conversacion.

## Antes de abrir el repositorio a revisores

Antes de invitar revision externa o revisores externos:

1. Ejecutar la auditoria publica.
2. Comprobar que los scripts no contienen rutas absolutas personales.
3. Confirmar que las guias usan placeholders para claves y passwords.
4. Mantener evidencia generada bajo `var/`, ignorada por Git.
5. Revisar `git status --short --ignored` para detectar material local no rastreado.
