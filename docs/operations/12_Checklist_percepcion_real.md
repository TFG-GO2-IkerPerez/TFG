# Checklist de percepcion real en laboratorio

Checklist publica y breve para ejecutar la primera fase de percepcion real del
Go2 en laboratorio. Complementa
[10_Calibracion_percepcion_laboratorio.md](10_Calibracion_percepcion_laboratorio.md)
y [11_protocolo_laboratorio_fisico.md](11_protocolo_laboratorio_fisico.md).

Este documento no sustituye la evidencia de sesion: no demuestra por si mismo que
el robot real, el dataset o el modelo hayan sido validados fisicamente.

## Estado operativo

- Validado en simulacion/offline: contratos de scan-first, flujo HRI de
  descubrimiento, seguridad offline y pipeline local de percepcion.
- Pendiente de prueba fisica: captura real del dataset, auditoria con evidencia
  de laboratorio, entrenamiento/evaluacion aceptados por clase, export del modelo
  usado por runtime y primer barrido 360 con el Go2 real.
- Entorno canonico: Ubuntu nativo en `/home/tfgold/TFG/TFG`. Windows se usa solo
  como cliente remoto.

### Gate automatico previo al dataset

La preparacion del baseline y su prueba CUDA pueden quedar desacopladas de la
terminal. La segunda unidad espera a que la campaña semantica V8 libere la GPU,
reintenta fallos transitorios de host y conserva su estado en
`var/perception/yolo26-runtime-validation/`:

```bash
./scripts/yolo26_prepare_service.sh start
./scripts/yolo26_runtime_validation_service.sh start
tfg-background-monitor --campaign hri-qwen3-1.7b-v8-context-r2 --watch 5
```

El resultado `baseline_ready_awaiting_real_dataset` acredita entorno aislado,
pesos locales, inferencia CPU/CUDA y contratos de inventario/fusion. Solo
habilita observacion en `HARDWARE_SAFE_LAB`; no acredita precision por clase ni
autoriza movimiento. El modelo propio solo puede promocionarse tras completar
los pasos 3 a 6 con capturas reales y test congelado.

## Invariantes de seguridad

- La fase de captura y auditoria se ejecuta en `HARDWARE_SAFE_LAB` y en modo
  read-only: no se publica a control, no se habilita navegacion y no se ejecutan
  acciones de voz/grafo sobre objetos.
- El operador permanece fuera del cuadrado, junto a la parada fisica, con linea
  de vision completa.
- La percepcion propone observaciones; `SafetySupervisor`, geofence, costmaps,
  parada fisica y aceptacion humana siguen siendo la autoridad de movimiento.
- Imagenes, rosbag y datos personales se guardan fuera de la documentacion
  publica. Si aparece una persona, la captura exige consentimiento explicito de
  esa sesion y minimizacion de fondo.

## Checklist secuencial

### 1. Preparar zona y objetos

- [ ] Marcar una zona abierta, plana y despejada de aproximadamente 3x3 m.
- [ ] Marcar origen/zona segura y punto de repliegue.
- [ ] Retirar paredes internas, cables, obstaculos no controlados y objetos
  fragiles.
- [ ] Colocar objetos cotidianos alrededor del robot, con separacion suficiente
  para evitar solapes: botella, taza/vaso, mochila, silla, pelota, caja, boton y
  cono.
- [ ] Incluir `person` solo si existe consentimiento y necesidad de esa muestra.
- [ ] Registrar `session_id`, commit, host, firmware, sensores, perfil hardware y
  ruta privada de evidencia.

### 2. Arrancar en `HARDWARE_SAFE_LAB` read-only

- [ ] Confirmar parada fisica y parada software antes de capturar.
- [ ] Confirmar que el perfil activo es `HARDWARE_SAFE_LAB`.
- [ ] Confirmar que no hay publicacion a topics de control.
- [ ] Ejecutar o adjuntar la evidencia de seguridad offline con
  `smoke_go2_real_safety_offline.sh`.
- [ ] Mantener voz operativa, grafo de acciones y navegacion bloqueados.

### 3. Capturar dataset real

- [ ] Capturar frames con `capture_yolo26_lab_dataset.sh`.
- [ ] Cubrir variacion real de distancia, escala, orientacion, iluminacion,
  fondo, oclusion y desenfoque moderado.
- [ ] Capturar negativos y distractores sin clases objetivo.
- [ ] Separar sesiones para que una rafaga no domine el dataset.
- [ ] Guardar manifiesto, hashes y prueba de captura subscribe-only.
- [ ] No versionar imagenes reales ni consentimientos en el repositorio publico.

### 4. Etiquetar y auditar dataset

- [ ] Etiquetar con la taxonomia canonica de
  `config/perception/yolo26_lab_dataset.yaml`.
- [ ] Normalizar `bag` a `backpack`; no crear clases duplicadas.
- [ ] Mantener color como atributo o metadato, no como clase nueva.
- [ ] Separar `train`, `val` y `test` por sesion, secuencia e instancia fisica.
- [ ] Auditar con `audit_yolo26_dataset.py` y, si aplica en la ruta local, con el
  dataset audit `perception_dataset_audit.py`.
- [ ] Bloquear avance si hay imagenes sin etiqueta, ids invalidos, etiquetas
  huerfanas no justificadas o fuga entre splits.

### 5. Entrenar, evaluar y aceptar

- [ ] Entrenar con `train_yolo26_lab.py` usando pesos locales y configuracion
  congelada.
- [ ] Evaluar con `evaluate_yolo26_lab.py` sobre el `test` congelado.
- [ ] Registrar metricas por clase: soporte, precision, recall, F1, AP y
  principales confusiones.
- [ ] Pasar `yolo26_acceptance_gate.py` con decision por clase.
- [ ] No aprobar por media global: una clase que falla se deshabilita o vuelve a
  captura/etiquetado.

### 6. Exportar y generar readiness

- [ ] Exportar el bundle reproducible con `export_yolo26_perception.sh`.
- [ ] Registrar hash, manifiesto y artefacto exacto que cargara runtime.
- [ ] Generar el informe con `yolo26_readiness_report.sh`.
- [ ] Mantener `HARDWARE_SAFE_LAB` read-only si falta manifiesto aceptado,
  readiness vigente o evidencia de aceptacion por clase.

### 7. Validar contratos antes del robot real

- [ ] Ejecutar `smoke_scan_first_contract.sh` para el contrato scan-first.
- [ ] Ejecutar `audit_perception_inventory_contract.sh --generate-lab-discovery --seed 42 --min-objects 8 --max-objects 8` como referencia simulada.
- [ ] Cuando exista inventario real guardado, ejecutar `audit_perception_inventory_contract.sh --inventory-json <ruta> --mode hardware` y bloquear avance si no pasa.
- [ ] Ejecutar `smoke_lab_discovery_hri.sh` para el flujo HRI de descubrimiento.
- [ ] Ejecutar `smoke_go2_real_safety_offline.sh` para seguridad offline.
- [ ] Tratar estos smokes como validacion de contrato/simulacion/offline, no como
  prueba fisica del robot real.

### 8. Pasar a `HARDWARE_MICRO_LAB` y barrido 360

- [ ] Cambiar a `HARDWARE_MICRO_LAB` solo con parada fisica probada, geofence
  marcada, rosbag activo, operador presente y gates anteriores aceptados.
- [ ] Ejecutar primero el scan 360: giro controlado, sin traslacion no autorizada.
- [ ] Revisar cobertura angular, freshness, TF, FPS, huecos de frames y salud de
  percepcion.
- [ ] Clasificar cada deteccion como 2D no navegable, 3D pendiente, 3D candidato,
  ambigua o rechazada.
- [ ] Registrar falsos positivos, omisiones y clases deshabilitadas.
- [ ] Habilitar voz/grafo solo despues de inventario revisado y aceptacion humana.
- [ ] Ante cualquier fallo, volver a `HARDWARE_SAFE_LAB` read-only.

## Cierre de sesion

- [ ] Resultado final registrado como `PENDIENTE`, `RECHAZADO` o `ACEPTADO`.
- [ ] Evidencia privada enlazada desde el expediente de sesion, sin datos
  personales ni capturas reales en docs publicos.
- [ ] Documento publico actualizado solo con estado verificable: simulado/offline
  validado frente a robot real pendiente o aceptado con evidencia fisica.
