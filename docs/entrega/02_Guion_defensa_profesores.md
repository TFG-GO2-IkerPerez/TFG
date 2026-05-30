# Guion de defensa tecnica

## Apertura

Este TFG aborda la interaccion humano-robot para usuarios no expertos. El foco
no es solo reconocer voz, sino convertir una frase humana en una tarea segura,
explicable y ejecutable en simulacion o bloqueada de forma controlada en robot
real.

## Arquitectura en una frase

Voz o texto entra en FastAPI, pasa por un router semantico cerrado, se evalua
con `SafetySupervisor`, se gestiona con `TaskManager` y se ejecuta en el runtime
correspondiente: `SIMULATION` o `HARDWARE_SAFE_LAB`.

## Puntos que conviene ensenar

1. Panel `/demo`: texto reconocido, intencion, parametros, seguridad y parada.
2. Simulacion: Gazebo/RViz/Nav2 con objetos y tareas visibles.
3. Grafo HRI: affordances de botella, pelota, marcador, persona y desconocido.
4. Bloqueos: empujar botella o tocar objeto desconocido no se ejecuta.
5. Go2: `go2_lab_day.sh review` confirma lectura lista y movimiento bloqueado.
6. Evaluacion: protocolo de usuarios no expertos y analisis reproducible.

## Frases de demostracion

```text
robot, que puedes hacer
robot, ve a la botella verde
robot, empuja la pelota naranja
robot, haz algo con eso
robot, lee el marcador 32
robot, para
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
