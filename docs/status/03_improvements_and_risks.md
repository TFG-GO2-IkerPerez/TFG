# Mejoras y riesgos

## Mejoras inmediatas

- ejecutar el checklist presencial de `docs/operations/09_go2_real_safety_lab_validation.md`
  antes de activar publishers reales;
- confirmar en el Go2 fisico los `api_id`, topics reales, frecuencia de lowstate,
  lidar/camara y latencia P95 de parada;
- mantener el smoke `scripts/smoke_go2_real_safety_offline.sh` como ensayo previo
  a laboratorio: cubre StopMove, allowlist, gates, bridge stub e integracion
  end-to-end sin robot;
- mantener `validate_hri_offline_release.sh`, `audit_public_repo.sh` y
  `audit_docs_links.sh` como gates antes de cada merge a `main`;
- revisar acciones GitHub y versiones de actions cuando aparezcan avisos de
  deprecacion.

## Riesgos

- las capas Go2 reales P0-P5 estan probadas offline, pero no sustituyen la
  validacion fisica de parada, sensores y firmware;
- un `api_id` incorrecto o un topic real distinto al catalogo provisional puede
  invalidar la publicacion fisica aunque el runtime offline este verde;
- el puente Go2 real debe permanecer en modo `audit_log` hasta que exista evidencia
  de laboratorio y rosbag;
- el brazo D1 real y la vision inteligente siguen dependiendo de interfaces externas
  no validadas en este repo;
- cualquier ampliacion con repos externos debe seguir el criterio actual:
  reimplementar patrones con credito, no copiar stacks completos ni abrir control
  directo desde UI/LLM/MCP.
