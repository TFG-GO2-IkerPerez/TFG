# bringup

## Propósito

Contener los `launch` principales del proyecto.

## Dependencias

- ROS 2 Humble
- paquetes del workspace

## Entradas y salidas

- entrada: configuración de arranque (escenario, `use_sim_time`)
- salida: sistema levantado por capas

## Estado

- `mock_voice_stack.launch.py` levanta parser, supervisor, task manager y gateway en modo mock.
- El stack de simulación completo (Gazebo + TurtleBot3 + Nav2 + adaptador HRI) se orquesta desde `scripts/run_voice_nav2_demo.sh`, que propaga `scenario` y `use_sim_time` a los launch de este paquete.
- Validado en Ubuntu 22.04 nativo con ROS 2 Humble; los smokes `smoke_voice_nav2_*.sh` lo ejercitan de extremo a extremo.
