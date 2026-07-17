# Protocolo de laboratorio fisico (cuadrado abierto + cobertura supervisada)

> **Decision vigente (2026-07-17).** Este protocolo no habilita D1: el brazo
> se demuestra solo en Gazebo y nunca se conecta ni publica hacia hardware Go2.
> La camara orbital externa es la fuente primaria cuando existe; la camara Go2
> queda como auxiliar de diagnostico. El giro de 360 grados deja de ser un paso
> por defecto y solo puede usarse como fallback acotado, explicitamente
> justificado por cobertura LiDAR o percepcion. `SafetySupervisor` autoriza y
> `/tfg/hri/action_state` es la verdad de progreso y resultado.

Como montar y operar el laboratorio real del Go2 para el modo de descubrimiento:
un cuadrado abierto sin paredes internas y objetos colocados alrededor. La
observacion inicial usa primero la camara orbital externa cuando exista; la
camara Go2 es auxiliar. La simulacion `lab_discovery` puede reproducir una
recuperacion de cobertura, pero no convierte el giro de 360 grados en requisito
por defecto del laboratorio fisico.

Complementa, no sustituye:
[06_Percepcion_sim_to_real.md](../architecture/06_Percepcion_sim_to_real.md)
(arquitectura), [09_scan_first_gate.md](../architecture/09_scan_first_gate.md)
(contrato del gate) y
[10_Calibracion_percepcion_laboratorio.md](10_Calibracion_percepcion_laboratorio.md)
(calibracion y aceptacion del modelo).

## 1. El cuadrado de laboratorio

- Superficie despejada y plana, sin paredes ni barreras internas. El perimetro es
  un geofence logico, no fisico.
- Marca una **zona segura / origen**: el robot arranca ahi y es el punto de
  repliegue (`emergency_abort_to_safe_zone`).
- Coloca los objetos alrededor del robot, a distancias y posiciones variables.
  Cantidad moderada (orientativo 7-8 en la simulacion canónica, menos si el
  espacio real obliga) para que el barrido los cubra sin solaparse.
- Operador fuera del cuadrado, junto a la parada fisica, con linea de vision.
- Distancia minima a personas y a los limites segun la politica de seguridad.

## 2. Catalogo de objetos y clases

Taxonomia congelada (orden estable de
[config/perception/yolo26_lab_dataset.yaml](../../config/perception/yolo26_lab_dataset.yaml),
usada por preparacion, entrenamiento, evaluacion y runtime):

`person, bottle, cup, backpack, chair, ball, box, button, cone`

- `bag` se normaliza a `backpack`; no se crea una clase duplicada.
- Son objetos cotidianos y disponibles, identificables por YOLO26 sin etiqueta.
- `person` aporta solo percepcion: el pipeline no autoriza aproximacion,
  seguimiento ni contacto, y su recogida exige consentimiento (gobernanza del
  config).
- Puede haber varios objetos de la misma clase/color: la percepcion los marca
  como ambiguos y el HRI pide aclaracion por posicion/indice (no resuelve por
  proximidad en silencio).

## 3. Zonas y fiduciales

En el laboratorio real habra **pocas zonas**: identificar zonas por vision es
dificil, asi que se usan fiduciales ArUco para las que se prueben.

- ArUco SOLO para elementos estables: zona segura, calibracion, y opcionalmente el
  boton o una zona de inspeccion. No se depende de etiqueta en pelota/botella.
- Los fiduciales complementan a YOLO26, no lo sustituyen (doc 06 seccion 9).

## 4. Procedimiento scan-first (sim y real, con gates distintos)

1. Arrancar en la zona segura, en modo observacion.
2. Revisar el inventario de la camara orbital externa y el LiDAR sin movimiento.
   La camara Go2 solo aporta diagnostico auxiliar. Si la cobertura sigue siendo
   insuficiente, `robot, explora el laboratorio` puede pedir un giro de 360
   grados segmentado, con limites y justificacion registrados; no es la ruta
   inicial ni se ejecuta automaticamente.
3. El gate (`perception_bridge/scan_gate.py`) solo habilita acciones sobre objetos
   cuando el inventario es util, fresco y, en hardware, con detecciones validadas
   en 3D, salud de percepcion vigente y aceptacion del operador.
4. Hasta entonces solo estan disponibles parada, emergencia, estado, observacion y
   el propio barrido. La pinza y la navegacion libre quedan bloqueadas.
5. Con el entorno reconocido, ya se usa voz o grafo para observacion,
   fotografias e inspeccion. Las acciones de brazo permanecen en simulacion.
6. Un reinicio, cambio de montaje, TF invalido o degradacion del sensor obliga a
   repetir el barrido (`must_rescan`).

## 5. Pipeline de modelo (orden de ejecucion, offline)

Todo local, sin descargas. Ver detalle y gates en
[10_Calibracion_percepcion_laboratorio.md](10_Calibracion_percepcion_laboratorio.md).

```bash
# 0) Capturar frames read-only desde camara real o directorio local
./scripts/capture_yolo26_lab_dataset.sh \
  --session-config config/perception/templates/capture_session.yaml \
  --output /ruta/capturas/yolo26-lab-run01

# 1) Preparar dataset local en el orden canonico de clases
python3 tools/prepare_yolo26_lab_dataset.py \
  --config config/perception/yolo26_lab_dataset.yaml \
  --source-yaml /ruta/source/data.yaml --output /ruta/dataset

# 2) Auditar el dataset (Gate 1: sin imagenes sin etiqueta, sin fuga entre splits)
python3 tools/audit_yolo26_dataset.py --dataset /ruta/dataset --format both

# 3) Preparar entorno bloqueado y entrenar YOLO26n desde pesos locales
TFG_ULTRALYTICS_SPEC="ultralytics==<version-validada>" \
  ./scripts/prepare_yolo26_perception.sh --no-download-weights
python3 tools/train_yolo26_lab.py \
  --config config/perception/yolo26_lab_dataset.yaml \
  --dataset-yaml /ruta/dataset/dataset.yaml --weights /ruta/yolo26n.pt \
  --output /ruta/runs

# 4) Evaluar calidad + latencia
python3 tools/evaluate_yolo26_lab.py \
  --config config/perception/yolo26_lab_dataset.yaml \
  --dataset-yaml /ruta/dataset/dataset.yaml --weights /ruta/best.pt \
  --report /ruta/eval.json

# 5) Puerta de aceptacion POR CLASE (Gate 2): no se aprueba por la media global
python3 tools/yolo26_acceptance_gate.py \
  --config config/perception/yolo26_lab_dataset.yaml \
  --evaluation-report /ruta/eval.json --report /ruta/acceptance.json
#   exit 0 = aceptado; exit 1 = rechazado (revisa disable_classes y reentrena)

# 6) Exportar bundle reproducible (ONNX obligatorio; TensorRT opcional por host)
./scripts/export_yolo26_perception.sh \
  /ruta/best.pt /ruta/eval.json /ruta/acceptance.json \
  /ruta/deployment onnx

# 7) Verificar exactamente el artefacto que cargara el runtime
python3 tools/export_yolo26_lab.py verify \
  --manifest /ruta/deployment/deployment_manifest.json \
  --weights /ruta/deployment/yolo26_lab.onnx
```

La aceptacion es por clase: cada clase requerida debe cumplir su umbral
(`evaluation.acceptance` del config). Una clase que falla se deshabilita para uso,
no se oculta con la media global. `YOLO26n` es el baseline obligatorio; `YOLO26s`
solo tras benchmark real que mantenga la latencia.
Los perfiles `HARDWARE_MICRO_LAB`, `HARDWARE_MAPPED_LAB` y
`HARDWARE_FULL_LAB` exigen este manifiesto; `HARDWARE_SAFE_LAB` sin manifiesto
queda limitado a observacion y calibracion.

## 6. Seguridad y limites

- El primer dia real se queda en lectura/inventario; el movimiento y la
  interaccion fisica llegan despues, supervisados.
- La autoridad final de movimiento es `SafetySupervisor` + geofence + costmap; la
  vision solo propone candidatos.
- Licencia Ultralytics (AGPL/Enterprise): no se versionan pesos ni se descargan en
  arranque seguro; resolver la licencia antes de cualquier distribucion.

## Reconocimiento inicial en laboratorio

El reconocimiento inicial es read-only: camara orbital externa cuando exista,
LiDAR e inventario. Un `explore_environment` con giro de 360 grados segmentado
solo se valora como fallback ante cobertura insuficiente demostrable; requiere
limites, justificacion y autorizacion de `SafetySupervisor`. Hasta que el
inventario sea aceptado y `action_state` confirme el resultado, las acciones
hacia objetos concretos permanecen bloqueadas por scan-first.

Para validar el flujo sin robot se usan `scripts/smoke_scan_first_contract.sh`, `scripts/smoke_go2_real_safety_offline.sh` y `scripts/smoke_lab_discovery_hri.sh`. En laboratorio, el mismo contrato debe ejecutarse con transporte auditado primero y solo despues con publicacion supervisada al bridge Go2.
