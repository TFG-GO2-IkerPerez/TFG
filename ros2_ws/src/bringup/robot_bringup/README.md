# bringup

## Propósito

Contener los `launch` principales del proyecto.

## Dependencias

- ROS 2 Humble
- paquetes del workspace

## Entradas y salidas

- entrada: configuración de arranque
- salida: sistema levantado por capas

## Estado

- `mock_voice_stack.launch.py` servirá para levantar parser, supervisor, task manager y gateway cuando el entorno ROS 2 esté disponible
- ahora mismo es un esqueleto documentado porque no hay ROS 2 Humble en esta sesión
