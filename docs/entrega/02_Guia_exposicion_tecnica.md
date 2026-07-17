# Guia de exposicion tecnica

> **Alcance vigente.** D1 se muestra exclusivamente en Gazebo: no se conecta
> ni publica en hardware Go2. Si esta disponible, la camara orbital externa es
> la fuente principal y la camara Go2 solo auxiliar. El 360 no es una accion
> inicial por defecto; solo es recuperacion acotada de cobertura cuando LiDAR o
> percepcion lo justifican. `SafetySupervisor` y `action_state` son la verdad
> de autorizacion y resultado.

## Apertura

Este TFG aborda la interaccion humano-robot para usuarios no expertos. El foco
no es solo reconocer voz, sino convertir una frase humana en una tarea segura,
explicable y ejecutable en simulacion o bloqueada de forma controlada en robot
real.

## Arquitectura en una frase

El usuario entra por el Centro de Control, habla o escribe una tarea, el gateway
HRI la convierte en un turno del supergrafo cerrado, `SafetySupervisor` decide
si puede ejecutarse y `TaskManager` la envia al runtime correspondiente:
`SIMULATION`, `HARDWARE_SAFE_LAB` o un perfil fisico mas avanzado si ha sido
habilitado.

## Puntos clave a mostrar

1. Centro de Control (UI canonica, `/control`:8010, icono `V2 00`): arranque
   unico, escenarios, visualizadores nativos, consola HRI con microfono por
   pulsacion (click-to-talk), cola de ordenes server-side, chips de siguientes
   acciones, confirmacion por voz, parada roja, logs, smokes y evidencias.
   El panel `/demo` (8000) es avanzado interno, no se presenta como UI principal.
2. Simulacion: Gazebo/RViz/Nav2 con objetos, etiquetas y tareas visibles.
3. Supergrafo HRI: estados, affordances, objetos, acciones y perfiles.
4. Seguridad Nav2 fail-closed: toda velocidad pasa por
   `/cmd_vel -> collision_monitor -> /cmd_vel_safe` (el robot solo escucha
   `/cmd_vel_safe`) y un keepout de costmap replica el geofence dentro de Nav2.
   Evidencia en vivo: `scripts/smoke_nav2_safety_layers.sh` (icono `V2 25`)
   muestra que un goal directo fuera del area segura es rechazado por Nav2.
5. Bloqueos: empujar botella o tocar objeto desconocido no se ejecuta; una orden
   normal durante una accion en curso recibe `409 runtime_busy` (estado, para y
   emergencia pasan siempre).
6. Diferencia clave: `ve al punto 32` es destino conocido; `busca el punto
   amarillo` es percepcion/mock sustituible por vision real.
7. Go2: el modo seguro confirma lectura, camara orbital primaria, topics y
   rosbag; la camara Go2 queda como diagnostico auxiliar.
8. Evaluacion: smokes, playbooks de dialogo y protocolo de usuarios no expertos.

## Frases de demostracion

```text
robot, que puedes hacer
robot, ve a la botella verde
robot, vuelve a casa
robot, empuja la pelota naranja
robot, haz algo con eso
robot, lee el marcador 32
robot, para
```

Documento de apoyo para esta parte:

```text
docs/usuario/37_Supergrafo_HRI_y_utilidades_simulacion.md
```

## Limitaciones honestas

- El Go2 real no debe moverse hasta validar parada fisica, contrato Unitree y
  adaptador separado.
- La vision de hardware requiere la camara orbital calibrada. El brazo D1 es
  solo simulacion en Gazebo y no tiene integracion con hardware Go2.
- El estudio con usuarios queda preparado, pero requiere participantes para
  resultados finales.

## Cierre

La contribucion principal es una capa HRI segura, verificable y portable. La
simulacion demuestra ejecucion real sobre ROS/Nav2; el perfil de hardware
mantiene observabilidad y seguridad hasta completar validacion presencial.
