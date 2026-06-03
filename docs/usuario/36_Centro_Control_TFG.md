# Centro de Control TFG

## Objetivo

El Centro de Control es la entrada recomendada para usar el TFG sin recordar
comandos sueltos:

```bash
cd ~/TFG/TFG
./scripts/tfg_control_center.sh
```

Abre una web local en:

```text
http://127.0.0.1:8010/control
```

La web no sustituye Gazebo, RViz2, Nav2, rqt ni las herramientas ROS nativas.
Las lanza y las supervisa como ventanas de Ubuntu ya configuradas.

El lanzador imprime un preflight no bloqueante de sesion grafica, puerto,
Docker, ROS2, RMW/CycloneDDS, GPU/OpenGL y audio. Por SSH puede mostrar
`WARN` en graficos aunque el Centro arranque correctamente.

Para abrir Gazebo/RViz2/rqt desde la web, el Centro debe estar arrancado desde
la sesion grafica de Ubuntu. Si el icono `V2 00 Centro de Control` detecta una
instancia previa creada por SSH sin `DISPLAY` y esta en `IDLE`, la cierra y la
vuelve a levantar con la sesion grafica actual. Si hay una simulacion o robot
real activo, no la cierra automaticamente.

## Modos

### Simulacion

Uso normal sin robot real.

Permite elegir escenario:

- `lab_basic`
- `lab_semantic`
- `lab_obstacles`
- `lab_interaction`
- `lab_stress`

Permite elegir backend de voz:

- `whisper`: microfono local con ASR offline;
- `mock`: comandos escritos y smokes;
- `openai`: API externa si existe clave configurada.

Al lanzar simulacion, el Centro llama al flujo estable de Gazebo, TurtleBot3,
Nav2, RViz2, mocks ROS y gateway HRI. El usuario ve estado simple, boton rojo,
ordenes sugeridas y acceso a la consola HRI completa.

La consola integrada permite:

- grabar audio manteniendo pulsado el boton de microfono;
- ver el texto reconocido antes de ejecutar;
- ver intencion, seguridad y candidato ROS;
- escuchar y leer la respuesta del robot;
- confirmar explicitamente la ejecucion.

Los comandos sugeridos no ejecutan directamente acciones normales: primero se
previsualizan y solo pasan al runtime tras pulsar `Ejecutar orden confirmada`.
La parada y el aborto siguen siendo acciones prioritarias.

### Robot real seguro

Uso presencial en laboratorio.

El modo inicial es `HARDWARE_SAFE_LAB`:

- preflight Ethernet/WiFi;
- CycloneDDS;
- deteccion de topics Go2;
- camara;
- rosbag;
- panel de voz;
- parada;
- sin movimiento real habilitado por defecto.

Los micro-movimientos y navegacion real quedan preparados como modos separados,
pero no se activan desde el arranque seguro.

El bloque `Fase real habilitada` permite armar de forma explicita:

- `HARDWARE_SAFE_LAB`: solo lectura, camaras, topics, rosbag y parada;
- `HARDWARE_MICRO_LAB`: micro-movimientos cortos con confirmacion presencial;
- `HARDWARE_MAPPED_LAB`: navegacion real solo con mapa validado;
- `HARDWARE_FULL_LAB`: modo futuro completo con habilitacion adicional.

El Centro rechaza `MICRO`, `MAPPED` o `FULL` si faltan las confirmaciones
necesarias. Esta configuracion no elimina las barreras del runtime: solo deja
claro que el operador esta armando la fase correspondiente.

Si hay una simulacion activa y se inicia robot real seguro, el Centro ejecuta
teardown transaccional: intenta parada logica, cierra Gazebo/RViz2/Nav2/gateway
y limpia Docker/ROS antes de configurar el perfil de laboratorio. La transicion
inversa tambien pasa por limpieza; no se mezclan dominios ni procesos.

Al arrancar, el Centro reconcilia `state.json`: si ve un modo antiguo marcado
como activo pero no hay procesos, herramientas ni gateway vivos, vuelve a
`IDLE`. Esto evita bloqueos tras cierres bruscos, reinicios o pruebas antiguas.

### Panel tecnico

Zona para desarrollo y auditoria:

- doctors;
- smokes;
- configuracion runtime (`ROS_DOMAIN_ID`, `RMW_IMPLEMENTATION`,
  `ROS_LOCALHOST_ONLY`, `TFG_TARGET_MODE`, escenario/backend por defecto e
  interfaz Go2);
- procesos vivos;
- logs;
- estado Docker/ROS;
- diagnostico bajo demanda de Git, Docker, ROS graph y variables clave;
- `rosbag2` con presets cerrados (`simulation_core`, `go2_observability`,
  `all`) y parada supervisada;
- apertura de RViz2, Gazebo y rqt;
- cierre de herramientas nativas abiertas desde el Centro;
- exportacion de evidencias.

Los botones tecnicos no ejecutan shell libre. Cada accion esta allowlistada.

## Parada roja

El boton `PARADA ROJA` llama al endpoint del Centro y este ejecuta la parada de
emergencia logica disponible en el stack. En simulacion publica `Twist` cero y
llama al gateway HRI si esta activo.

En robot real, la parada software no sustituye el mando/vendor stop fisico. Es
una capa adicional para cortar el flujo HRI y dejar evidencia.

## Evidencias

El boton `Generar evidencia` crea:

```text
var/control_center/evidence/<timestamp>/
```

Incluye estado del Centro, eventos, resumen Markdown y logs disponibles. La
captura de ventanas nativas no es obligatoria por SSH porque GNOME/Wayland puede
bloquear capturas remotas; para presentacion se priorizan UI, logs, rosbag y
salida de smokes.

Desde el panel tecnico se pueden marcar doctors/smokes para incluirlos en el
paquete de evidencia. El Centro ejecuta solo los tests seleccionados y guarda
tambien `diagnostics.json` con Git, Docker, ROS y entorno.

El smoke oficial del Centro es:

```bash
./scripts/smoke_tfg_control_center.sh
```

Valida health/UI, diagnostico, fases reales, exportacion de evidencia,
configuracion runtime, arranque de simulacion `lab_basic` en backend `mock`,
grabacion `rosbag2` corta, parada por API y limpieza de procesos
Gazebo/RViz/Nav2/control-center.

El smoke grafico del Centro es:

```bash
./scripts/smoke_tfg_control_center_graphical.sh
```

Este smoke debe ejecutarse desde la sesion grafica Ubuntu, no por SSH. Arranca
el Centro en un puerto temporal, lanza simulacion con visualizadores, comprueba
que `gzclient` y `rviz2` aparecen como procesos nativos y despues limpia el
runtime. Tambien esta disponible desde el panel tecnico como `Smoke grafico
Centro`.

## Uso recomendado

1. Ejecutar `./scripts/tfg_control_center.sh`.
2. Entrar en `Usar simulador`.
3. Elegir `lab_semantic` o `lab_interaction`.
4. Pulsar `Lanzar simulacion`.
5. Esperar estado `ready`.
6. Usar comandos sugeridos o escribir ordenes.
7. Abrir RViz2/Gazebo desde la propia web si no se abrieron.
8. Usar `PARADA ROJA` o `Parar runtime` para cerrar.
9. Para cambiar de escenario o pasar a robot real, usar la propia web; no hace
   falta cerrar procesos manualmente.

Para laboratorio:

1. Entrar en `Usar robot real`.
2. Confirmar interfaz de red.
3. Mantener preflight activado.
4. Iniciar `Go2 seguro`.
5. Validar camara/topics/rosbag antes de cualquier fase de movimiento.
