# Plan de desarrollo final del asistente HRI

Estado: **2026-05-31**. Objetivo: cerrar el TFG como asistente generalista de laboratorio, con simulacion completa y ruta real Go2/D1 preparada sin mezclar perfiles.

> **Actualizacion de vigencia (2026-07-17).** La ruta real Go2/D1 descrita en
> partes de este plan historico queda superada. D1 se demuestra solo en Gazebo,
> sin conexion ni publicacion hacia Go2. La camara orbital externa es primaria
> cuando existe y la camara Go2 es auxiliar. Un 360 solo es fallback acotado y
> justificado por cobertura LiDAR o percepcion. `SafetySupervisor` y
> `action_state` son la verdad de autorizacion y resultado.

## Principio de producto

El robot no se presenta como una lista de comandos. Se presenta como un asistente que pregunta, entiende una peticion no experta, propone opciones posibles y ejecuta solo lo que su perfil actual permite.

La inteligencia aparente sale de cuatro piezas controladas:

- grafo conversacional cerrado;
- ontologia de objetos y affordances;
- `SafetySupervisor` con perfiles por runtime;
- `TaskManager` con runtime inyectable.

No hay un LLM controlando ROS. Si se usa un modelo externo en el futuro, queda limitado a ASR, normalizacion linguistica o propuesta de `semantic_frame`; la ejecucion siempre pasa por contrato local.

## Perfiles finales

| Perfil | Uso | Estado | Activacion |
|---|---|---|---|
| `SIMULATION` | Gazebo, Nav2, RViz2 y mocks ROS | operativo | por defecto |
| `HARDWARE_SAFE_LAB` | Go2 real en lectura, camara, rosbag y dialogo | operativo | `TFG_TARGET_MODE=HARDWARE` |
| `HARDWARE_MICRO_LAB` | avances cortos, retrocesos cortos y giros pequenos | implementado gated | `TFG_TARGET_MODE=HARDWARE_MICRO_LAB` o `TFG_TARGET_MODE=HARDWARE` + `TFG_GO2_REAL_MOTION_ENABLE=1` |
| `HARDWARE_MAPPED_LAB` | navegacion real con mapa pequeno | contrato implementado | `TFG_TARGET_MODE=HARDWARE_MAPPED_LAB` o `TFG_TARGET_MODE=HARDWARE` + `TFG_GO2_REAL_NAV_ENABLE=1` |
| `HARDWARE_ARM_LAB` | entrada historica D1 | superado; D1 solo Gazebo | no activa D1 en Go2 |
| `HARDWARE_FULL_LAB` | perfil final supervisado | contrato implementado | `TFG_TARGET_MODE=HARDWARE_FULL_LAB` o `TFG_TARGET_MODE=HARDWARE` + `TFG_GO2_REAL_FULL_ENABLE=1` |

El transporte real por defecto es `audit_log`: acepta la accion, genera evidencia JSONL y no envia hardware. La publicacion ROS real exige simultaneamente `TFG_GO2_COMMAND_TRANSPORT=ros2_topic`, `TFG_GO2_ALLOW_SUPERVISED_PUBLISH=1`, `TFG_GO2_GATE_REPORT_PATH` con todos los gates presenciales en `PASS`, el bridge fijo `/tfg/go2/high_level_command` y una capa puente revisada con revision tecnica. El runtime rechaza topics vendor directos.

Los perfiles finales de base pueden activarse directamente con `TFG_TARGET_MODE=HARDWARE_MICRO_LAB`, `HARDWARE_MAPPED_LAB` o `HARDWARE_FULL_LAB`. `HARDWARE_ARM_LAB` queda fuera de esta lista: es un alias historico cerrado y nunca arma D1. Internamente los perfiles de base siguen apareciendo como modo `HARDWARE`, pero el `deployment_profile` documenta que capacidades quedan armadas. Esto evita depender de varias variables sueltas en una sesion de laboratorio avanzada.

La matriz publica de acciones mantiene seis columnas obligatorias:
`simulation`, `lab_safe`, `lab_micro`, `lab_mapped`, `lab_arm` y `lab_full`.
El gate `/api/hri-contract-audit` falla si una accion nueva no declara esa
madurez completa. Asi evitamos que una capacidad parezca lista para robot real
solo porque ya funcione en Gazebo.

## Fase A. Simulacion entregable

Objetivo: que cualquier demo sin robot muestre comportamiento real en ROS.

Alcance:

- mapa semantico de laboratorio en Gazebo;
- mapa Nav2 alineado;
- RViz2 con robot, TF, plan, costmaps, marcadores, estado HRI y camaras mock;
- objetos simples: pelota, botella, caja, boton, cono, marcador y obstaculo;
- acciones reales en simulacion: `/cmd_vel`, Nav2, parada, patrulla, abort y rosbag;
- mocks explicitos: camara, ArUco, brazo D1 y analisis visual.

Gate:

```bash
./scripts/run_voice_nav2_demo.sh --backend mock --headless --no-browser
./scripts/smoke_voice_nav2_motion.sh
./scripts/smoke_voice_nav2_contract.sh
./scripts/smoke_voice_nav2_action_catalog.sh
./scripts/smoke_voice_nav2_stress.sh
```

## Fase B. Asistente conversacional completo

Objetivo: que una persona no experta pueda interactuar sin saber ROS.

Contrato:

- `/api/dialogue-turn`: interpreta una frase y actualiza contexto;
- `/api/dialogue-execute`: ejecuta solo candidato confirmado;
- `/api/assistant-graph`: grafo HRI;
- `/api/assistant-capabilities`: capacidades por perfil;
- `/api/hri-contract-audit`: auditoria de acciones y affordances;
- `/api/semantic-frame-schema`: frame semantico estricto.

Comportamientos obligatorios:

- preguntar que quiere hacer el usuario;
- recomendar tareas segun perfil;
- recordar objeto activo;
- pedir aclaracion si la referencia es ambigua;
- bloquear acciones sin sentido comun;
- ofrecer alternativas seguras;
- exigir confirmacion antes de acciones fisicas;
- conservar locks de seguridad hasta reset explicito.

Gate:

```bash
./scripts/smoke_hri_baseline.sh
./scripts/smoke_hri_dialogue_scenarios.sh
./scripts/smoke_hri_dialogue_handoff.sh
./scripts/smoke_hri_contract_integrity.sh
./scripts/smoke_hri_coverage_matrix.sh
./scripts/smoke_hri_semantic_schema.sh
./scripts/smoke_hri_session_lifecycle.sh
```

## Fase C. Perfil real seguro

Objetivo: conectar al Go2 sin riesgo fisico.

Permitido:

- Ethernet y CycloneDDS;
- topic/node list;
- TF si existe;
- camara si existe;
- lidar/cloud/estado si existe;
- snapshot;
- rosbag solo lectura;
- dialogo y contrato de voz;
- parada logica auditada.

No permitido por defecto:

- movimiento base;
- navegacion;
- brazo;
- publicacion manual a topicos candidatos.

Gate:

```bash
./scripts/go2_lab_day.sh session --interface "$TFG_GO2_INTERFACE"
./scripts/go2_lab_static_readiness.sh --interface "$TFG_GO2_INTERFACE"
./scripts/smoke_go2_lab_safe_rehearsal.sh
./scripts/smoke_runtime_contract.sh
./scripts/validate_go2_real_adapter_contract.sh
```

## Fase D. Micro-movimiento real

Objetivo: probar movimiento fisico minimo, no navegacion autonoma.

Condiciones:

- supervisor presente;
- mando fisico/vendor controller disponible;
- zona marcada de unos 3 x 3 m, usando al principio solo una subzona central de 1.2 x 1.2 m;
- parada fisica identificada;
- host grabando logs y rosbag;
- `TFG_GO2_REAL_MOTION_ENABLE=1`;
- transporte `audit_log` para ensayo;
- `ros2_topic` solo cuando el puente este validado y existan flag supervisado e informe presencial completo.

Acciones:

- avanzar <= 0.20 m;
- retroceder <= 0.10 m;
- girar <= 15 grados;
- stop/emergency abort.

## Fase E. Navegacion real acotada

Objetivo: pasar de micro-movimiento a mapa pequeno.

Condiciones:

- mapa del laboratorio pequeno;
- `map -> odom -> base_link` estable;
- geofence fisico medido;
- costmaps revisados;
- velocidad limitada;
- `TFG_GO2_REAL_NAV_ENABLE=1`.

Acciones:

- ir a zona segura;
- ir a checkpoint conocido;
- volver a inicio;
- cancelar y abortar;
- grabar rosbag con comandos, TF, odom, estado y sensores.

## Fase F. Vision real basica

Objetivo: usar sensores disponibles sin depender de YOLO.

Primero:

- camara orbital externa primaria cuando exista; camara Go2 solo auxiliar;
- snapshot;
- visualizacion RViz/rqt;
- ArUco;
- colores simples sobre objetos preparados;
- actualizacion de `/api/environment`.

Distincion clave:

- "ve al punto 32": destino conocido;
- "busca la pelota naranja": percepcion primero, movimiento despues;
- "acercate al marcador 23": requiere deteccion, TF y geofence.

## Fase G. Brazo D1 real (historica, superada)

Objetivo: conectar manipulacion cuando exista contrato estable.

Ruta:

- conservar `MockArmRuntime`;
- definir runtime real D1/MoveIt;
- validar `JointState`;
- poses nombradas: `ready`, `stow`;
- gripper open/close;
- agarre basico sin carga;
- antigua activacion `TFG_GO2_REAL_ARM_ENABLE=1` (superada; no activa D1 en
  Go2).

## Fase H. Perfil full-lab

Objetivo: unir locomocion, vision y brazo.

Activacion:

```bash
export TFG_TARGET_MODE=HARDWARE
export TFG_GO2_REAL_FULL_ENABLE=1
export TFG_GO2_COMMAND_TRANSPORT=ros2_topic
export TFG_GO2_ALLOW_SUPERVISED_PUBLISH=1
export TFG_GO2_GATE_REPORT_PATH="$PWD/var/go2_lab_safe/gate_evidence/<sesion>/report_latest.json"
export TFG_GO2_COMMAND_TOPIC=/tfg/go2/high_level_command
```

Este perfil solo debe usarse cuando existan:

- puente Go2 validado;
- gates presenciales completos en el informe indicado;
- parada fisica homologada;
- mapa real;
- geofence real;
- vision basica estable;
- contrato D1 estable;
- logs y rosbag activos.

La publicacion sale siempre por `/tfg/go2/high_level_command`. El runtime no
permite sustituir ese bridge por un topic vendor directo.

## Auditoria diaria

Antes de cambios grandes:

```bash
./scripts/validate_hri_offline_release.sh
./scripts/smoke_runtime_contract.sh
./scripts/validate_go2_real_adapter_contract.sh
python -m pytest -q
```

Antes de robot real:

```bash
./scripts/go2_lab_day.sh review
./scripts/go2_lab_day.sh session --interface "$TFG_GO2_INTERFACE"
```

## Criterio de 100%

El sistema se considera completo cuando:

- la simulacion ejecuta acciones reales ROS y todos los mocks son sustituibles;
- la UI permite conversar, previsualizar, confirmar, abortar y ver estado;
- cada accion tiene perfil, ejemplos, test y razon de bloqueo;
- `HARDWARE_SAFE_LAB` es usable sin riesgo;
- `HARDWARE_MICRO_LAB`, `HARDWARE_MAPPED_LAB` y `HARDWARE_FULL_LAB` describen rutas de base auditadas y activables solo por flags; `HARDWARE_ARM_LAB` permanece cerrado y solo documenta compatibilidad historica;
- no hay movimiento fisico por defecto;
- la transicion sim-to-real no requiere cambiar el parser ni el grafo HRI.
