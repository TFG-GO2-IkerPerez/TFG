# 02. Red y acceso a Go2W + D1

## Objetivo

Dejar solo los pasos de red y hardware que no puedo ejecutar sin el robot fisico.

## Cuando aplica

- cuando estes en el laboratorio
- cuando tengas el `Go2W + D1` delante
- cuando vayas a sustituir `mock_hw` por control real

## Lo que ya he hecho yo

- descargar `unitree_sdk2`, `unitree_sdk2_python`, `unitree_ros2` y `unitree_mujoco`
- dejar el entorno Linux organizado y compilable
- dejar un reporte local de preflight generable con:

```bash
cd ~/TFG/repo
./scripts/collect_wsl_preflight_report.sh
```

## Lo que si tienes que hacer tu en el laboratorio

1. Confirmar el modelo exacto del robot y el firmware.
2. Confirmar si el `Go2W` exige `AI mode` para la interfaz que vais a usar.
3. Conectar el PC a la red del robot o a la LAN del laboratorio.
4. Identificar la IP real del `Go2W`.
5. Ejecutar un ejemplo oficial de `unitree_sdk2_python` contra el robot real.
6. Comprobar lectura de estado antes de mandar cualquier movimiento.
7. Confirmar como aparece el `D1` en la integracion real.

## Prueba minima obligatoria

No avances a la voz real hasta que puedas demostrar una de estas dos cosas:

- lectura de estado del Go2W desde los ejemplos oficiales
- movimiento simple controlado desde ejemplo oficial validado por un responsable del laboratorio

## Datos que debes anotar

- IP real del robot
- firmware
- modo de control
- comando exacto que funciono
- limitaciones observadas del D1

## Bloqueos

- robot y red de laboratorio no accesibles desde esta sesion
