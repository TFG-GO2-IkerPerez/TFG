# Guion de defensa tecnica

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

## Puntos que conviene ensenar

1. Centro de Control: arranque unico, escenarios, visualizadores nativos,
   consola HRI, parada roja, logs, smokes y evidencias.
2. Simulacion: Gazebo/RViz/Nav2 con objetos, etiquetas y tareas visibles.
3. Supergrafo HRI: estados, affordances, objetos, acciones y perfiles.
4. Bloqueos: empujar botella o tocar objeto desconocido no se ejecuta.
5. Diferencia clave: `ve al punto 32` es destino conocido; `busca el punto
   amarillo` es percepcion/mock sustituible por vision real.
6. Go2: el modo seguro confirma lectura, camara, topics y rosbag antes de
   habilitar micro-movimiento.
7. Evaluacion: smokes, playbooks de dialogo y protocolo de usuarios no expertos.

## Frases de demostracion

```text
robot, que puedes hacer
robot, ve a la botella verde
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
- Vision avanzada y brazo D1 real dependen de interfaces/camaras/MoveIt reales.
- El estudio con usuarios queda preparado, pero requiere participantes para
  resultados finales.

## Cierre

La contribucion principal es una capa HRI segura, verificable y portable. La
simulacion demuestra ejecucion real sobre ROS/Nav2; el perfil de hardware
mantiene observabilidad y seguridad hasta completar validacion presencial.
