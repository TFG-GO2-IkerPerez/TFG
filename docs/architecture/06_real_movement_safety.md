# Seguridad de movimiento real (Go2)

Este documento describe el blindaje de la capa de movimiento del robot real
(`UnitreeRealRuntime`). Solo afecta a la rama hardware; la simulacion no usa nada
de esto. Toda la logica es pura y validable sin robot (tests offline), y todo
queda gated: por defecto el runtime registra los comandos en un log auditable y
no publica nada a ROS2.

Es una capa ADICIONAL al gating por perfil/flags y al `SafetySupervisor`. El
bridge supervisado (`go2_bridge`) sigue siendo la autoridad final sobre el robot.

## 1. La parada real es StopMove, nunca Move(0,0,0)

Sport Mode del Go2 puede **ignorar** un `Move` de modulo cero. La parada fiable es
el comando `StopMove`. Por eso el runtime enruta SIEMPRE a `StopMove` cualquiera
de estos casos:

- una orden `stop` / `emergency` (categoria `safety`);
- un nombre de gait de parada (`stop`, `parar`, `detente`, `quieto`, `halt`...);
- un `Move` cuyo vector de velocidad tiene modulo ~0 (por debajo de
  `GO2_ZERO_VELOCITY_EPS`).

Un movimiento con velocidad no nula se enruta a `Move`, con las velocidades
**capadas** al maximo del perfil activo.

La decision se toma por **nombre de api** (`StopMove` / `Move`), no por el numero.
El `api_id` es solo metadato para el bridge.

### Aviso sobre los api_id

El `api_id` de Sport Mode **depende del firmware/command-set** del robot. En el
proyecto se tratan como dato a verificar contra el Go2 real antes de fiarse:

- `StopMove = 1003` y `Move = 1008` estan confirmados de forma independiente en
  dos fuentes (ver creditos). El resto va marcado con `verify_on_robot: true`.
- La logica de parada NO depende de que el numero sea exacto: enruta por nombre.

El catalogo vive en [`config/go2/action_allowlist.yaml`](../../config/go2/action_allowlist.yaml),
con `command_set.verify_on_robot: true` y una nota explicita.

## 2. Dedupe de StopMove

Una rafaga de paradas (p. ej. 10 stops en menos de 1 s desde la voz, la UI y un
watchdog a la vez) no debe saturar el canal de control (en real, el DataChannel
WebRTC). El runtime aplica una ventana de dedupe (`TFG_GO2_STOPMOVE_DEDUPE_S`,
1 s por defecto):

- la primera parada se envia fisicamente;
- las siguientes dentro de la ventana se **deduplican** (el robot ya esta
  frenando), pero **se siguen auditando**;
- pasada la ventana, una nueva parada vuelve a enviarse.

El `StopMove` nunca se bloquea por ningun otro gate: la parada debe poder
ejecutarse siempre.

## 3. Allowlist de api por perfil

Cada perfil hardware tiene una allowlist de comandos Sport Mode permitidos
(allow-list: solo esos nombres proceden; `StopMove` siempre permitido):

| Perfil | Permite | Capa de velocidad (lin / lat / ang) |
|---|---|---|
| `safe_lab` | solo `StopMove` | 0 / 0 / 0 (sin movimiento) |
| `micro_lab` | `StopMove`, `Move`, `BalanceStand`, `StandUp`, `StandDown`, `RecoveryStand`, `Damp` | 0.12 / 0.08 / 0.25 |
| `mapped_lab` | idem | 0.5 / 0.3 / 0.6 |
| `full_lab` | idem | 0.8 / 0.4 / 1.0 |

`RecoveryStand` y `StandDown` exigen confirmacion (la gestiona el grafo HRI /
TaskManager). Las acrobacias y danzas (`FrontFlip`, `BackFlip`, `FrontJump`,
`Handstand`, `Bound`, `MoonWalk`, `Dance1/2`, `Hello`, `Stretch`, `Scrape`...)
estan en `hard_blocked`: se rechazan en cualquier perfil. Es defensa en
profundidad: el parser/grafo no las emite, pero si llegaran se rechazan.

El perfil activo se deriva de los flags armados:
`full_lab` > `mapped_lab` > `micro_lab` > `safe_lab`.

## 4. Gate de movimiento por freshness de odometria

En laboratorio, el movimiento real solo se permite con estado fresco del robot.
La ruta ROS de seguridad en vivo (`LiveMotionSafetyState`) exige odometria
fresca para movimiento fisico independientemente del opt-in historico. El
runtime auditado conserva la configuracion explicita:

- `TFG_GO2_REQUIRE_FRESH_ODOM=1`
- un proveedor de odometria inyectado (devuelve la edad en segundos del ultimo
  dato de odometria, o `None` si nunca llego).

Comportamiento de la ruta armada:

- sin odometria (`None`) o con odometria mas vieja que `TFG_GO2_ODOM_MAX_AGE_S`
  (0.5 s por defecto): el `Move` se **bloquea**; solo se permite `StopMove`;
- con odometria fresca: el `Move` procede (capado).

`HARDWARE_SAFE_LAB` ya bloquea todo movimiento por perfil; el gate de freshness
es la segunda barrera para `micro_lab` / `mapped_lab` / `full_lab`.

## 5. Ningun LLM/MCP acciona el robot

- El parser es cerrado y basado en reglas; ningun LLM emite comandos ROS.
- Ningun servidor MCP/LLM publica a topics de control. El catalogo de un MCP
  externo solo se usa como referencia documental.
- El unico camino al robot es: parser -> grafo HRI -> `SafetySupervisor` ->
  `TaskManager` -> `UnitreeRealRuntime` -> (gated) envelope JSON al bridge fijo
  `/tfg/go2/high_level_command` -> bridge supervisado.

## 6. Referencia de variables de entorno

| Variable | Por defecto | Efecto |
|---|---|---|
| `TFG_GO2_ACTION_ALLOWLIST_PATH` | `config/go2/action_allowlist.yaml` | Ruta de la allowlist |
| `TFG_GO2_STOPMOVE_DEDUPE_S` | `1.0` | Ventana de dedupe de StopMove (s) |
| `TFG_GO2_REQUIRE_FRESH_ODOM` | `0` | Arma el gate de freshness del runtime auditado; la ruta ROS viva ya exige odometria fresca |
| `TFG_GO2_ODOM_MAX_AGE_S` | `0.5` | Edad maxima de odometria para mover (s) |

El transporte y los gates de publicacion supervisada
(`TFG_GO2_COMMAND_TRANSPORT`, `TFG_GO2_ALLOW_SUPERVISED_PUBLISH`,
`TFG_GO2_GATE_REPORT_PATH`) se documentan en el contrato
[`config/lab/go2_real_adapter_contract.json`](../../config/lab/go2_real_adapter_contract.json).

## 7. Observabilidad

`UnitreeRealRuntime.snapshot()` expone un bloque `motion_safety` con: perfil de
allowlist activo, version y ruta de la allowlist, ventana de dedupe, estado del
gate de freshness y `command_set_verify_on_robot`. Cada comando aceptado se
registra en el log de auditoria con su `vendor_routing` (api elegido, api_id,
si fue parada/dedup, velocidades pedidas y capadas).

## 8. Validacion offline

`tests/test_go2_real_motion_safety.py` cubre, sin robot:

- routing StopMove (velocidad cero, emergencia, y que nunca sale Move(0,0,0));
- Move con velocidad capada por perfil;
- dedupe de StopMove (rafaga -> 1 envio fisico; reenvio tras la ventana);
- allowlist (acrobacias prohibidas, accion fuera de perfil rechazada, Move
  capado aceptado) y pin de `StopMove=1003` / `Move=1008` en el YAML;
- gate de freshness (sin odom / odom obsoleta bloquean Move; StopMove siempre
  permitido; odom fresca permite Move).

## 9. Estado vivo de seguridad y API

El orquestador publica cada 200 ms el snapshot
`tfg.go2.live-motion-safety.v1` en `/tfg/go2/motion_safety_state`. Expone
`movement_allowed`, `navigation_allowed`, razones de bloqueo, entradas vistas y
el estado de scan, odometria, salud, modo de movimiento, geofence y
localizacion. En perfiles mapeados la navegacion exige tambien localizacion
valida.

El gateway lo consume solo cuando opera con orquestador ROS y lo ofrece en
`GET /api/runtime/motion-safety`. Un topic ausente o obsoleto se muestra como
estado no fresco; no se interpreta como permiso. La ruta permite al Centro de
Control y a clientes diagnosticar el gate, pero no reconoce acknowledgements,
no cambia perfiles y no publica control.

## 10. Bridge SDK2 implementado y fail-closed

`go2_bridge.command_bridge` recibe envelopes auditados de
`/tfg/go2/high_level_command` y publica su trazabilidad en
`/tfg/go2/command_bridge/status` y `/tfg/go2/command_bridge/audit`. El backend
por defecto es `dry_run`. El backend `sdk2` no llega a inicializarse sin todos
estos requisitos:

- `TFG_GO2_BRIDGE_ARMED=1`;
- `TFG_TARGET_MODE` en `HARDWARE_MICRO_LAB`, `HARDWARE_MAPPED_LAB` o
  `HARDWARE_FULL_LAB`;
- `TFG_GO2_SDK2_DOMAIN_ID` e `TFG_GO2_SDK2_INTERFACE` explicitos;
- `TFG_GO2_GATE_REPORT_PATH` con informe vigente, perfil coincidente, evidencia
  en `PASS`, efecto `none` y publicacion de control previamente deshabilitada.

El informe se considera vigente solo si su marca `generated_at` esta entre cinco
segundos en el futuro y 900 segundos (15 minutos) en el pasado. Superar este
control permite iniciar el proceso SDK2; no declara el laboratorio listo ni
prueba que el robot haya recibido una orden o se haya detenido.

El subconjunto SDK2 inicial es cerrado: solo `StopMove` y `Move`. Cada `Move`
debe ser un paso bounded, con parametros finitos y bajo los techos del bridge;
el canal prioritario acepta exclusivamente `StopMove`. La cola es acotada, una
parada interrumpe trabajo pendiente y el cierre intenta un `StopMove` final.
Esto describe software implementado, no una acreditacion fisica del canal
vendor ni de los `api_id` frente al firmware instalado.

## 11. Validacion offline

Ademas de la suite indicada arriba, el bridge sin robot se valida con:

```bash
./scripts/smoke_go2_real_safety_offline.sh
./scripts/smoke_go2_command_bridge.sh
```

El segundo comando fuerza `dry_run`, no importa SDK2 ni abre red del robot. La
apertura manual de SDK2 no es un smoke de escritorio: solo se considera despues
del protocolo fisico de [operaciones](../operations/09_go2_real_safety_lab_validation.md).

## 12. Creditos

Ideas y catalogos reimplementados (sin copiar codigo); ver tambien la seccion de
referencias de la memoria:

- `legion1581/unitree_webrtc_connect` (MIT): catalogo Sport / api_id.
- `tfoldi/go2-webrtc` (BSD-2): confirmacion de api_id.
- `roy4222/PawAI` (idea): parada fiable = StopMove (no Move(0,0,0)) y dedupe.
- `abizovnuralem/go2_ros2_sdk` (BSD-2): patron de arbitraje (twist_mux) [P1].
