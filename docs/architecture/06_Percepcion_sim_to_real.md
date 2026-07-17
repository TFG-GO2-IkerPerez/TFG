# Percepcion sim-to-real

Este documento define la arquitectura de percepcion para trasladar el escenario
`lab_discovery` desde simulacion al laboratorio real sin convertir una deteccion
visual en una orden de movimiento. El contrato publico sigue siendo el inventario
`tfg.perception.inventory.v1` publicado en `/tfg/perception/detections`.

La regla central es fail-closed:

> Una deteccion 2D sirve para informar. Solo una observacion 3D validada puede
> convertirse en candidato navegable, y aun debe superar los gates de navegacion,
> geofence, obstaculos, confirmacion y seguridad del robot.

Esta arquitectura complementa las interfaces descritas en
[05_public_interfaces.md](05_public_interfaces.md) y las capas de seguridad de
[06_real_movement_safety.md](06_real_movement_safety.md) y
[07_real_safety_phases.md](07_real_safety_phases.md).

## 1. Alcance y estado

El repositorio dispone de un contrato comun para inventarios simulados y reales,
un backend `mock`, un bridge YOLO26, localizacion RGB-depth-TF, readiness y
auditorias offline. Esto permite desarrollar y comprobar contratos sin robot.

Quedan pendientes de validacion presencial:

- captura y etiquetado del dataset propio del laboratorio;
- entrenamiento y evaluacion de los pesos finales;
- benchmark de `YOLO26n` y, en su caso, `YOLO26s` en el host de despliegue;
- calibracion RGB-depth y extrinsecos LiDAR/camara/base;
- verificacion de TF, latencias, distancias y cobertura orbital; un barrido 360
  queda reservado para recuperar cobertura o validacion perdida;
- habilitacion progresiva de voz, grafo y navegacion con el Go2 real.

Este documento no afirma que esos pasos hayan sido superados fisicamente.

## 2. Fuentes equivalentes en simulacion y hardware

| Etapa | `SIMULATION` | `HARDWARE_*` |
|---|---|---|
| Imagen/objetos | verdad semantica controlada de `lab_discovery` | RGB del sensor real |
| Deteccion | inventario determinista por semilla | YOLO26 con pesos locales propios |
| Distancia | coordenadas conocidas del mundo | depth registrado o fusion LiDAR |
| Referencia | pose simulada en `map` | `CameraInfo` + TF validos |
| Zonas | catalogo semantico del escenario | mapa medido y ArUco complementario |
| Salida | `tfg.perception.inventory.v1` | `tfg.perception.inventory.v1` |

La simulacion valida el flujo HRI y el schema, pero no demuestra precision,
latencia, calibracion ni seguridad fisica del pipeline real.

El contrato puede auditarse de forma offline con
[`scripts/audit_perception_inventory_contract.sh`](../../scripts/audit_perception_inventory_contract.sh).
Ese gate normaliza el inventario como lo hace `voice_gateway`, comprueba schema,
clases minimas, affordances por clase, restricciones de contacto y estado de
cobertura. En `--mode hardware` exige detecciones 3D validadas y localizadas;
una deteccion 2D no abre acciones de navegacion ni manipulacion.

## 3. Detector obligatorio en hardware

Todo perfil `HARDWARE_*` que use percepcion debe arrancar con backend YOLO26 y
pesos locales. El backend `mock` queda limitado a simulacion y tests.

### Modelo base

- `YOLO26n` es el modelo obligatorio y la referencia de despliegue.
- Los pesos no se descargan durante el arranque. Deben estar provisionados en el
  host, versionados externamente y registrados mediante hash.
- La configuracion canonica parte de
  [`config/perception/yolo26.yaml`](../../config/perception/yolo26.yaml).
- Un fallo de carga, pesos ausentes o backend no preparado mantiene la percepcion
  en `UNAVAILABLE` y no habilita objetivos de movimiento.

### Condicion para usar YOLO26s

`YOLO26s` solo puede proponerse despues de compararlo con `YOLO26n` en el mismo
host, sensor, resolucion, dataset de test y condiciones termicas. El informe debe
incluir como minimo:

- precision, recall, F1, AP50 y AP50-95 por clase;
- matriz de confusion, falsos positivos y falsos negativos por clase;
- latencia media, p50 y p95 por frame;
- FPS sostenido, memoria pico y estabilidad durante una ejecucion prolongada;
- impacto de la carga sobre el resto del stack ROS 2.

El cambio a `YOLO26s` se rechaza si incumple cualquier presupuesto acordado de
latencia, FPS, memoria o temperatura, o si la mejora por clase no justifica el
coste. Sin informe reproducible y aprobado, se conserva `YOLO26n`.

## 4. Taxonomia inicial

El primer modelo propio usa un vocabulario cerrado y cotidiano:

| Clase canonica | Alias HRI permitido | Uso inicial |
|---|---|---|
| `ball` | pelota | detectar, inspeccionar y aproximar con gates |
| `bottle` | botella | detectar e inspeccionar |
| `cup` | taza, vaso | detectar, inspeccionar y manipular solo con D1 validado |
| `box` | caja | detectar e inspeccionar |
| `button` | boton | detectar; cualquier contacto sigue gated |
| `cone` | cono | referencia visual e inspeccion |
| `backpack` | `bag`, mochila | detectar e inspeccionar; manipulacion no asumida |
| `chair` | silla | detectar como objeto fijo o semimovil |
| `person` | persona, humano, usuario | interaccion social y reporte; sin aproximacion/contacto automatico |

`backpack` es la etiqueta canonica del dataset. `bag` es solo un alias de dialogo,
no una segunda clase, para evitar dividir ejemplos equivalentes. El color se
mantiene como atributo separado y no crea clases como `ball_orange` salvo que un
experimento documentado demuestre que esa taxonomia es necesaria.

Las affordances son conservadoras. Reconocer una clase no certifica que un objeto
sea seguro para empujar, agarrar, pulsar o transportar.

`person` es una entidad perceptiva y conversacional: puede aparecer en
`lab_discovery` para probar consentimiento, preguntas y restricciones, pero no
publica `approach_goal` ni habilita navegacion hacia la persona. `cup` se trata
como fragil: puede inspeccionarse o sujetarse solo cuando D1/MoveIt esten
validados; empujarla queda bloqueado por defecto.

## 5. Dataset propio y trazable

El modelo de hardware debe entrenarse y evaluarse con un dataset propio que
represente el sensor, la altura, la optica y el laboratorio reales. Datos
publicos o sinteticos pueden ampliar entrenamiento, pero no sustituyen el test
propio congelado.

### Captura

El plan de captura debe cubrir para cada clase:

- varias instancias fisicas, fondos, distancias, orientaciones y escalas;
- iluminacion normal, baja, lateral y cambios razonables de exposicion;
- oclusion parcial, desenfoque de movimiento y objetos en bordes de imagen;
- imagenes negativas sin ninguna clase objetivo y distractores parecidos;
- secuencias desde posiciones diferentes, no solo frames consecutivos.

Cada sesion registra sensor, resolucion, fecha, escenario, condiciones de luz y
version del montaje. No se incluyen rostros, documentos u otros datos personales
innecesarios.

### Etiquetado

Las cajas delimitadoras deben seguir una guia comun: cubrir el objeto visible,
marcar de forma consistente oclusiones y truncados, y no inferir objetos que no
se distinguen. Una segunda revision resuelve etiquetas dudosas y registra los
cambios. Las clases y sus ids permanecen estables durante un experimento.

### Splits

El dataset se divide en `train`, `val` y `test` antes de entrenar:

- `train`: ajuste de pesos y augmentations;
- `val`: seleccion de hiperparametros, umbrales y checkpoint;
- `test`: evaluacion final una sola vez con configuracion congelada.

El split se hace por sesion, secuencia o instancia fisica, no repartiendo al azar
frames contiguos. Una misma imagen, rafaga o escena casi identica no puede cruzar
splits. Las proporciones, la semilla, el manifiesto y el hash del dataset quedan
registrados para reproducibilidad.

[`tools/perception_dataset_audit.py`](../../tools/perception_dataset_audit.py)
comprueba imagenes sin etiqueta, ids invalidos, duplicados y fugas por hash entre
`train`, `val` y `test`. Superar esa auditoria es un gate previo al entrenamiento.

### Informe de metricas

No se acepta solo una media global. El informe final contiene por cada una de las
nueve clases: soporte, TP, FP, FN, precision, recall, F1, AP50 y AP50-95. Tambien
incluye matriz de confusion, curvas precision-recall y resultados separados por
distancia, iluminacion y nivel de oclusion cuando haya muestras suficientes.

Los umbrales de aceptacion se fijan antes de abrir el test. Una clase por debajo
del minimo acordado bloquea su uso en hardware aunque el promedio global pase.
`tools/yolo26_acceptance_gate.py` aplica esta puerta por clase sobre el informe
emitido por `tools/evaluate_yolo26_lab.py`; el resultado aceptado debe quedar
registrado antes de habilitar esa clase en el robot real.

Un modelo aceptado se convierte en un bundle local con
[`tools/export_yolo26_lab.py`](../../tools/export_yolo26_lab.py). El bundle copia
los pesos aprobados, exporta ONNX como artefacto portable, permite TensorRT solo
en un host compatible y genera `deployment_manifest.json` con hashes SHA-256.
Los perfiles reales con capacidad de movimiento rechazan pesos que no coincidan
con ese manifiesto; `HARDWARE_SAFE_LAB` puede usarlos unicamente para observacion
y calibracion read-only, con advertencia explicita.

## 6. De deteccion 2D a localizacion 3D

El pipeline real sigue esta secuencia:

```text
RGB -> YOLO26 -> Detection2D
Detection2D + depth registrado + CameraInfo -> punto en camera_frame
punto + TF(camera_frame -> map) -> LocalizedObservation
LocalizedObservation + tracking -> inventario semantico
inventario + readiness + gates de seguridad -> candidato HRI
```

Una ruta alternativa puede fusionar LiDAR con RGB, pero debe producir la misma
evidencia geometrica y declarar su `source`.

### Calibraciones obligatorias

1. **Intrinsecos RGB:** matriz de camara y distorsion validas para la resolucion
   usada por YOLO26.
2. **Registro RGB-depth:** correspondencia pixel a pixel o transformacion
   documentada entre ambas imagenes. `depth_aligned_to_color=true` solo se activa
   si esa alineacion se ha comprobado.
3. **Extrinsecos LiDAR/camara/base:** transformaciones medidas, persistentes y
   asociadas al montaje fisico concreto.
4. **TF temporal y espacial:** cadena coherente `map -> odom -> base_link` y TF
   hacia `camera_frame` y `lidar_frame`, sin saltos ni datos obsoletos.
5. **Validacion metrica:** comparar posiciones y distancias estimadas con puntos
   de referencia medidos en varias zonas del campo de vision.

Si falta `CameraInfo`, depth/LiDAR valido o TF, la salida permanece 2D.

## 7. Invariante 2D/3D

| Estado | Datos publicados | Uso permitido |
|---|---|---|
| Deteccion 2D | clase, confianza, color y `bbox` | mostrar, contar, preguntar, fotografiar |
| 3D localizada pero degradada | pose y distancia con readiness distinto de `READY` | diagnostico; no navegar |
| 3D validada | pose, frame, distancia, `approach_goal`, confianza y fuente validas | candidato navegable sujeto a gates |

Una deteccion 2D es siempre **no navegable**: no contiene `x_m`, `y_m` ni
`approach_goal`. Una observacion 3D validada puede ser **navegable**, pero nunca
manda movimiento directamente. El grafo HRI propone; `SafetySupervisor`, Nav2,
costmaps, geofence, interlocks y confirmacion humana deciden si se ejecuta.

Perder freshness, TF, depth, FPS, confianza o localizacion invalida de nuevo el
objetivo. No se reutiliza silenciosamente una pose perceptiva obsoleta.

## 8. Camara orbital y recuperacion de cobertura

En hardware, una camara orbital externa, fija, calibrada y saludable es la
fuente visual primaria. La camara frontal del Go2 es auxiliar. La fusion espacial
(depth/TF y LiDAR cuando esten validados) y SafetySupervisor siguen siendo
locales; una imagen por si sola nunca autoriza movimiento.

No se ejecuta un barrido 360 por defecto. Solo se activa una recuperacion cuando
se pierde cobertura suficiente o falla la validacion de health, frescura,
calibracion, TF o localizacion. La recuperacion debe ser supervisada,
temporizada y fail-closed.

El barrido solo se considera completo cuando:

- la parada y la supervision estan disponibles durante toda la maniobra;
- se cubre el giro completo sin huecos de adquisicion declarados;
- el health de percepcion permanece vigente y se registra la tasa de frames;
- el inventario final contiene fuente, timestamp, confianza y estado 2D/3D;
- las ambiguedades se conservan para aclaracion, no se resuelven por proximidad
  de forma silenciosa;
- el operador revisa el inventario y acepta o rechaza la sesion.

Hasta completar este gate, solo permanecen disponibles parada, emergencia,
estado y operaciones de calibracion/observacion. Voz operativa, ejecucion del
grafo y acciones dirigidas a objetos siguen bloqueadas. Un reinicio, cambio de
montaje, TF invalido o degradacion del sensor obliga a repetir el barrido.

En escenarios simulados conocidos, el lanzamiento publica un inventario inicial
controlado por escenario/semilla. `lab_discovery` puede conservar exploracion
dinamica, pero no promete una coordenada Z real ni sustituye la inspeccion o
calibracion presencial del laboratorio.

## 9. ArUco para zonas, no como sustituto

Los marcadores ArUco complementan YOLO26 en elementos estables:

- identificar zona segura, inspeccion, carga o puntos de calibracion;
- comprobar extrinsecos y coherencia de pose;
- asociar un id estable a una zona medida manualmente;
- facilitar recuperacion o diagnostico cuando la deteccion de objetos sea ambigua.

Un ArUco visto en 2D no crea por si solo un destino navegable. La zona necesita
pose 3D, geometria, frame, geofence y validacion del mapa. YOLO26 sigue siendo el
detector de objetos cotidianos; depth/LiDAR aporta distancia y obstaculos; TF
ubica la observacion. Ninguna de estas fuentes reemplaza a las demas.

## 10. Flujo de promocion sim-to-real

Antes de capturar datos, la unidad persistente
`tfg-yolo26-runtime-validation.service` valida que el baseline fijado puede
ejecutarse en CPU y CUDA, mide latencia/VRAM y pasa los contratos de inventario
y fusion. Su estado `baseline_ready_awaiting_real_dataset` es un gate de
infraestructura, no un modelo aceptado: no sustituye ninguna fase de datos ni
habilita objetivos navegables.

1. Validar en `lab_discovery` el schema, las ambiguedades y el flujo HRI sin
   confundir verdad simulada con percepcion real.
2. Capturar, etiquetar, auditar y congelar el dataset propio.
3. Entrenar `YOLO26n`; publicar metricas globales y por clase sobre test.
4. Ejecutar benchmark reproducible de `YOLO26n` en el host objetivo.
5. Evaluar `YOLO26s` solo como candidato y conservarlo unicamente si supera los
   gates de precision y rendimiento definidos.
6. Exportar el modelo aceptado a un bundle firmado por hashes y verificar el
   artefacto exacto que cargara el runtime.
7. Reproducir bags o imagenes reales en modo read-only; validar inventario,
   freshness y ausencia de coordenadas en salidas solo 2D.
8. Calibrar RGB-depth/LiDAR-TF y validar errores metricos con referencias.
9. Arrancar `HARDWARE_SAFE_LAB`, validar la camara orbital fija y revisar el
   inventario sin movimiento autonomo.
10. Habilitar voz/grafo solo con cobertura validada; usar recuperacion activa
   unicamente si se pierde cobertura o validacion, y mantener acciones
   navegables bloqueadas hasta tener 3D, mapa, geofence y seguridad validados.
11. Promocionar de forma presencial y progresiva a micro-movimiento y, despues,
    a navegacion mapeada, conservando rosbag y criterios de aborto.

El procedimiento detallado y la evidencia requerida se describen en
[10_Calibracion_percepcion_laboratorio.md](../operations/10_Calibracion_percepcion_laboratorio.md).
