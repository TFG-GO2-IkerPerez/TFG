# 07. Siguientes pasos y tutoriales

## Objetivo

Dejar una ruta clara desde el punto actual: la UI ya abre en el movil y el stack de voz ya esta operativo.

## Cuando aplica

- cuando ya puedes entrar a la UI desde el movil
- cuando quieres preparar la demo de manana
- cuando necesitas decidir que probar hoy y que dejar para laboratorio

## Punto exacto en el que estas

Ya esta resuelto:

- acceso movil por Tailscale
- gateway HTTPS
- parser y supervisor
- runtime mock
- orquestacion ROS local
- UI movil tipo app con dock, tabs, modo rapido por categorias e historial
- lanzamiento unificado del stack
- guardado de audios y payloads para revision posterior

## Tutorial 1. Validacion funcional rapida en movil

### Objetivo

Confirmar que la UI sirve para una demo estable sin depender de escribir mucho.

### Pasos manuales tuyos

1. En el movil abre `https://iker.tail36b7c1.ts.net/`.
2. Acepta permiso de microfono.
3. Pulsa `Actualizar`.
4. Usa `Estado` desde el dock.
5. Usa `Rapido`, deja activa la categoria `Base` y ejecuta `Avanza 0.5 m`.
6. Usa `STOP` desde el dock.

### Validacion esperada

- el panel de estado responde
- la vista `Actividad` muestra transcripcion, accion y seguridad
- el dock y el modo rapido por categorias permiten demo inmediata

## Tutorial 2. Validacion del flujo por voz

### Objetivo

Confirmar que el micro del movil entra por HTTPS, se transcribe y pasa por la cadena completa.

### Pasos manuales tuyos

1. Mantener pulsado `Mantener para hablar`.
2. Decir frases cortas y controladas:
   - `robot, avanza medio metro`
   - `robot, gira 90 grados a la izquierda`
   - `robot, abre pinza`
3. Repetir una vez con `auto-confirmar` activado y otra sin activarlo.

### Validacion esperada

- el audio llega al backend
- aparece la transcripcion
- el supervisor distingue entre acciones libres y acciones que requieren confirmacion

## Tutorial 3. Ensayo de demo para tutor o laboratorio

### Objetivo

Tener un guion corto, repetible y defendible.

### Secuencia manual recomendada

1. `Estado`
2. `Rapido` -> categoria `Base` -> `Avanza 0.5 m`
3. `Rapido` -> categoria `Base` -> `Gira 90 der`
4. `STOP`
5. `Rapido` -> categoria `Brazo` -> `Sube brazo`
6. `Rapido` -> categoria `Brazo` -> `Abre pinza`
7. `Rapido` -> categoria `Brazo` -> `Guarda brazo`

### Lo que debes explicar mientras lo haces

- smartphone como interfaz principal
- backend local como cerebro
- parser por reglas y supervisor desacoplados del hardware
- ROS como capa de orquestacion
- `Go2W + D1` pendientes solo de conexion real

## Tutorial 4. Paso a hardware real

### Objetivo

Entrar a laboratorio con el stack ya depurado y limitar el riesgo solo a la integracion fisica.

### Lo que ya no debes tocar

- UI movil
- parser por reglas
- supervisor de seguridad
- modo rapido y dock
- backend HTTPS
- cadena texto -> comando -> decision

### Lo que si debes validar manualmente

- IP del Go2W
- firmware
- modo de control
- acceso real a `unitree_sdk2`, `unitree_sdk2_python`, `unitree_ros2`
- canal real del D1

## Orden recomendado desde ahora

1. Cerrar prueba de microfono real en movil.
2. Repetir demo tactil con dock y modo rapido.
3. Repetir demo por voz.
4. Guardar capturas o video corto de la PoC.
5. Ir a laboratorio y cambiar solo la capa de ejecucion.

## Documentos que debes abrir despues de este

1. [HTTPS en movil](C:\TFG\docs\usuario\03_HTTPS_en_movil.md)
2. [Red y acceso Go2W D1](C:\TFG\docs\usuario\02_Red_y_acceso_Go2W_D1.md)
3. [Bloqueos actuales](C:\TFG\docs\usuario\05_Bloqueos_actuales.md)

## Bloqueos

- permiso de microfono en el movil
- conexion del robot real
