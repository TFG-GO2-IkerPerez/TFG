# Evidencia presencial de gates Go2

## Objetivo

El Go2 compartido no debe recibir movimiento porque alguien haya editado una
variable o un JSON. Antes de implementar un adaptador real se registran
evidencias presenciales append-only para cada gate fisico.

El flujo no publica ROS, no modifica el runtime y no activa movimiento.

## Iniciar una sesion

```bash
cd ~/TFG/TFG
export TFG_GO2_GATE_SESSION="go2-lab-YYYYMMDD"
export TFG_GO2_GATE_OPERATOR="$USER"
./scripts/go2_lab_day.sh gates-init
```

## Registrar evidencia

Los estados permitidos son `PENDING`, `PASS` y `FAIL`. Un `PASS` exige testigo
y una ruta de evidencia existente. Al registrarlo se calcula y se guarda un
SHA-256 del contenido. Puede ser un archivo regular o un directorio de rosbag:
para directorios, el digest se obtiene de un manifiesto determinista de rutas,
tamanos y SHA-256 de cada archivo. No se admiten enlaces simbolicos, dispositivos
ni arboles excesivos, para que una ruta no pueda cambiar de significado entre el
registro y la revision.

```bash
./scripts/go2_lab_gate_evidence.sh record \
  --session "$TFG_GO2_GATE_SESSION" \
  --gate rosbag_observability_active \
  --status PASS \
  --operator "$USER" \
  --witness "supervisor-presente" \
  --evidence "$PWD/var/rosbags/<bag-validada>" \
  --note "Bag de estado, odometria y TF revisada presencialmente."
```

Consultar:

```bash
./scripts/go2_lab_day.sh gates-report
export TFG_GO2_GATE_REPORT_PATH="$PWD/var/go2_lab_safe/gate_evidence/$TFG_GO2_GATE_SESSION/report_latest.json"
```

El productor genera `tfg.go2.gate-report.v2`. El launcher read-only acepta solo
un informe `status=complete` y `complete=true`, con perfil
`HARDWARE_SAFE_LAB`, todos sus gates en `PASS`,
`control_publish_remains_disabled=true` y `activation_effect=none`.

Cada informe contiene la sesion, operador, evidencia por gate, `HEAD` de Git y
timestamps ISO-8601. Cuando el perfil es actuante, tambien sella un digest
determinista de los bytes y permisos de todos los archivos rastreados del
worktree, ligado a ese `HEAD`. Al validar, el commit y ese digest deben coincidir
con el repositorio actual: un informe queda obsoleto tras cualquier cambio en
archivos rastreados o al cambiar de commit, aunque el payload y las evidencias
fisicas sigan intactos. Los archivos no rastreados no forman parte de este
binding. El productor exige que las evidencias `PASS` existan,
conserven el SHA-256 registrado y sean recientes (900 segundos por defecto;
ajustable con `TFG_GO2_GATE_MAX_AGE_SECONDS`). El payload se sella con SHA-256
canonico; modificar cualquier campo fuera de `integrity` invalida el sello. Un
gate pendiente, una evidencia caducada, una sustitucion posterior de archivo o
rosbag, o datos de sesion/registro invalidos dejan el informe incompleto o hacen
que el productor falle cerrado. El digest aparece en cada entrada de `gates`,
`required_results` y `evidences`, por lo que tambien queda cubierto por el hash
canonico del informe. Los informes no actuantes de preparacion conservan su uso
local: no requieren un binding de worktree para emitirse o validarse.

Para comprobar de nuevo un informe ya emitido sin modificar registros ni activar
ningun componente:

```bash
./scripts/go2_lab_gate_evidence.sh validate \
  --report "$PWD/var/go2_lab_safe/gate_evidence/$TFG_GO2_GATE_SESSION/report_latest.json"
```

El preflight local del bridge ejecuta esta misma validacion antes de cargar ROS
o SDK2 y, ademas, exige que el informe corresponda exactamente al perfil
actuante solicitado:

```bash
./scripts/go2_lab_day.sh bridge-preflight \
  --target-mode HARDWARE_MICRO_LAB \
  --interface "$TFG_GO2_INTERFACE" \
  --gate-report "$TFG_GO2_GATE_REPORT_PATH"
```

Un `PASS` de sello/evidencias no basta para abrir SDK2. Autoridad, atestacion de
telemetria, aprobacion privada e identidad del robot son checks independientes y
fail-closed. Este comando es local: no consulta ROS, no abre red y no mueve el
robot.

El informe no habilita movimiento: solo permite iniciar observabilidad con todas
las capacidades reales forzadas a cero.

Para generar la bag de observabilidad sin escribir topicos a mano:

```bash
./scripts/go2_lab_day.sh record-readonly
```

Ese comando solo graba topicos visibles de lectura declarados en el manifiesto
Go2 protegido. No incluye candidatos de control.

## Gates obligatorios

- `vendor_control_contract_reviewed`
- `physical_stop_path_validated`
- `rosbag_observability_active`
- `clear_micro_area_marked`
- `supervisor_present`

Aunque todos figuren en `PASS`, el resultado solo habilita una revision de
implementacion. `publish_control` sigue siendo `false`: el adaptador validado,
la parada real y sus smokes forman una fase posterior separada.

## Activacion posterior del bridge host

El informe presencial no publica nada por si mismo. Cuando el bridge Unitree
host-only haya sido revisado con revision tecnica, `UnitreeRealRuntime` exige todas
estas condiciones para emitir un envelope ROS:

```bash
export TFG_GO2_COMMAND_TRANSPORT=ros2_topic
export TFG_GO2_ALLOW_SUPERVISED_PUBLISH=1
export TFG_GO2_GATE_REPORT_PATH="$PWD/var/go2_lab_safe/gate_evidence/<sesion>/report_latest.json"
export TFG_GO2_COMMAND_TOPIC=/tfg/go2/high_level_command
```

El runtime valida que todos los gates obligatorios esten en `PASS` y solo
acepta `/tfg/go2/high_level_command`. No permite publicar directamente a
`/api/sport/request`, `/arm_Command` ni otros topics vendor.

## Evidencia local

Los registros quedan bajo:

```text
var/go2_lab_safe/gate_evidence/<session>/
```

No se versionan porque contienen evidencia operativa de cada jornada.
