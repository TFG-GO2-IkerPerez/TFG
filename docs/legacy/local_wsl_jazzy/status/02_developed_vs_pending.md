# Desarrollado vs pendiente

## Objetivo

Separar con claridad lo que ya existe de lo que sigue en integracion o exploracion.

## Cuando aplica

- al revisar avance real
- al preparar una memoria o un informe de progreso

## Desarrollado

### HRI y web

- UI movil estilo app
- `push-to-talk`
- fallback por texto
- acciones tactiles preescritas
- historial de comandos

### Backend

- `FastAPI` con endpoints de salud, texto y audio
- HTTPS local y publicacion por Tailscale
- soporte de backends ASR intercambiables
- almacenamiento de audios y payloads de actividad

### Logica de dominio

- parser de intencion por reglas
- supervisor de seguridad
- `task_manager`
- contratos de comando de alto nivel

### Ejecucion local

- runtime mock
- orquestador ROS local
- puente HTTP -> ROS validado

### Calidad y operacion

- pruebas automaticas
- scripts de bootstrap, validacion y smoke
- script unico de lanzamiento y smoke
- documentacion tecnica y operativa ordenada

## Pendiente

### Hardware real

- bridge real `go2_bridge`
- bridge real `d1_bridge`
- telemetria y actuacion reales

### Compatibilidad final

- matriz final `Go2W exacto + firmware + modo de control + SDK + ROS`
- comprobacion de restricciones reales del brazo `D1`

### Demo final

- decidir entorno final de presentacion
- recoger evidencia de laboratorio con robot real

## Exploracion, no camino critico

- `openWakeWord`
- `Ollama`
- modelos ASR SOTA no necesarios para la V1

## Validacion esperada

- la capa software puede seguir avanzando sin esperar al robot
- la capa hardware queda acotada como siguiente frente claro de trabajo
