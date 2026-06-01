# Informe integrado de readiness Go2

## Objetivo

Antes de entrar en una sesion real conviene tener una salida unica que resuma:

- contrato Go2 protegido;
- protocolo de parada fisica;
- evidencia de gates si existe;
- ultimo readiness estatico;
- ultima sesion de voz;
- frontera de movimiento real.

## Comando

```bash
cd ~/TFG/TFG
./scripts/go2_lab_day.sh review
```

Tambien puedes fijar una sesion concreta de gates:

```bash
export TFG_GO2_GATE_SESSION="go2-lab-YYYYMMDD"
./scripts/go2_lab_day.sh review
```

## Resultado

El informe queda en:

```text
var/go2_lab_safe/readiness_report_YYYYMMDD-HHMMSS/readiness_report.json
var/go2_lab_safe/readiness_report_latest.txt
```

La salida normal para desarrollo offline es:

```text
status=READY_FOR_READ_ONLY_LAB_SESSION
physical_motion_allowed=false
physical_motion_status=BLOCKED_PENDING_SUPERVISED_GATES
activation_effect=none
```

Si algun dia todos los gates presenciales pasan, el informe puede cambiar a
`BLOCKED_PENDING_VALIDATED_ADAPTER`: eso no activa movimiento, solo indica que
ya se puede revisar la implementacion del adaptador real.

Incluso despues de esa revision, `UnitreeRealRuntime` solo permite
`ros2_topic` si se exportan `TFG_GO2_ALLOW_SUPERVISED_PUBLISH=1`,
`TFG_GO2_GATE_REPORT_PATH=<report_latest.json>` y
`TFG_GO2_COMMAND_TOPIC=/tfg/go2/high_level_command`. El informe no autoriza
publicacion directa a topics vendor.
