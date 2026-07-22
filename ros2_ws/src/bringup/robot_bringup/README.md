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
- El stack de simulación completo (Gazebo + perfil visual Go2 + base diferencial oculta + Nav2 + adaptador HRI) se orquesta desde `scripts/run_voice_nav2_demo.sh`, que propaga `scenario`, `use_sim_time` y el perfil seleccionado a los launch de este paquete.
- `go2_visual` es el perfil visual por defecto y usa un brazo Z1 como proxy D1-T exclusivamente en simulación. `turtlebot_legacy` permanece disponible únicamente como fallback explícito mediante `--robot-profile turtlebot_legacy`.
- Validado en Ubuntu 22.04 nativo con ROS 2 Humble; los smokes `smoke_voice_nav2_*.sh` lo ejercitan de extremo a extremo.
