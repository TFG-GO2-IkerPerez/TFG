# Checkpoint de realidad - 2026-06-26

## Estado real actual

La rama de trabajo `feature/environment-discovery-hri` consolida el cambio de
enfoque hacia laboratorio abierto con reconocimiento previo:

- `lab_discovery` representa un cuadrado abierto sin paredes internas, con
  objetos cotidianos colocados por semilla y cantidad configurable.
- Nota de actualizacion 2026-07-22: la ruta normal usa inventario orbital
  externo fresco; un escaneo acotado de base/LiDAR solo se solicita si la
  evidencia o la cobertura disponible es insuficiente. El texto historico de
  este checkpoint conserva el criterio vigente en su fecha.
- En el criterio historico de esta fecha, el flujo HRI exigia reconocimiento
  360 antes de aceptar acciones sobre objetos.
- El inventario percibido se publica con contrato `tfg.perception.inventory.v1`.
- El gateway bloquea acciones sobre objetos antes del scan inicial y abre el gate
  cuando el inventario es fresco, util y validado.
- En hardware, el contrato exige detecciones localizadas y validadas antes de
  permitir acciones HRI sobre objetos.
- YOLO26 queda tratado como camino de percepcion real offline/preparado, no como
  descarga ni decision improvisada en runtime.
- Windows queda congelado como entorno de desarrollo; la validacion canonica es
  Ubuntu nativo.
- La migracion al nuevo portatil debe hacerse por Git, base fria y gates, no por
  copia manual de caches.

## Evidencia ejecutada

Validaciones ejecutadas en Ubuntu nativo el 2026-06-26:

```text
./scripts/validate_hri_offline_release.sh
PASS: evidencia var/hri_offline_release/20260626-202228

./scripts/audit_perception_inventory_contract.sh \
  --generate-lab-discovery --seed 42 --min-objects 8 --max-objects 8 --mode hardware
PASS: detections=8 scan_ready=True mode=hardware

./scripts/smoke_lab_discovery_hri.sh
PASS: scan-first, inventario, aclaracion ordinal y navegacion a objeto descubierto

.venv/bin/python -m pytest \
  tests/test_perception_inventory_audit.py \
  tests/test_perception_scan_gate.py \
  tests/test_scan_first_discovery_integration.py \
  tests/test_environment_discovery.py \
  tests/test_voice_gateway_scan_first.py \
  tests/test_perceived_object_resolution.py \
  tests/test_yolo26_prepare_contract.py \
  tests/test_yolo26_deployment_export.py \
  tests/test_yolo26_readiness_report.py
PASS: 56 passed

.venv/bin/python -m pytest -q --maxfail=1 --durations=25
PASS: 828 passed in 15.35s

./scripts/audit_script_syntax.sh
PASS: bash -n valido 162 scripts shell

git diff --check
PASS: sin errores; solo avisos de normalizacion CRLF/LF en archivos existentes

./scripts/audit_docs_links.sh
PASS: enlaces Markdown internos correctos

./scripts/audit_public_repo.sh
PASS: sin rutas privadas versionadas ni patrones de secretos reales

.venv/bin/python -m pytest tests/test_control_center.py::test_evidence_export_redacts_sensitive_state_and_events -q
PASS: fixture de redaccion sin falsos positivos de secretos

./scripts/export_ubuntu_migration_manifest.sh --no-status
PASS: JSON valido, repo dirty detectado correctamente

./scripts/prepare_ubuntu_migration_source_snapshot.sh --output var/migration/source-snapshot-test-3 --step-timeout 180
PASS: genera source_manifest, bundle privado verificable, readiness corto y README_NEXT_HOST

./scripts/export_migration_handoff_bundle.sh --include-private
PASS: paquete local en var/migration/handoff con manifiesto, estado Git, docs clave y handoff privado ignorado por Git

./scripts/verify_migration_handoff_bundle.sh --latest var/migration/handoff-test-private --expect-private
PASS: estructura, manifiesto JSON y privados requeridos validados

bash -n scripts/doctor_ubuntu_accelerated_host.sh scripts/export_ubuntu_migration_manifest.sh
PASS: scripts de migracion/aceleracion validos sintacticamente

./scripts/compare_ubuntu_migration_manifests.sh --source var/migration/compare_current.json --target var/migration/compare_current.json --source-host --allow-dirty-target
PASS con WARN permitido: compara remoto, rama, commit, Ubuntu y rutas criticas; en source-host no exige RTX ni falla por worktree sucio permitido

./scripts/accept_ubuntu_migration_target.sh --source-manifest var/migration/source-snapshot-test-3/source_manifest.json --output var/migration/target-acceptance-test --quick --rehearsal-source-host --step-timeout 180
PASS rehearsal: genera target_manifest, compara source-target y ejecuta readiness corto aceptando WARN del host viejo

./scripts/validate_migration_readiness.sh --source-host --allow-dirty --full --step-timeout 1200
WARN esperado: checks funcionales PASS; WARN por worktree sucio permitido y host viejo no acelerado
Evidencia: var/migration/readiness/20260626-204432-source

./scripts/validate_migration_readiness.sh --source-host --allow-dirty --step-timeout 180
WARN esperado: incluye manifiesto, bundle publico de handoff, docs, auditoria publica y sintaxis; WARN por worktree sucio y host viejo no acelerado
Evidencia: var/migration/readiness/20260626-210144-source y posteriores

./scripts/validate_migration_readiness.sh --source-host --allow-dirty --full --step-timeout 1200
WARN esperado: pytest completo, release offline, inventario hardware y smoke lab_discovery PASS; WARN solo por worktree sucio y host viejo no acelerado
Evidencia: var/migration/readiness/20260626-221353-source

./scripts/prepare_ubuntu_migration_source_snapshot.sh --output var/migration/source-snapshot-final-check --step-timeout 180
PASS: genera snapshot fuente y tar transportable var/migration/tfg_source_migration_snapshot_20260626-222325.tar.gz

./scripts/accept_ubuntu_migration_target.sh --source-snapshot var/migration/tfg_source_migration_snapshot_20260626-222325.tar.gz --output var/migration/target-acceptance-final-check-after-compare-fix --quick --rehearsal-source-host --step-timeout 180
PASS rehearsal: valida summary.json, source_manifest.json, README_NEXT_HOST.md, compara manifiestos y ejecuta readiness corto; WARN esperado solo por host viejo
```

## Lo que queda probado

- El sistema no acepta acciones sobre objetos antes de reconocer el entorno.
- Historicamente, el reconocimiento 360 desbloqueaba el inventario en
  simulacion. La ruta actual prioriza inventario orbital fresco y reserva el
  escaneo de base/LiDAR para cobertura insuficiente.
- Los objetos repetidos fuerzan aclaracion: `la segunda` resuelve al `object_id`
  exacto antes de navegar.
- Una accion navegable sobre objeto descubierto completa el ciclo HRI -> Nav2 ->
  runtime -> estado final.
- El contrato de inventario en modo hardware exige detecciones localizadas y
  validadas.
- El flujo de migracion produce un manifiesto auditable del host y no versiona
  los artefactos de `var/migration/`.

- Existe un doctor no destructivo para validar el nuevo portatil RTX 4060/8 GB
  (`doctor_ubuntu_accelerated_host.sh`): en el host viejo falla por diseño al
  detectar `nomodeset`, GPU antigua y ausencia de `nvidia-smi`.
- El handoff privado para agente nuevo queda en
  `privado/00_NUEVO_AGENTE_START_HERE_2026-06-26.md` y no forma parte del repo
  publico.

## Lo que no queda cerrado

- Validacion fisica con Go2 real.
- Pesos YOLO26 entrenados/aceptados con datos reales del laboratorio.
- Latencia y canal de parada fisica del Go2 medidos presencialmente.
- Geofence real medido sobre el cuadrado fisico.
- Brazo D1 real con MoveIt validado.
- Migracion ejecutada en el portatil nuevo; solo queda documentada y preparada.

## Siguiente criterio de avance

Antes de declarar el nuevo portatil como host canonico:

1. commitear y pushear la rama que deba viajar;
2. instalar Ubuntu 22.04 nativo;
3. ejecutar `base fria/00-preparar-acceso.sh` y `base fria/01-instalar-stack-tfg.sh`;
4. pasar los gates de `docs/operations/13_Migracion_portatil_ubuntu_nuevo.md`;
5. validar visualmente Centro de Control, Gazebo y RViz2 desde GNOME local;
6. ejecutar `smoke_lab_discovery_hri.sh` en el nuevo host.
## Validacion adicional de migracion transportable

```text
./scripts/prepare_ubuntu_migration_source_snapshot.sh --output var/migration/source-snapshot-summary-in-tar-test --step-timeout 180
PASS: el tar transportable incluye summary.json, source_manifest.json y README_NEXT_HOST.md

./scripts/accept_ubuntu_migration_target.sh --source-snapshot var/migration/tfg_source_migration_snapshot_20260626-221851.tar.gz --output var/migration/target-acceptance-summary-validated-test --quick --rehearsal-source-host --step-timeout 180
PASS rehearsal: extrae snapshot, valida schema tfg.source_migration_snapshot.v1, compara source-target y ejecuta readiness corto
```


## Revision de disco del host viejo - 2026-06-27

Resultado: el crecimiento de `/var` no corresponde al codigo del TFG. El repo
ocupa unos 2 GiB; `/var/lib/containerd` ocupa unos 152 GiB y Docker reporta
Build Cache de 160.7 GB, con 152.1 GB reclaimable. La migracion no debe copiar
ese estado.

Decision para el portatil RTX: reservar 200 GB para Ubuntu si ese es el maximo
disponible. El gate nuevo exige raiz >= 180 GiB y espacio libre >= 60 GiB tras
bootstrap.


## Snapshot final de migracion preparado - 2026-06-27

Artefacto transportable actual:

```text
var/migration/tfg_source_migration_snapshot_20260627-013554.tar.gz
```

Verificado:

- incluye `summary.json`;
- incluye `source_manifest.json` con seccion `disk`;
- incluye `README_NEXT_HOST.md`;
- incluye `git_wip/tracked_changes.patch`;
- incluye `git_wip/untracked_files.tar.gz` con 99 archivos no ignorados;
- el rehearsal de `accept_ubuntu_migration_target.sh --source-snapshot` pasa en el host viejo con `WARN` esperado por GPU antigua/worktree sucio;
- `audit_docs_links.sh`, `audit_public_repo.sh`, `bash -n` y `validate_migration_readiness.sh --source-host --allow-dirty` pasan con el mismo `WARN` esperado.


## Limpieza Docker ejecutada - 2026-06-27

Se anadio `scripts/prune_docker_build_cache.sh` con dry-run por defecto y
limpieza controlada de BuildKit. Ejecucion conservadora realizada en el host viejo:

```bash
./scripts/prune_docker_build_cache.sh --execute --older-than 168h --max-cache-gib 30
```

Resultado: se liberaron unos 53 GB de cache antigua. El sistema paso de 31 GB
libres a 81 GB libres en `/`. Queda cache reciente para no penalizar todas las
builds. En el portatil Ubuntu nativo nuevo, el umbral operativo queda en 40 GiB,
ampliable temporalmente a 50 GiB durante rebuilds pesados si el espacio libre de
`/` sigue por encima del gate.
