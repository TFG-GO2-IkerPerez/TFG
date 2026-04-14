# 04. Pruebas de laboratorio

## Orden recomendado

1. Texto -> parser -> mock
2. Audio -> ASR local -> parser -> mock
3. Texto -> ROS 2 mock
4. Audio -> ROS 2 mock
5. Ejemplo oficial Unitree
6. Integracion con Go2W real
7. Integracion con D1 real

## Reglas de seguridad

- no pruebes voz sobre hardware real sin un `stop` validado
- no pruebes brazo real sin confirmar espacio libre y exclusion del LiDAR
- no cambies varias cosas a la vez
- si el SDK oficial falla, vuelve al ultimo punto estable

## Evidencias que debes guardar

- video corto de cada prueba
- logs de consola
- comando pronunciado o escrito
- latencia aproximada
- resultado y observaciones

