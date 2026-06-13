# Indice propuesto de memoria TFG HRI

## Titulo de trabajo

Sistema HRI seguro para interaccion natural con un robot movil-manipulador en
laboratorio.

## Resumen tecnico

El proyecto implementa una capa de interaccion humano-robot para usuarios no
expertos. La inteligencia percibida se consigue con un grafo cerrado de dialogo,
ontologia de objetos, affordances, memoria corta, validacion de seguridad y
runtimes separados para simulacion y hardware.

No se delega el control del robot a un LLM. Un modelo externo, si se usa, queda
limitado a transcripcion o conversion de lenguaje natural a intencion
estructurada. La ejecucion la decide el contrato cerrado y el supervisor de
seguridad.

## Capitulos

1. Introduccion y motivacion.
2. Objetivos y cambio de enfoque hacia HRI generalista.
3. Estado del arte: HRI, asistentes de voz, ROS2, Nav2 y seguridad.
4. Arquitectura propuesta.
5. Motor de dialogo proactivo cerrado.
6. Ontologia de objetos, affordances y sentido comun operativo.
7. Simulacion con Gazebo, RViz2, Nav2 y mocks sustituibles.
8. Separacion sim-to-real y perfil Go2 `HARDWARE_SAFE_LAB`.
9. Seguridad: geofence software, capa Nav2 fail-closed (collision_monitor con cadena `/cmd_vel -> /cmd_vel_safe` y keepout de costmap que replica el geofence), guard de serializacion `409 runtime_busy`, parada logica, protocolo de parada fisica y gates por perfil.
10. Evaluacion tecnica y pruebas automaticas.
11. Evaluacion con usuarios no expertos.
12. Limitaciones, trabajo futuro y conclusiones.

## Mensaje principal

El resultado no es un robot que obedece frases sueltas. Es una capa HRI
controlada que permite a una persona sin ROS interactuar con el robot, entender
que puede hacer, recibir alternativas seguras y mantener la ejecucion dentro de
contratos auditables.
