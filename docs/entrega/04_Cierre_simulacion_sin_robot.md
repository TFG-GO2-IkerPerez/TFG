# Cierre de fase: simulacion sin robot real

## Alcance y estado actual

La fase cubre el sistema HRI sin robot fisico:

- panel de voz y texto,
- router semantico cerrado y `SemanticInterpreter` no actuante,
- dialogo proactivo por grafo y affordances por objeto,
- `SafetySupervisor`, `TaskManager` y `action_state` como verdad de ejecucion,
- simulacion ROS2 Humble con Gazebo, Nav2 y RViz2,
- mocks ROS sustituibles de camaras, ArUco y brazo D1,
- TTS local Piper o fallback textual,
- scan-first medido con inventario y salud correlacionados,
- smokes y evidencia repetible.

El software de simulacion esta preparado para el cierre reproducible. El estado
probatorio no se congela en este documento: lo determina la evidencia canonica
ligada al `HEAD` exacto. No se declara cerrado el Go2 real.

## Criterio de cierre reproducible

La evidencia canonica de simulacion es `var/simulation_release/latest.json`.
Solo es valida como cierre actual cuando su schema es
`tfg.simulation-release.v2`, su estado es `PASS`, esta completa, coincide con
el `HEAD` actual, sigue dentro de su ventana de frescura y contiene evidencia
grafica valida tanto general como scan-first:

- `tfg.control-center-graphical-evidence.v1`, y
- `tfg.control-center-orbital-graphical-evidence.v2`.

El gate ejecuta ademas la misma cadena visible de inventario, Nav2, empuje,
boton, agarre, liberacion y captura en `lab_semantic` y `lab_office`. La prueba
comprueba el `scenario` publicado por el inventario para evitar acreditar una
oficina que no haya sido realmente arrancada.

Una evidencia de un commit anterior no demuestra el estado actual. El gate no
debe interpretarse como autorizacion de hardware aunque llegue a PASS.

Despues de un release final de simulacion que cumpla esos criterios se ejecuta
el gate no actuante:

```text
./scripts/validate_pre_lab_release_gate.sh
```

Su resultado canonico es `var/pre_lab_release/latest.json`. Combina evidencia
final de simulacion, rehearsal Go2 seguro, static readiness audit-only y el
paquete documental. No configura red, no ejecuta probe real, no publica
movimiento y conserva `physical_motion_allowed=false`.

La ausencia de robot, supervisor o parada fisica validada no se rellena con
evidencia sintetica. Esos gates se registran como
`DEFERRED_TO_SUPERVISED_LAB` y deben superarse en una sesion posterior antes de
cualquier autorizacion fisica.

## Que cubre la simulacion sin robot

- Usuario no experto da una frase o usa la interfaz.
- El sistema reconoce la intencion y muestra parametros.
- El grafo HRI propone, aclara o bloquea segun el objeto.
- La accion segura se confirma y su resultado se comunica desde
  `action_state`.
- Scan-first requiere evidencia de runtime y la UI invalida la aceptacion si
  cambia el estado, inventario o salud.
- La base puede moverse en Gazebo/Nav2 dentro de la simulacion.
- RViz2 puede mostrar escena, TF, estado, estaciones, mocks y trayectoria.
- El boton de parada extrema corta el flujo y publica parada logica.
- Las acciones de vision y brazo se ejecutan como mocks ROS explicitamente
  etiquetados para sustitucion futura.

Estas capacidades describen el alcance software/simulacion. Solo un release
canonico vigente puede presentarlas como PASS del `HEAD` evaluado.

## Siguiente objetivo presencial y frontera no cerrada

El siguiente objetivo requiere acceso al laboratorio, operador, zona medida y
parada fisica: observar red y sensores sin control, validar firmware y
command-set, probar parada fisica/vendor, capturar rosbag, y completar dataset
YOLO, calibracion, `CameraInfo`, TF, sincronizacion y geofence. Solo con esos
artefactos se podra revisar un micro-movimiento supervisado.

Quedan fuera de esta fase:

- movimiento real del Go2,
- mapa real del laboratorio y geofence fisico medido,
- parada fisica validada,
- adaptador Unitree de locomocion validado con el robot,
- integracion real del D1,
- dataset YOLO fisico aceptado y vision real calibrada.

La separacion permite defender la simulacion sin atribuirle permisos fisicos no
homologados.
