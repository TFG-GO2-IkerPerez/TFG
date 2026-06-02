# Matriz de fases HRI

## Objetivo

Esta matriz evita confundir progreso offline con validacion fisica. Resume el
objetivo completo del TFG como fases auditables, con evidencia y comando de
validacion.

Fuente versionada:

```text
config/hri/project_phase_matrix.json
```

Validacion:

```bash
./scripts/audit_hri_project_phases.sh
```

## Estado resumido

- `CLOSED_OFFLINE`: reencuadre, baseline, grafo HRI, ontologia, router cerrado y simulacion Nav2.
- `READY_READ_ONLY`: Go2 real en laboratorio seguro, solo observabilidad y voz bloqueada para movimiento.
- `BLOCKED_PHYSICAL`: micro-movimiento real, vision real, D1/MoveIt y navegacion con mapa real.
- `READY_PROTOCOL`: evaluacion con usuarios no expertos preparada; falta ejecutar con participantes.

La matriz fuerza `hardware_motion_allowed=false` mientras no existan evidencias
presenciales y adaptador validado.
