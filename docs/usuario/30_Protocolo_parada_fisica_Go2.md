# Protocolo de parada fisica Go2

## Regla principal

La parada logica del panel y el script:

```bash
./scripts/go2_lab_day.sh stop
```

detienen flujo HRI, gateway y bridges del host. No son una parada fisica
homologada del Go2.

Antes de programar o probar micro-movimientos debe existir una parada
fisica/vendor identificada, revisada presencialmente con revision externa y
registrada como evidencia.

## Preparar checklist

```bash
cd ~/TFG/TFG
./scripts/go2_lab_day.sh stop-protocol
```

Genera:

```text
var/go2_lab_safe/physical_stop_protocol_latest.md
```

El contrato versionado vive en:

```text
config/lab/go2_physical_stop_protocol.json
```

## Capas

| Capa | Estado | Uso |
|---|---|---|
| Parada fisica/vendor | validacion presencial obligatoria | primera entrega tecnica antes de mover |
| Aborto logico del host | implementado | limpia flujo HRI y procesos host |
| Parada runtime Unitree | pendiente de contrato vendor | futura entrega tecnica software del adaptador validado |

## Lo que no hace este protocolo

- no publica ROS;
- no escribe en CPU del robot;
- no activa `publish_control`;
- no autoriza un topic Unitree inferido por nombre;
- no mezcla rutas grandes de Gazebo con hardware.
