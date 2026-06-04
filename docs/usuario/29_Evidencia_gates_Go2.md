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
y una ruta de evidencia existente.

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
```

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
