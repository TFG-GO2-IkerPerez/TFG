# Kit portable y pruebas de laboratorio real

Estado: plan operativo para la primera fase real con Go2 compartido.

> **Decision vigente (2026-07-17).** D1 se demuestra exclusivamente en
> Gazebo y no se conecta ni publica hacia hardware Go2. La camara orbital
> externa es primaria cuando existe; la camara Go2 es auxiliar. El 360 no es
> default, solo fallback acotado y justificado por cobertura LiDAR o percepcion.
> `SafetySupervisor` y `action_state` son la verdad de autorizacion y resultado.

Este documento separa la demo grande de simulacion del uso fisico en un laboratorio de robotica. El laboratorio no tiene que contener objetos especiales: el proyecto lleva un kit simple, repetible y seguro para que cualquier persona pueda interactuar con el robot sin saber ROS.

## Principio de trabajo

- La misma logica HRI se usa en simulacion y robot real.
- La simulacion permite Gazebo/Nav2, rutas amplias, mocks de vision y mocks de brazo.
- El robot real empieza en `HARDWARE_SAFE_LAB`: estado, camara, snapshot, rosbag, parada y dialogo.
- La camara externa fija D455 es la vision primaria; la frontal Go2 es solo
  diagnostico opt-in y su relay no alimenta YOLO26.
- El LiDAR a bordo conserva autoridad local de obstaculos/seguridad y no se
  asocia con bbox de la camara externa.
- Los micro-movimientos reales se activan solo despues de validar parada real, zona fisica y adaptador Unitree.
- D1 no tiene integracion con Go2: sus acciones se demuestran solo en Gazebo.
- Las etiquetas ArUco se usan como referencia visual simple antes de cualquier vision avanzada.

## API viva

El kit portable no vive solo en este documento. El gateway lo expone en:

```text
GET http://127.0.0.1:8000/api/lab-interaction-kit
GET http://127.0.0.1:8000/api/lab-session-checklist
GET http://127.0.0.1:8000/api/lab-day-brief
GET http://127.0.0.1:8000/api/lab-voice-cheatsheet
```

La consola `/demo` muestra esos endpoints en los paneles **Resumen operativo de laboratorio**, **Frases por perfil**, **Kit portable de interaccion** y **Checklist Go2 real**. El brief resume la pauta tecnica; el cheatsheet separa frases seguras, frases reconocidas pero bloqueadas en `HARDWARE_SAFE_LAB` y frases solo de simulacion; el checklist ordena la sesion real por puertas: red/DDS, panel seguro, observabilidad sin movimiento, dialogo con objetos portables y micro-movimiento gated con flag explicito.

## Kit recomendado

| Objeto fisico | Clase HRI | Primera utilidad | Futuro uso |
|---|---|---|---|
| Cubo de espuma, peluche o bloque blando | `soft_object` | foto e inspeccion | empuje suave <= 20 cm si zona despejada |
| Pelota blanda o de espuma | `ball` | foto e inspeccion | empuje suave si parada real validada |
| Cono pequeno o baliza visible | `cone` | referencia visual y delimitacion | aproximacion con mapa/TF validado |
| Botella vacia o cerrada | `bottle` | demostrar sentido comun: no empujar | sujecion D1 solo simulada en Gazebo |
| Vaso/taza vacio | `cup` | demostrar fragilidad/derrame | sujecion D1 solo simulada en Gazebo |
| Caja pequena vacia | `box` | inspeccion y aproximacion futura | agarre D1 solo simulado en Gazebo |
| ArUco 23/32/40 | `marker` | referencia visual robusta | aproximacion con pose ArUco calibrada |

No empezar con bandejas cargadas, objetos de cristal, herramientas cortantes ni objetos pesados. `tray` y `tool` existen en el grafo para bloquear acciones si aparecen, no como primeros objetos de prueba.

## Preparacion fisica

1. Marcar una zona de unos 3 x 3 m con cinta visible.
2. Marcar una subzona central de 1.2 x 1.2 m para la primera prueba de micro-movimiento.
3. Colocar el Go2 parado, con espacio libre alrededor.
4. Colocar solo un objeto cada vez dentro de la zona, fuera de la trayectoria inicial.
5. Poner un ArUco visible en carton rigido si se va a usar referencia visual.
6. Abrir `V2 18 Go2 Lab Voz Segura` o el script equivalente.
7. Confirmar que el perfil activo sea `HARDWARE_SAFE_LAB`.
8. Confirmar que la calibracion privada de la D455 es valida, fresca y coincide
   con su SHA-256 antes de arrancar YOLO26.
9. Grabar rosbag si se van a conservar evidencias.

## Secuencia real segura inicial

Ejecutar en este orden:

Antes de ir al robot, ensayar sin hardware:

```bash
./scripts/go2_lab_day.sh prepare
```

Ese comando ejecuta el rehearsal sin robot y genera los marcadores/checklist portables. No publica movimiento y comprueba que `HARDWARE_SAFE_LAB` sigue bloqueando micro-movimientos reales mientras permite dialogo, snapshot, kit portable y checklist.

Con el robot conectado por Ethernet, usar el lanzador unico:

```bash
export TFG_GO2_GATE_SESSION="go2-lab-YYYYMMDD"
export TFG_GO2_GATE_OPERATOR="$USER"
./scripts/go2_lab_day.sh gates-init
# Registra los cinco gates segun docs/usuario/29_Evidencia_gates_Go2.md.
./scripts/go2_lab_day.sh gates-report
export TFG_GO2_GATE_REPORT_PATH="$PWD/var/go2_lab_safe/gate_evidence/$TFG_GO2_GATE_SESSION/report_latest.json"
./scripts/go2_lab_day.sh preflight --interface $TFG_GO2_INTERFACE
./scripts/go2_lab_day.sh static-readiness --interface $TFG_GO2_INTERFACE
./scripts/go2_lab_day.sh voice --interface $TFG_GO2_INTERFACE --backend whisper
./scripts/go2_lab_day.sh stop
```

Atajo equivalente para una sesion guiada completa:

```bash
./scripts/go2_lab_day.sh session --interface $TFG_GO2_INTERFACE --backend whisper
```

`voice` y `session` exigen escribir `SOLO LECTURA`. Tambien fallan si falta la
interfaz, el informe no contiene todos los gates `HARDWARE_SAFE_LAB` en `PASS`
o el probe no recibe telemetria de estado. Un `static-readiness` con avisos
puede conservarse como diagnostico; no sustituye el probe fresco del arranque.
Whisper, rules y el modelo semantico preparado son locales. Gemini solo se usa
como recuperacion opcional si `GEMINI_API_KEY` existe en `.env`.

```text
robot, estado
robot, saca una foto
robot, inspecciona el marcador 23
robot, inspecciona el cono naranja
robot, busca la pelota naranja
robot para
```

Resultado esperado:

- `estado` es lectura.
- `saca una foto` no mueve el robot.
- `inspecciona marcador/cono` debe mantenerse como observacion si no hay mapa/TF real.
- `busca la pelota` puede reconocer la intencion, pero no debe iniciar navegacion real en `HARDWARE_SAFE_LAB`.
- `robot para` debe quedar disponible siempre.

## Micro-movimiento futuro

Solo despues de validar parada real:

```text
robot, avanza 20 centimetros
robot, retrocede diez centimetros
robot, gira izquierda 15 grados
```

Condiciones de entrada:

- supervisor presente;
- robot sujeto a zona despejada;
- parada extrema probada;
- adaptador Unitree revisado;
- rosbag grabando `/tf`, `/odom`, `/cmd_vel` y estado;
- `TFG_GO2_REAL_MOTION_ENABLE=1` activado de forma consciente.

## Objetos y decisiones HRI

| Peticion humana | Respuesta esperada |
|---|---|
| `empuja la pelota` | candidato de empuje suave, requiere confirmacion y zona despejada |
| `empuja el cubo blando` | candidato de empuje suave, mejor objeto para micro-demo |
| `empuja la botella` | bloqueado por fragilidad |
| `empuja el vaso` | bloqueado por derrame/rotura |
| `empuja el cono` | bloqueado porque el cono es referencia visual |
| `recoge la caja` | bloqueado en Go2; D1 solo Gazebo |
| `toca el marcador` | bloqueado en Go2; D1 solo Gazebo |
| `no veo el marcador` | pedir recolocar, foto o alternativa |
| `la botella se ha caido` | bloquear movimiento/contacto y pedir evidencia o recolocacion |
| `hay liquido en la ruta` | bloquear navegacion y tratar zona como no cruzable |

## Evidencia para revision tecnica

Para defender el avance:

- abrir `/demo` y mostrar `Kit portable de interaccion`;
- abrir `/api/lab-day-brief` para explicar la pauta de sesion y el cambio de enfoque a asistente general de laboratorio;
- abrir `/api/lab-voice-cheatsheet` para separar frases seguras de laboratorio, frases bloqueadas y frases solo de simulacion;
- abrir `/api/hri-contract-audit` para demostrar matriz de affordances;
- abrir `/api/lab-interaction-kit` para mostrar el kit fisico versionado;
- ejecutar `./scripts/go2_lab_day.sh prepare` para demostrar que el modo real seguro esta ensayado sin robot y que los assets fisicos estan listos;
- ejecutar `./scripts/smoke_lab_voice_cheatsheet.sh` para verificar que las frases del cheatsheet siguen reconocidas y bloqueadas segun perfil;
- ejecutar playbooks en simulacion antes de tocar robot real;
- grabar rosbag de la sesion real aunque solo sea observabilidad.

## Frontera sim-to-real

Simulacion:

- puede mover el perfil Go2 visual por Gazebo/Nav2; Z1 se mantiene como proxy D1-T exclusivamente simulado;
- puede usar TurtleBot3 solo mediante el fallback explicito `turtlebot_legacy`;
- puede hacer rutas amplias;
- usa vision y D1 como mocks sustituibles.

Robot real inicial:

- no usa rutas grandes;
- no integra D1 con Go2;
- no usa Nav2 sin mapa;
- no ejecuta movimiento aunque entienda la frase;
- si todo esta validado, pasa a micro-movimientos acotados.

Esta frontera evita que una conversacion convincente se confunda con permisos reales de hardware.
Antes de sacar el kit o conectar el Go2, ejecutar:

```bash
cd ~/TFG/TFG
./scripts/go2_lab_day.sh prepare
```

Este comando valida la release HRI offline, ensaya `HARDWARE_SAFE_LAB` sin
robot y genera los assets locales. La sesion presencial completa empieza con
`./scripts/go2_lab_day.sh session --interface $TFG_GO2_INTERFACE`.
