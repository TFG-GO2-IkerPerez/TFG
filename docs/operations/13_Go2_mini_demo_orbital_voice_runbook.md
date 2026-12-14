# Go2 Mini-Demo: Runbook Operativo

Este runbook prepara una primera demostracion controlada con voz y objetos del
laboratorio. Su finalidad es recoger evidencia real y separar tres niveles de
riesgo. No habilita el brazo real y no convierte una deteccion YOLO 2D en una
meta navegable.

## Alcance

- Percepcion primaria: Intel RealSense D455 orbital fija.
- Percepcion auxiliar: camara frontal del Go2, solo diagnostica.
- Objetos iniciales: botella verde, pelota naranja y pelota azul.
- Brazo real: deshabilitado. Las acciones de brazo pertenecen a simulacion.
- Autoridad: el modelo semantico propone; reglas, grafo, seguridad y runtime
  deciden. YOLO observa; no publica movimiento.

La tarjeta condensada para ejecutar la jornada, con orden temporal y criterios
de cierre separados, esta en
[14_GO2_sesion_presencial_mapa_voz_evidencias.md](14_GO2_sesion_presencial_mapa_voz_evidencias.md).

## Referencia Estatica Del Laboratorio - 2026-07-30

Este bloque fija la referencia reproducible de la sesion estatica del
2026-07-30. No constituye una calibracion aceptada ni habilita movimiento.

- Mantener la camara orbital en una posicion fisica fija, marcada y
  fotografiada. Registrar la altura del centro de la lente respecto al suelo y
  la orientacion de la camara. Tras capturar las referencias, no mover la
  camara; si se cambia de posicion o altura, iniciar una nueva referencia y
  repetir las capturas y mediciones.
- Usar como origen comun la esquina frontal izquierda de la zona azul,
  identificada en la imagen y en la anotacion del laboratorio. Tomar el eje X
  hacia el lado derecho de la zona y el eje Y hacia el fondo, manteniendo esta
  convencion en las capturas, el inventario y cualquier borrador geometrico.
- Documentar la zona azul como un rectangulo de `2.75 m x 2.00 m` en la
  orientacion observada el 2026-07-30. Esta medida es una referencia de
  laboratorio y no sustituye una geofence validada.
- Marcar la pose base del Go2 dentro de la zona con una X fisica o equivalente
  visible en la captura, y registrar `X`, `Y` y `yaw` respecto al origen comun.
  La pose de reposo L2+A se documenta solo como referencia estatica; no se
  modifica la postura para obtenerla.
- Registrar la botella verde con una altura de `0.30 m`. Las posiciones de la
  botella, pelotas y demas objetos deben conservar fecha, imagen de referencia
  y estado de observacion; no tratarlas como metas de movimiento por el mero
  hecho de aparecer en YOLO.
- Una homografia obtenida con estas referencias solo puede etiquetarse como
  `MAP_DRAFT`. Debe declarar `draft=true`, `localized=false`,
  `motion_ready=false` y `movement_authority=none` hasta disponer de
  correspondencias medidas, TF coherente, localizacion validada y geofence
  aceptada. Una caja 2D, una foto o una homografia no autorizan movimiento.
- En sesiones futuras solo se podra permitir el inicio desde una pose distinta
  de la marcada cuando exista evidencia vigente de localizacion, TF completo y
  geofence validada para esa sesion. Si falta cualquiera de esos tres
  elementos, mantener el inicio bloqueado y conservar la sesion como
  observacion o borrador de mapa.

### Registro Minimo De La Referencia

Conservar junto a las capturas privadas de la sesion: identificador de la
camara y del montaje sin exponer seriales, altura de lente, orientacion,
esquina de origen, dimensiones de la zona, pose `X/Y/yaw`, dimensiones de los
objetos conocidos, hashes de imagen y fecha/hora. No escribir IPs ni numeros de
serie en este runbook. Ningun registro de esta seccion debe marcar `PASS` por
inferencia: el estado debe reflejar la evidencia realmente capturada y
validada.

## Niveles Del Preflight

El preflight produce un unico informe no actuante y separa explicitamente tres
niveles. El resultado de un nivel nunca desbloquea el siguiente.

| Nivel | Evidencia registrada | Veredicto esperado en esta sesion |
|---|---|---|
| Observacion | DDS fijado a la interfaz, topicos/tipos/frame_id/cadencia D455, telemetria read-only y estado de calibracion/TF | `PASS` cuando el flujo de observacion es real y suficiente para captura 2D |
| Micromovimiento relativo | Atestacion presencial, parada vendor/fisica, zona segura, calibracion firmada de completion si existe | `BLOCKED` siempre: requiere una sesion de activacion distinta y autorizada |
| Navegacion a objeto | Despliegue YOLO accepted, D455 RGB-D calibrada, TF, mapa, localizacion y geofence | `BLOCKED` siempre: no se habilita offline ni desde este comando |

`PASS` en observacion significa exclusivamente que se puede observar y grabar.
No significa que una caja YOLO sea una meta ni que el Go2 pueda moverse.

## Regla De Parada

`./scripts/tfg_emergency_stop.sh` aborta procesos del host. No es una parada
fisica del Go2. Antes de cualquier micro-movimiento, el supervisor debe
identificar y comprobar presencialmente la parada vendor/fisica conforme a
`config/lab/go2_physical_stop_protocol.json`.

No registrar un PASS presencial sin haberlo realizado. No inferir topics o APIs
de control Unitree a partir de nombres observados.

Las opciones `--attest-*` del preflight solo guardan una declaracion identificada
del operador en el informe. No son una comprobacion automatica y no cambian los
veredictos de micromovimiento o navegacion.

## Fase A: Preparacion Sin Robot

Ejecutar en el repositorio canonico:

```bash
cd /home/tfgold/TFG/TFG
./scripts/go2_lab_micro_demo_preflight.py --dry-run --session go2-demo-preflight
```

El resultado queda bajo `var/go2_lab_safe/micro_demo/` y es privado. Debe
mostrar `activation_effect: none`, `relative_micro_movement: BLOCKED` y
`object_navigation: BLOCKED`.

Revisar antes de salir:

- El checklist de parada fisica esta disponible: `./scripts/prepare_go2_physical_stop_protocol.sh`.
- La zona inicial esta marcada conforme a `config/lab/go2_lab_micro_area.yaml`.
- Se reservan al menos 5 GiB para bags y capturas.
- No hay bridge de comandos Go2 activo.
- La sesion no contiene brazo real, rutas largas ni navegacion a objetos.

Con una simulacion ya iniciada y al menos un objeto visible en la camara
orbital, cerrar tambien la evidencia viva del observador YOLO:

```bash
cd /home/tfgold/TFG/TFG
./scripts/validate_sim_yolo_observer.sh
```

El entrypoint reutiliza exclusivamente el dominio aislado de la simulacion
activa, exige RGB orbital, inventario, health, imagen anotada y al menos una
deteccion correlacionada. Deja snapshot e informe junto a los logs de
`var/voice_nav2_demo/latest/`. No publica ROS y no convierte una caja 2D en una
pose.

Preparar tambien un bundle privado para la siguiente sesion. No inicia ROS, no
abre bridges, no cambia la red y no necesita que el robot este conectado:

```bash
cd /home/tfgold/TFG/TFG
export GO2_SESSION_ID="go2-readonly-$(date -u +%Y%m%dT%H%M%SZ)"
./scripts/go2_lab_session_bundle.py --session "$GO2_SESSION_ID" --plan
```

El bundle inspecciona solo el estado local de los enlaces Linux. Selecciona una
interfaz automaticamente **solo** cuando existe una unica Ethernet cableada
activa. No presupone `eno1`, `enp2s0` ni una variable de entorno antigua. Si
hay cero o varias candidatas, deja las fases ROS como `BLOCKED`; revisar la
salida de `ip -br link` y repetir con `--interface IFACE` una vez identificado
el cable del Go2.

El mismo bundle enlaza automaticamente los pesos YOLOE locales preparados con
su informe de calidad mediante tamaño y SHA-256. Si falta cualquiera de los dos
o no coinciden, el preflight queda bloqueado antes de abrir ROS. Este enlace
acredita un observador 2D; mantiene `movement_authority: none`.

## Fase B: Observacion Read-Only Con Robot Quieto

Con Ethernet conectado, robot en reposo y supervisor presente, cargar el
entorno de laboratorio ya revisado. Antes de ejecutar, comprobar manualmente
que no hay ninguna terminal con un bridge de comandos y que la zona de la
prueba esta libre. No fijar una interfaz por memoria de una sesion anterior.

Primero inspeccionar el plan resuelto. Este comando no inicia ROS:

```bash
cd /home/tfgold/TFG/TFG
./scripts/go2_lab_session_bundle.py --session "$GO2_SESSION_ID" --resume --plan
```

Si muestra `interface=<nombre> source=auto_detected` o `environment_active`,
confirmar visualmente que el nombre corresponde al cable conectado. La
autodeteccion es una sugerencia: incluso con una sola candidata, el bundle no
ejecuta el preflight hasta que se confirme mediante `--interface`. Si muestra
`unresolved` o `ambiguous`, elegir la interfaz despues de revisar:

```bash
ip -br link
./scripts/go2_lab_session_bundle.py \
  --session "$GO2_SESSION_ID" \
  --resume \
  --interface "IFACE_VERIFICADA" \
  --plan
```

Solo con una interfaz resuelta, ejecutar una vez el preflight no actuante. El
dominio se mantiene en `0` salvo que una comprobacion read-only haya observado
otro valor real:

```bash
export ROS_DOMAIN_ID="0"
./scripts/go2_lab_session_bundle.py \
  --session "$GO2_SESSION_ID" \
  --resume \
  --interface "IFACE_VERIFICADA" \
  --run-preflight
```

Esta llamada solo consulta red, ROS y sensores. Genera una configuracion
CycloneDDS privada de la sesion, fija `RMW_IMPLEMENTATION=rmw_cyclonedds_cpp`,
desactiva el daemon global de `ros2`, y registra: interfaz, dominio, topics,
tipos ROS, `frame_id`, cadencia, muestras de cabecera, topicos TF, mapa y la
posible camara frontal. Tambien comprueba la ausencia de bridges de comandos y
ejecuta el readiness estatico existente. No inicia SDK2, no publica a ROS, no
arma el robot y no cambia la red del host. No toma atestaciones fisicas: el
brazo real permanece deshabilitado y los gates actuantes siguen bloqueados.
Tambien valida el perfil YOLOE de observacion ligado al bundle; no acepta una
ruta de pesos distinta ni un informe modificado.

El informe `preflight.md` debe indicar:

- `observation: PASS` antes de grabar datos;
- `relative_micro_movement: BLOCKED`;
- `object_navigation: BLOCKED`.

Revisar la evidencia inmediatamente, sin interpretar una ausencia como un
resultado valido. El bundle usa una subcarpeta de revision para no mezclar
tomas ni sobrescribir evidencia:

```bash
session_dir="var/go2_lab_capture/$GO2_SESSION_ID"
preflight_dir="$session_dir/preflight/observation-001"
python3 -m json.tool "$preflight_dir/preflight.json" | less
cat "$preflight_dir/ros2_topic_list_types.txt"
cat "$preflight_dir/orbital_rgb_info.txt"
cat "$preflight_dir/orbital_rgb_cadence.txt"
```

La observacion no requiere que una calibracion espacial ya sea aceptada: puede
quedar `PENDING` y seguir grabando inventario YOLO 2D. Si existe un manifiesto
de calibracion o despliegue, el preflight lo valida de forma estricta. Un JSON
legible no basta: exige esquema correcto, estado `enabled`/`accepted`, hashes,
frescura y binding con el artefacto de pesos. Un fallo en cualquiera de esos
campos mantiene el uso espacial bloqueado.

Si falla cualquier topic orbital, no sustituirlo por la camara frontal: corregir
primero la D455 o mantener solo diagnostico sin objetivo de objeto.

Con observacion aprobada, pedir al bundle los comandos exactos para la misma
interfaz que ya quedo registrada:

```bash
./scripts/go2_lab_session_bundle.py --session "$GO2_SESSION_ID" --resume --plan
```

Ejecutar de ese plan, en orden: `record_read_only_rosbag` y
`capture_orbital_d455`. Ejecutar `capture_front_diagnostic` solo si una muestra
read-only confirma que `/go2/front_camera/image_raw` ya existe y lleva un
`header.frame_id` no vacio; si no, marcarla como no disponible y continuar con
la D455. Mantener el rosbag durante las comprobaciones de voz y detenerlo con
Ctrl-C. No usar `ros2 topic pub`, `run_go2_command_bridge.sh`, perfiles
actuantes ni `go2_front_camera_bridge.sh` en esta fase: la captura frontal es
una suscripcion a un topico ya disponible, no un bridge nuevo.

Orden de evidencia para manana:

1. Ejecutar el preflight read-only anterior con el robot inmovil y una interfaz
   detectada o elegida explicitamente.
2. Revisar `preflight.json`, tipos, muestras y cadencia de los tres topics D455.
3. Empezar la captura planificada solo si observacion es `PASS`.
4. Colocar botella verde y una sola pelota de color en posiciones separadas y
   registrar la escena con D455; no ordenar aproximaciones ni navegacion.
5. Ejecutar las consultas de voz read-only de la fase C, conservar transcripcion
   y respuesta, y detener la captura.
6. Conservar el directorio de sesion, rosbag, hashes, commit y anotaciones de
   la disposicion fisica. No promover la evidencia a navegacion durante la toma.

## Validacion Estricta De Artefactos Privados

Estas variables se declaran **solo** despues de disponer de los artefactos
privados reales. No se rellenan con plantillas, hashes ficticios ni rutas del
repositorio. Su presencia hace que el preflight sea mas estricto, pero no
habilita movimiento.

```bash
export TFG_PRIMARY_CAMERA_CALIBRATION_VALIDATED=1
export TFG_PRIMARY_CAMERA_CALIBRATION_PATH="/ruta/privada/orbital-calibration.json"
export TFG_PRIMARY_CAMERA_CALIBRATION_SHA256="$(sha256sum "$TFG_PRIMARY_CAMERA_CALIBRATION_PATH" | awk '{print $1}')"
export TFG_PRIMARY_CAMERA_CALIBRATION_CAPTURED_AT="2026-07-29T00:00:00Z"
export TFG_PRIMARY_CAMERA_CALIBRATION_MAX_AGE_SECONDS=86400

export TFG_GO2_PERCEPTION_WEIGHTS="/ruta/privada/deployment/yolo26_lab.pt"
export TFG_GO2_PERCEPTION_MANIFEST_PATH="/ruta/privada/deployment/deployment_manifest.json"
export TFG_GO2_PERCEPTION_MANIFEST_SHA256="$(sha256sum "$TFG_GO2_PERCEPTION_MANIFEST_PATH" | awk '{print $1}')"
```

El valor `TFG_PRIMARY_CAMERA_CALIBRATION_CAPTURED_AT` debe ser exactamente el
`validation.calibrated_at` del manifiesto. Para una calibracion futura de
micromovimiento, se verifican de modo local la calibracion firmada, su evidencia
y su identidad de robot mediante las variables `TFG_GO2_PHYSICAL_COMPLETION_*`.
El preflight nunca invoca el bridge ni su modo `--armed`.

### Preparacion reproducible de `map_T_camera`

El bundle deja preparado el paso `calibrate_orbital_map_dry_run`. Antes de
ejecutarlo se debe crear, dentro del directorio privado de la sesion, el fichero
`orbital/orbital-map-correspondences.json` con este contrato:

```json
{
  "schema": "tfg.perception.orbital_map_correspondences.v1",
  "camera": {
    "alias": "primary_orbital_camera",
    "frame_id": "FRAME_REAL_MEDIDO"
  },
  "image": {
    "width": 1280,
    "height": 720,
    "intrinsics_sha256": "SHA256_CAMERA_INFO_REAL",
    "reference_image_sha256": "SHA256_IMAGEN_REFERENCIA_REAL"
  },
  "map": {
    "frame_id": "map",
    "revision": "REVISION_MAPA_MEDIDA"
  },
  "validation": {
    "reprojection_rmse_px": 0.0,
    "valid_polygon_px": [[0, 0], [1279, 0], [1279, 719], [0, 719]],
    "depth_range_m": {"min": 0.4, "max": 6.0}
  },
  "correspondences": [
    {
      "id": "PUNTO_MEDIDO_01",
      "camera_point_m": [0.0, 0.0, 0.0],
      "map_point_m": [0.0, 0.0, 0.0]
    }
  ]
}
```

Las cifras del ejemplo no son una calibracion. Sustituirlas por al menos seis
correspondencias 3D medidas, no coplanares y distribuidas a alturas y distancias
distintas. Los puntos de camara proceden de RGB-depth alineado y `CameraInfo`;
los puntos de mapa se miden en el laboratorio. La D455 no puede moverse despues.

Primero ejecutar solo el ajuste no aceptante que imprime el bundle:

```bash
./scripts/go2_lab_session_bundle.py \
  --session "$GO2_SESSION_ID" \
  --resume \
  --interface "IFACE_VERIFICADA" \
  --plan
```

El paso usa Kabsch/SVD sin escala, rechaza reflexiones, puntos degenerados,
outliers, valores no finitos y errores superiores a los umbrales. `--dry-run`
escribe el informe de residuos, pero no un manifiesto habilitado.

Solo despues de revisar medidas e informe se puede generar el candidato
aceptado, fijando la entrada exacta:

```bash
session_dir="var/go2_lab_capture/$GO2_SESSION_ID"
input="$session_dir/orbital/orbital-map-correspondences.json"
input_sha256="$(sha256sum "$input" | awk '{print $1}')"

.venv/bin/python tools/prepare_orbital_map_calibration.py "$input" \
  --output-manifest "$session_dir/orbital/orbital-calibration.json" \
  --report "$session_dir/orbital/orbital-calibration-report.json" \
  --accept \
  --expect-input-sha256 "$input_sha256"
```

`--accept` solo habilita el artefacto de calibracion para que otros gates puedan
validarlo. El propio informe declara `movement_authority: none`; no publica TF,
no abre ROS y no concede movimiento.

## Fase C: Voz Sin Movimiento

Solo despues del informe read-only y con los publishers de control deshabilitados:

```bash
./scripts/go2_lab_session_bundle.py --session "$GO2_SESSION_ID" --resume --plan
```

Ejecutar unicamente el paso `voice_read_only` impreso por ese plan. Incluye la
interfaz ya seleccionada, el dominio registrado, `--confirm-readonly`, modo
headless y sin navegador. No iniciar `go2_lab_day.sh session`, runtimes de
hardware ni bridges de comando en esta fase. El paso tambien exige que el gate
report `HARDWARE_SAFE_LAB` ya exista, sea integro y este fresco; si falta, no
sustituirlo con el informe de observacion ni intentar la voz de hardware.

Comandos demostrables sin movimiento:

- `robot, estado`
- `robot, que objetos ves`
- `robot, saca una foto`
- `robot, para`

Las peticiones de acercarse, empujar, coger, pulsar o navegar deben responder
que no estan habilitadas en el perfil real actual. La respuesta correcta es un
bloqueo explicable, no un intento de movimiento.

## Fase D: Micro-Movimiento Relativo Supervisado

Esta fase no queda habilitada por este runbook ni por el preflight nuevo. Solo
puede considerarse cuando todas estas evidencias sean reales, actuales y
revisadas por el supervisor:

- parada fisica/vendor validada presencialmente;
- zona despejada, marcada y con supervisor al alcance de la parada;
- rosbag read-only activa;
- contrato Unitree exacto revisado;
- command-set privado aprobado y vigente;
- identidad/telemetria frescas;
- calibracion fisica de completion/odometria firmada;
- `go2_lab_day.sh bridge-preflight` en PASS para `HARDWARE_MICRO_LAB`;
- evidencia de StopMove real conforme al protocolo.

El unico alcance inicial es el definido por `go2_lab_micro_area.yaml`: avance
maximo de 0.20 m, retroceso maximo de 0.10 m o giro maximo de 15 grados, uno por
vez y con parada entre repeticiones. No emplear YOLO ni voz para elegir el
desplazamiento inicial; la primera prueba solo valida movimiento relativo y
parada.

## Fase E: Navegacion A Objeto

La navegacion a botella o pelota sigue bloqueada hasta que se cumplan, ademas de
la fase D:

- pesos YOLO locales identificados por hash;
- manifiesto de despliegue aceptado para el perfil real;
- RGB, depth alineada y CameraInfo D455 frescos;
- calibracion extrinseca D455 a `map` valida y no caducada;
- revision privada de mapa declarada y geofence revisado;
- TF `map -> odom -> base` y localizacion frescos;
- objeto observado, localizado en 3D, validado y apto para movimiento;
- LiDAR a bordo sano como autoridad local de obstaculos.

El transporte SDK2 preparado cubre exclusivamente `Move` y `StopMove` acotados.
El adaptador uSLAM actual construye descriptores auditables, pero su transporte
fisico de mapping/localizacion/navegacion no se considera validado. Por eso un
mapa visual medido no basta para declarar lista la navegacion autonoma: el
adaptador fisico debe descubrirse, aprobarse y probarse con el robot inmovil
antes de cualquier goal.

La D455 da contexto global e identificacion visual. La camara frontal del Go2
puede aportar una foto o verificacion cercana, pero no sustituye calibracion ni
localizacion. Una caja YOLO no es una pose de navegacion.

## Evidencia Y Cierre

Conservar el directorio de `var/go2_lab_safe/micro_demo/<session>/`, el rosbag,
capturas de las camaras, commit, configuracion, hashes de pesos y el informe de
readiness. Analizar despues con:

```bash
./scripts/analyze_go2_offline_capture.sh
./scripts/replay_go2_observability_offline.sh --dry-run
```

No se publican credenciales, seriales, calibraciones firmadas, capturas ni bags
en Git.
