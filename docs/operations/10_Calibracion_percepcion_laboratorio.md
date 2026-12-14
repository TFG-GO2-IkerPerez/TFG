# Calibracion de percepcion en laboratorio

Procedimiento operativo para preparar y aceptar la percepcion real del Go2 de
forma fail-closed. Se ejecuta con supervisor presencial y evidencia trazable. El
orden es estricto: si una fase falla, no se avanza a la siguiente.

La arquitectura y sus invariantes se definen en
[06_Percepcion_sim_to_real.md](../architecture/06_Percepcion_sim_to_real.md).

> Estado actual: este documento es un plan de validacion. No constituye evidencia
> de que el dataset, los modelos, la calibracion o el robot hayan sido validados
> fisicamente.

## 1. Resultado esperado

Al finalizar una sesion aceptada deben existir:

- dataset propio auditado con splits `train`, `val` y `test` trazables;
- informe de `YOLO26n` con metricas por clase y benchmark del host;
- justificacion comparativa si se propone `YOLO26s`;
- calibracion RGB/RGB-depth de la camara externa primaria fija y evidencia
  independiente de salud del LiDAR local del Go2;
- rosbag e informe del inventario orbital; si se activa una recuperacion de
  cobertura, evidencia separada del giro supervisado;
- inventario revisado que diferencia detecciones 2D de observaciones 3D;
- decision firmada de mantener bloqueado o habilitar voz/grafo;
- decision independiente sobre cualquier promocion a navegacion real.

## 2. Material y prerequisitos

- Go2 inmovilizado o en `HARDWARE_SAFE_LAB` durante las fases de solo lectura.
- Supervisor junto a la parada fisica y zona de ensayo despejada y marcada.
- Host Ubuntu con ROS 2, espacio para bags y reloj sincronizado.
- Camara externa fija de vision primaria, por defecto Intel RealSense D455, con
  RGB/depth y `CameraInfo` de la resolucion operativa.
- LiDAR a bordo del Go2 disponible para autoridad local de obstaculos/seguridad;
  no se usa para asociar cajas externas ni para localizar sus detecciones.
- Patron de calibracion y referencias de distancia medidas.
- Marcadores ArUco impresos y asociados a ids no ambiguos.
- Pesos locales de `YOLO26n` y su hash; sin descarga implicita en arranque.
- Entorno Python de percepcion congelado en `perception-env-lock.json` y
  `perception-python.lock.txt`; sin upgrades implicitos durante una prueba.
- Commit, configuracion y firmware anotados antes de capturar evidencia.

No habilitar movimiento por voz, objetivos de objeto ni ejecucion del grafo para
realizar esta calibracion.

## 3. Expediente de sesion

Crear un directorio de evidencia fuera de la documentacion publica y registrar:

```text
session_id:
fecha_hora_utc:
operadores:
git_commit:
host_cpu_gpu:
version_ros:
robot_firmware:
camera_primary_role: external_fixed_orbital
camera_primary_topics:
camera_primary_calibration_sha256:
camera_primary_calibration_captured_at:
camera_primary_calibration_max_age_seconds:
resolucion_fps:
modelo_y_hash:
dataset_version_y_hash:
config_percepcion_hash:
perfil_hardware:
resultado_final: PENDIENTE | RECHAZADO | ACEPTADO
```

Guardar comandos, salidas, calibraciones, metricas, capturas y rosbag bajo ese
`session_id`. La identidad hardware detallada y cualquier numero de serie quedan
solo en el expediente privado; no se copian a este repositorio ni a informes
publicos. No versionar credenciales ni imagenes con datos personales.

## 4. Fase 0 - Bloqueo y preflight

1. Confirmar que el perfil activo no permite navegacion ni movimiento autonomo.
2. Verificar parada fisica, parada software y supervisor presencial.
3. Confirmar que el backend real es YOLO26 y que no se usa `mock` en hardware.
4. Confirmar que el modelo configurado es `yolo26n`.
5. Verificar que los pesos existen localmente y registrar su SHA-256.
6. Revisar los topics de la camara externa primaria. Los defaults D455 son:

```text
/tfg/orbital/color/image_raw
/tfg/orbital/aligned_depth_to_color/image_raw
/tfg/orbital/color/camera_info
```

El relay `/frontvideostream -> /go2/front_camera/image_raw` es solo diagnostico
opt-in. `/scan` o el LiDAR equivalente permanecen en el circuito local de
obstaculos/seguridad y no se usan para asociar bbox externas. Si el hardware
publica otros nombres, anotarlos en el expediente privado y ajustar las variables
`TFG_PRIMARY_CAMERA_*` antes de seguir. No publicar a topics de control durante
este preflight.

Comprobaciones ROS 2 orientativas:

```bash
ros2 topic list
ros2 topic hz /tfg/orbital/color/image_raw
ros2 topic hz /tfg/orbital/aligned_depth_to_color/image_raw
ros2 topic echo --once /tfg/orbital/color/camera_info
ros2 topic hz /scan
ros2 topic echo --once /scan
```

**Gate 0:** modelo, sensores y parada disponibles; movimiento y voz operativa
siguen bloqueados.

## 5. Fase 1 - Dataset y etiquetado

### 5.1 Captura

Capturar muestras propias de `person`, `bottle`, `cup`, `backpack`, `chair`,
`ball`, `box`, `button` y `cone`. `bag` se normaliza a `backpack`; no se crea
una clase duplicada. `cup` cubre tazas/vasos cotidianos cuando el dataset lo
declare asi, y `person` se recoge solo con consentimiento y minimizacion de
fondo. Incluir:

- diferentes instancias, poses, fondos, distancias y escalas;
- cambios de iluminacion y exposicion representativos;
- oclusion, truncado y desenfoque razonables;
- distractores y frames negativos sin clases objetivo;
- sesiones separadas para evitar que una rafaga domine el dataset.

Captura read-only recomendada:

```bash
# Desde topico ROS sensor_msgs/msg/Image; no publica movimiento ni servicios.
./scripts/capture_yolo26_lab_dataset.sh \
  --session-config config/perception/templates/capture_session.yaml \
  --output /ruta/capturas/yolo26-lab-run01

# Captura de persona solo con consentimiento explicito de la misma sesion.
./scripts/capture_yolo26_lab_dataset.sh \
  --session-config /ruta/capture_session_person.yaml \
  --person-consent /ruta/person_consent.yaml \
  --output /ruta/capturas/yolo26-person-run01
```

La salida incluye `capture_manifest.json` con hashes de frames y prueba de que el
acceso ROS fue `subscribe_only`. Las imagenes capturadas no se versionan en Git.

### 5.2 Revision de etiquetas

1. Etiquetar cajas con la taxonomia congelada.
2. Revisar ids, cajas vacias, objetos omitidos y casos ambiguos.
3. Hacer una segunda revision independiente de una muestra de cada clase.
4. Mantener color como atributo o metadato, no como duplicacion de clase.
5. Registrar toda exclusion y correccion en el manifiesto de revision.

El importador solo admite etiquetas explicitamente revisadas; no abre interfaz,
no autogenera cajas, no carga YOLO, no usa red y no inicia entrenamiento. Para
cada frame de `capture_manifest.json`, crear exactamente una decision en
`review_manifest.json`, con `reviewed: true`, `decision: include|exclude` y un
`group_id` de sesion/secuencia/instancia. Una decision `include` debe enlazar un
fichero YOLO local bajo `labels/`; una `exclude` declara `label: null`. La
plantilla versionada es
[`review_manifest.json`](../../config/perception/templates/review_manifest.json).

El `capture_manifest_sha256` de esa revision debe ser el SHA-256 del manifiesto
de captura exacto. Esto impide reutilizar etiquetas con otra captura. No incluir
frames duplicados: el importador los rechaza antes de crear el dataset.

### 5.3 Splits

Separar `train`, `val` y `test` por sesion, secuencia e instancia fisica. El test
queda congelado antes de ajustar hiperparametros. No mover ejemplos del test para
mejorar una metrica.

El paso local que materializa los splits conserva cada `group_id` completo en un
solo split. Ordena los grupos con la semilla congelada del pipeline, exige al
menos tres grupos y crea los tres splits sin fuga por grupo ni por contenido de
imagen. La salida es un dataset YOLO local intermedio con `data.yaml` y un
`reviewed_import_manifest.json` hasheado:

```bash
# Tras etiquetar y revisar manualmente /ruta/revision/review_manifest.json.
./scripts/import_yolo26_reviewed_annotations.sh \
  --config config/perception/yolo26_lab_dataset.yaml \
  --capture-dir /ruta/capturas/yolo26-lab-run01 \
  --reviewed-labels /ruta/revision \
  --output /ruta/datasets/yolo26-reviewed-source

# La preparacion existente recibe el data.yaml local generado por el importador.
python3 tools/prepare_yolo26_lab_dataset.py \
  --config config/perception/yolo26_lab_dataset.yaml \
  --source-yaml /ruta/datasets/yolo26-reviewed-source/data.yaml \
  --output /ruta/datasets/yolo26-prepared
```

Conservar `capture_manifest.json`, `review_manifest.json` y
`reviewed_import_manifest.json` junto a la evidencia local. Sus hashes enlazan
captura, decision humana, asignacion de split y payload fuente. Las imagenes y
las etiquetas revisadas siguen fuera de Git.

Ejecutar la auditoria:

```bash
python3 tools/perception_dataset_audit.py \
  --dataset /ruta/al/dataset \
  --format both \
  --out /ruta/a/evidencia/dataset_audit
```

**Gate 1:** cero imagenes sin etiqueta, cero ids invalidos, decisiones revisadas
para todos los frames y cero fugas entre splits. Las etiquetas huerfanas se
investigan y se eliminan o justifican.

## 6. Fase 2 - Entrenamiento y metricas

1. Entrenar `YOLO26n` con `train` y usar exclusivamente `val` para seleccionar
   checkpoint, umbrales y configuracion.
2. Congelar pesos, configuracion y hash antes de abrir `test`.
3. Evaluar una vez sobre `test` y generar, por clase:
   - soporte, TP, FP y FN;
   - precision, recall y F1;
   - AP50 y AP50-95;
   - principales confusiones y ejemplos de error.
4. Generar matriz de confusion y curvas precision-recall.
5. Separar resultados por distancia, iluminacion y oclusion cuando el soporte lo
   permita.

No aprobar el detector por una media global. Cada clase debe cumplir el umbral
predefinido para su uso. Si una clase falla, se deshabilita esa clase o se vuelve
a captura/etiquetado; no se oculta el fallo agregando mas clases faciles.

**Gate 2:** informe reproducible de `YOLO26n` y decision por clase documentada.

### Bundle de despliegue verificable

Despues de superar el Gate 2 se exporta el mismo hash de pesos, no un checkpoint
distinto:

```bash
./scripts/export_yolo26_perception.sh \
  /ruta/runs/model/weights/best.pt \
  /ruta/evaluation.json \
  /ruta/acceptance.json \
  /ruta/deployment onnx

python3 tools/export_yolo26_lab.py verify \
  --manifest /ruta/deployment/deployment_manifest.json \
  --weights /ruta/deployment/yolo26_lab.onnx
```

ONNX es obligatorio por portabilidad. `engine` se genera solo en el host CUDA/
TensorRT definitivo porque no es portable entre todas las combinaciones de GPU,
driver y version TensorRT. El runtime real con movimiento verifica nombre y hash
antes de arrancar.

**Gate 2B:** `deployment_manifest.json` aceptado y hash del artefacto de runtime
verificado. Sin este gate solo se permite observacion read-only en
`HARDWARE_SAFE_LAB`.

## 7. Fase 3 - Benchmark del modelo en el host

Ejecutar inferencia sobre el mismo lote representativo para cada candidato y
registrar:

- latencia media, p50 y p95 por frame;
- FPS sostenido y frames descartados;
- memoria pico y carga CPU/GPU;
- temperatura o throttling durante una ejecucion prolongada;
- impacto sobre TF, depth, Nav2 y el resto de nodos concurrentes;
- metricas por clase sobre el mismo test congelado.

[`tools/benchmark_perception_backend.py`](../../tools/benchmark_perception_backend.py)
define el schema de latencia/FPS y hoy permite validar offline el backend `mock`.
La comparacion real de pesos debe ejecutarse en el host de laboratorio y conservar
un informe equivalente; no asumir que el benchmark mock mide el hardware.

### Regla de YOLO26s

`YOLO26s` no se despliega por intuicion ni por una mejor media aislada. Solo se
acepta si, frente a `YOLO26n`, mejora las clases objetivo y mantiene todos los
presupuestos aprobados de latencia p95, FPS, memoria y estabilidad termica. La
comparacion usa exactamente sensor, resolucion, lote y procesos concurrentes
iguales.

**Gate 3:** `YOLO26n` permanece obligatorio salvo informe comparativo aprobado.

## 8. Fase 4 - Calibracion RGB-depth

1. Fijar la D455 externa orbital; cualquier movimiento de camara, soporte o
   escena de referencia invalida la calibracion.
2. Calibrar intrinsecos RGB para la resolucion de operacion.
3. Verificar que `CameraInfo` corresponde a esa resolucion y no a otra.
4. Calibrar depth y su transformacion respecto a RGB.
5. Comprobar alineacion en centro, bordes y diferentes distancias con un objeto
   de geometria conocida.
6. Medir error de distancia y dispersion; registrar el metodo y los umbrales
   fijados antes de la prueba.
7. Activar `depth_aligned_to_color=true` solo tras demostrar registro pixel a
   pixel. En caso contrario, usar la transformacion explicita o dejar el pipeline
   en salida 2D.
8. Repetir con iluminacion y superficies representativas; documentar zonas donde
   depth no sea fiable.
9. Guardar el artefacto de calibracion fuera de Git y registrar su SHA-256,
   instante de captura UTC y limite de frescura. El lanzador exige
   `TFG_PRIMARY_CAMERA_CALIBRATION_VALIDATED=1`,
   `TFG_PRIMARY_CAMERA_CALIBRATION_PATH`,
   `TFG_PRIMARY_CAMERA_CALIBRATION_SHA256` y
   `TFG_PRIMARY_CAMERA_CALIBRATION_CAPTURED_AT`; cualquier dato ausente,
   caduco o cuyo hash no coincida bloquea el arranque.

El ajuste rigido se prepara offline con el entrypoint versionado:

```bash
.venv/bin/python tools/prepare_orbital_map_calibration.py \
  /ruta/privada/orbital-map-correspondences.json \
  --output-manifest /ruta/privada/orbital-calibration.json \
  --report /ruta/privada/orbital-calibration-report.json \
  --dry-run
```

Consume correspondencias 3D camara-mapa, no escala la escena y rechaza
reflexiones, nubes coplanares o mal condicionadas, outliers y errores superiores
a los umbrales. La aceptacion exige seis puntos a alturas variadas y el SHA-256
exacto de la entrada mediante `--accept --expect-input-sha256 HASH`. Incluso un
manifiesto aceptado declara `movement_authority: none`: no publica TF ni
desbloquea movimiento por si mismo. El procedimiento operativo completo esta en
[`13_Go2_mini_demo_orbital_voice_runbook.md`](13_Go2_mini_demo_orbital_voice_runbook.md).

**Gate 4:** intrinsecos validos, depth vigente y error dentro del umbral acordado.
Si falla, no se publican poses navegables.

## 9. Fase 5 - LiDAR local, extrinsecos y TF

1. Identificar los frames reales de la D455, LiDAR, `base_link`, `odom` y
   `map`; no asumir nombres por defecto.
2. Medir y registrar los extrinsecos necesarios para trazabilidad y revisar que
   no haya TF inventados.
3. Verificar continuidad y timestamps de `map -> odom -> base_link`.
4. Verificar TF desde `map` o `base_link` hacia camara y LiDAR:

```bash
ros2 run tf2_ros tf2_echo map base_link
ros2 run tf2_ros tf2_echo map <camera_frame>
ros2 run tf2_ros tf2_echo base_link <lidar_frame>
```

5. Colocar referencias medidas y comprobar por separado que la D455 mantiene
   profundidad coherente y que el LiDAR local informa obstaculos/frescura.
6. Revisar que no haya ejes invertidos, saltos, extrapolaciones ni TF obsoletos.
7. Registrar limites de error y freshness para cada subsistema.
8. No habilitar ni configurar fusion de bbox de la camara externa con LaserScan
   del Go2. Esta asociacion esta prohibida aunque existan extrinsecos y clocks
   aparentemente coherentes; el LiDAR conserva su autoridad local de seguridad.

**Gate 5:** TF estable, calibracion externa vigente y LiDAR local sano dentro de
sus umbrales. Cualquier duda mantiene `motion_target_ready=false`.

## 10. Fase 6 - ArUco y zonas complementarias

1. Asignar ids unicos a zonas fijas: segura, inspeccion, carga o calibracion.
2. Fijar cada marcador a una superficie estable y medir su pose y orientacion.
3. Asociar el id a una geometria de zona y geofence, no solo a un nombre.
4. Verificar deteccion a distancias y angulos previstos.
5. Comparar pose ArUco con TF/mapa y registrar el error.
6. Probar perdida, oclusion e id desconocido: deben degradar a observacion, nunca
   crear un destino automatico.

ArUco no sustituye YOLO26 para objetos cotidianos ni depth/LiDAR para distancia y
obstaculos. Un marcador detectado solo en 2D es no navegable.

**Gate 6:** zonas identificadas y medidas, sin habilitar aun navegacion.

## 11. Fase 7 - Validacion 2D y 3D en read-only

Para cada clase inicial, comprobar:

1. Con RGB valido y depth/TF ausente, la salida contiene clase, confianza y
   `bbox`, pero no `x_m`, `y_m` ni `approach_goal`.
2. Con RGB-depth y TF de la camara externa validados, la salida 3D incluye frame,
   distancia, pose, fuente y freshness.
3. Una confianza insuficiente, frame viejo, FPS bajo, TF roto o depth invalido
   degrada readiness y bloquea el objetivo.
4. Dos objetos de igual clase/color permanecen ambiguos y fuerzan aclaracion.
5. Un objeto desaparecido o un track obsoleto no se reutiliza para navegar.

**Gate 7:** 2D siempre no navegable; 3D solo candidato cuando readiness es
`READY`. Todavia no se habilita movimiento.

## 12. Fase 8 - Inventario orbital y recuperacion de cobertura

La ruta normal usa primero la D455 orbital fija y no exige girar la base. Antes
de habilitar acciones dirigidas a objetos se acepta un inventario orbital util,
fresco y respaldado por health y calibracion vigentes. Parada, emergencia,
estado, diagnostico y actualizacion del inventario permanecen disponibles aunque
este gate todavia no haya pasado.

1. Iniciar rosbag con RGB/depth/`CameraInfo` de la D455, TF, inventario, health
   y telemetria LiDAR local como evidencia separada.
2. Verificar calibracion orbital, continuidad de RGB-depth, TF, FPS, freshness y
   health sin ordenar movimiento de la base.
3. Solicitar una actualizacion del inventario orbital y confirmar que su fuente,
   timestamp y detecciones corresponden a la sesion actual.
4. Revisar cobertura espacial, huecos de frames y zonas no observadas.
5. Congelar el inventario de la sesion y clasificar cada elemento como:
   - 2D no navegable;
   - 3D localizado pendiente;
   - 3D validado candidato;
   - ambiguo o rechazado.
6. Comparar objetos esperados con detectados y documentar omisiones y falsos
   positivos por clase.
7. Revisar manualmente zonas ArUco, obstaculos y limites del area.
8. Registrar la revision desde el Centro de Control o, de forma equivalente,
   mediante `POST /api/perception/scan-review` con cobertura completa y
   aceptacion del operador.
9. Firmar el resultado del gate.

Si la actualizacion orbital no aporta cobertura espacial suficiente, se puede
activar de forma explicita la recuperacion `in_place_360`. Requiere supervisor,
zona libre y velocidad aprobada; solo gira sobre la base y no habilita
traslacion. Sus observaciones auxiliares y el LiDAR local pueden completar
cobertura o diagnosticar oclusiones, pero no fusionan cajas de la camara externa
con `LaserScan`, no inventan altura y no sustituyen la calibracion RGB-depth
orbital. Al terminar se vuelve a evaluar el inventario antes de permitir una
accion dirigida a objetos.

Tras reinicio, cambio de sensor o montaje, TF invalido, degradacion sostenida o
cambio relevante del entorno, actualizar y revisar primero el inventario
orbital. Ejecutar el giro de recuperacion solo si esa revision demuestra una
carencia de cobertura que pueda resolver el sensor a bordo.

**Gate 8:** sin inventario orbital util, fresco y aceptado, las acciones dirigidas
a objetos siguen bloqueadas. Si fue necesaria una recuperacion, su evidencia
tambien debe estar aceptada. La voz de estado y aclaracion, parada, emergencia,
diagnostico y actualizacion perceptiva permanecen disponibles.

## 13. Fase 9 - Habilitacion progresiva

### Voz y grafo

Despues del Gate 8 pueden habilitarse por voz/grafo las acciones dirigidas a
objetos, primero sin movimiento. Verificar que:

- el usuario ve si el objeto es 2D, 3D, ambiguo o stale;
- una orden ambigua solicita aclaracion;
- toda accion con riesgo exige confirmacion;
- parada y emergencia siempre preemptan;
- la percepcion propone objetos, pero no publica control.

### Objetivos navegables

Una observacion 3D validada solo se promociona a objetivo cuando tambien existen:

- mapa y localizacion reales estables;
- geofence medida y costmaps vigentes;
- interlock de obstaculos y odometria fresca;
- `approach_goal` con distancia de seguridad;
- confirmacion humana y `SafetySupervisor` aprobado;
- rosbag activo y criterios de aborto ensayados.

La promocion se hace primero en `HARDWARE_MICRO_LAB` y solo despues, con mapa
validado, en `HARDWARE_MAPPED_LAB`. No usar este documento como prueba de que esa
promocion ya se realizo.

## 14. Criterios de aborto

Abortar, detener y volver a modo read-only ante cualquiera de estos casos:

- parada o supervisor no disponibles;
- backend `mock` o pesos no identificados en hardware;
- TF ausente, inestable, con saltos o timestamps incoherentes;
- RGB-depth desalineados o distancia fuera del umbral acordado;
- una deteccion 2D publica coordenadas o `approach_goal`;
- readiness degradado acepta un objetivo de movimiento;
- perdida sostenida de FPS, frames stale o throttling no previsto;
- inventario orbital ausente, caduco o no revisado;
- recuperacion de cobertura requerida pero incompleta o no aceptada;
- una clase no cumple sus metricas minimas predefinidas;
- ArUco desconocido crea una zona o destino automaticamente;
- cualquier accion de percepcion evita confirmacion o `SafetySupervisor`.

## 15. Checklist de laboratorio

### Preparacion

- [ ] Supervisor presencial y parada fisica accesible.
- [ ] Perfil seguro sin navegacion ni voz operativa.
- [ ] Zona delimitada, despejada y medida.
- [ ] Commit, firmware, host y sensores registrados.
- [ ] Rosbag y espacio en disco preparados.
- [ ] Pesos locales `YOLO26n` y SHA-256 registrados.
- [ ] Backend `mock` rechazado para `HARDWARE_*`.

### Dataset y modelo

- [ ] Nueve clases iniciales presentes; `bag` normalizado a `backpack`.
- [ ] `person` capturado con consentimiento y sin terceros no necesarios.
- [ ] `cup` separado de `bottle` y etiquetado de forma consistente.
- [ ] Negativos, distractores, oclusiones e iluminaciones cubiertos.
- [ ] Etiquetas revisadas y taxonomia congelada.
- [ ] `train`, `val` y `test` separados por sesion/instancia.
- [ ] Auditoria sin imagenes sin etiqueta, ids invalidos ni fugas.
- [ ] Metricas de `YOLO26n` publicadas por clase.
- [ ] `YOLO26s` ausente o respaldado por benchmark comparativo aprobado.

### Calibracion

- [ ] Intrinsecos RGB corresponden a la resolucion real.
- [ ] Registro RGB-depth comprobado en centro, bordes y varias distancias.
- [ ] Extrinsecos camara/LiDAR/base medidos y versionados.
- [ ] Cadena `map -> odom -> base_link` estable.
- [ ] TF de camara y LiDAR sin saltos ni stale data.
- [ ] Error metrico dentro de umbrales definidos antes de la prueba.
- [ ] ArUco asociados a zonas medidas, no a destinos 2D directos.

### Seguridad perceptiva

- [ ] Salida 2D sin `x_m`, `y_m` ni `approach_goal`.
- [ ] Salida 3D incluye fuente, frame, distancia y freshness.
- [ ] Degradacion de sensor o TF bloquea `motion_target_ready`.
- [ ] Ambiguedad exige aclaracion.
- [ ] Percepcion no publica comandos de movimiento.
- [ ] Mapa, geofence, costmaps e interlocks siguen siendo autoridad.

### Inventario y cierre

- [ ] Rosbag activo antes de actualizar y revisar el inventario orbital.
- [ ] Cobertura orbital suficiente, freshness y health aceptados.
- [ ] Inventario revisado objeto a objeto.
- [ ] Falsos positivos y omisiones registrados por clase.
- [ ] Si se requirio `in_place_360`, giro supervisado sin traslacion y evidencia
      de recuperacion aceptada.
- [ ] Gate de inventario firmado antes de acciones dirigidas a objetos.
- [ ] Decision final registrada: `PENDIENTE`, `RECHAZADO` o `ACEPTADO`.
- [ ] No se afirma validacion fisica sin evidencia adjunta de la sesion.
