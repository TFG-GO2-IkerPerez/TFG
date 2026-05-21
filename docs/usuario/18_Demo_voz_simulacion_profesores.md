# Demo de voz con TurtleBot/Nav2 para reunion

## Objetivo

Demostrar graficamente, compartiendo pantalla en la llamada, que el sistema ya tiene una cadena HRI conectada a simulacion ROS real. La pantalla web no es la simulacion principal: es el panel de voz, previsualizacion y confirmacion. La ejecucion visible se ve en `RViz2` y `Gazebo` con TurtleBot3/Nav2.

```text
microfono o texto
-> FastAPI voice_gateway
-> ASR
-> parser de intencion
-> supervisor de seguridad
-> confirmacion humana
-> task_manager
-> adaptador ROS HRI -> TurtleBot/Nav2
-> RViz2/Gazebo
-> trazas y reporte
```

La demo no mueve hardware real. Sirve para ensenar el contrato de acciones que luego se conectara a Go2, ArUco, MoveIt y D1 cuando el robot este disponible.

Ventanas que deben estar abiertas:

```text
http://127.0.0.1:8000/demo
RViz2
Gazebo
```

El panel web muestra:

- texto reconocido por microfono;
- intencion robotica prevista;
- parametros extraidos;
- decision de seguridad;
- boton explicito para confirmar y ejecutar;
- payload tecnico y actividad reciente.

RViz2/Gazebo muestran:

- TurtleBot3;
- mapa/TF/odom segun Nav2;
- objetivo `NavigateToPose`;
- movimiento por `/cmd_vel` o Nav2;
- marcador de demo `/tfg/sim_demo/markers`.

## Donde hacerla

Ruta recomendada para casa si tienes la Ubuntu nativa encendida:

- Ubuntu 22.04 nativo.
- Ejecutar `run_voice_nav2_demo.sh` desde el escritorio Ubuntu local.
- Compartir pantalla con navegador + RViz2 + Gazebo.

Ruta de contingencia si solo tienes Windows:

- Windows + Docker Desktop.
- `run_voice_demo.ps1` para validar HRI y panel, pero sin RViz/Gazebo real.
- Esta ruta sirve para desarrollar voz, no como demo principal a profesores si quieres ensenar simulacion.

## Lanzamiento recomendado en Ubuntu

Desde el escritorio Ubuntu local:

```bash
cd ~/TFG/TFG
./scripts/run_voice_nav2_demo.sh --backend whisper
```

Esto arranca:

1. Gazebo + TurtleBot3 + Nav2.
2. RViz2.
3. `voice_orchestrator`.
4. `turtlebot_hri_adapter`.
5. Voice Gateway en Docker host-network.
6. Navegador en `http://127.0.0.1:8000/demo`.

El lanzador no debe considerarse correcto solo porque abra ventanas. Antes de declarar `[PASS] Demo lista`, verifica que:

- TurtleBot3 existe dentro de Gazebo;
- `/odom` publica datos;
- Gazebo esta suscrito a `/cmd_vel`;
- el perfil local de CycloneDDS esta activo;
- el gateway HTTP responde.

En maquinas lentas, el spawn oficial de Nav2 puede agotar su timeout inicial. El script contempla ese caso y hace un respawn controlado hasta que `/odom` y `/cmd_vel` queden operativos.

Para parar:

```bash
./scripts/stop_voice_nav2_demo.sh
```

Para validar que una orden realmente mueve el robot simulado:

```bash
./scripts/smoke_voice_nav2_motion.sh
```

El smoke envia `robot, avanza medio metro` al gateway, lee `/odom` antes y despues, y falla si el desplazamiento no es medible.

## Carpeta de escritorio `V2 visualizacion`

Para la reunion, la ruta mas simple es instalar los accesos directos preparados:

```bash
cd ~/TFG/TFG
./scripts/install_v2_visualizacion_desktop.sh
```

Tambien puede lanzarse con:

```bash
make voice-nav2-desktop
```

Esto crea `~/Desktop/V2 visualizacion` con:

- `00 Lanzar demo Voz Nav2`: arranca panel, Gazebo, RViz2, Nav2 y adaptador HRI.
- `01 Abrir panel voz`: abre `http://127.0.0.1:8000/demo`.
- `02 Smoke movimiento`: verifica que una orden llegue hasta Gazebo y cambie `/odom`.
- `03 Parar demo`: cierra Docker, Gazebo, RViz2, Nav2 y procesos auxiliares.
- `04 Abrir logs`: abre `var/voice_nav2_demo/latest`.
- `05 Estado ROS demo`: muestra servicios, topicos y estado publicado por el adaptador.

Orden recomendado durante la presentacion:

1. abrir `00 Lanzar demo Voz Nav2`;
2. esperar literalmente a `[PASS] Demo lista`;
3. abrir o traer al frente navegador, Gazebo y RViz2;
4. usar el panel de voz;
5. si algo no se ve, ejecutar `02 Smoke movimiento`;
6. cerrar con `03 Parar demo`.

Si solo quieres validar sin abrir GUI:

```bash
./scripts/run_voice_nav2_demo.sh --backend mock --headless --no-browser
```

## Lanzamiento rapido en Windows

```powershell
cd C:\TFG\TFG
.\scripts\run_voice_demo.ps1
```

El script:

1. levanta `ros-mock-stack`,
2. levanta `voice-gateway-mock`,
3. ejecuta la campania `professor_voice_demo`,
4. abre `http://127.0.0.1:8000/demo`,
5. deja el informe en `var/mock_reports/latest.json`.

Esta ruta no abre RViz/Gazebo. Es util para validar el contrato, pero la demo visual completa debe hacerse en Ubuntu.

Para no abrir navegador:

```powershell
.\scripts\run_voice_demo.ps1 -NoBrowser
```

### Modo micro real local en Windows

```powershell
.\scripts\run_voice_demo.ps1 -Backend whisper
```

Este modo mantiene la misma pantalla visual, pero el boton de microfono usa `faster-whisper` dentro del contenedor. La primera ejecucion puede tardar mas porque descarga o prepara el modelo. La campania automatica usada para precargar actividad es `professor_visual_demo_text`, porque los audios sinteticos del runner solo son validos para `mock`.

### Modo OpenAI opcional

```powershell
$env:OPENAI_API_KEY="<clave>"
.\scripts\run_voice_demo.ps1 -Backend openai
```

Este modo usa `VOICE_GATEWAY_TRANSCRIBER=openai` y el modelo indicado por `VOICE_GATEWAY_OPENAI_TRANSCRIBE_MODEL`. Si no hay clave, red o cuota, no es bloqueo del TFG: vuelve a `mock` o `whisper`.

Para parar:

```powershell
.\scripts\down_tfg_stack.ps1
```

## Lanzamiento rapido en Ubuntu

```bash
cd ~/TFG/TFG
bash ./scripts/run_voice_demo.sh
```

Este comando es equivalente a la ruta Windows y solo valida HRI. Para la reunion con RViz/Gazebo usa:

```bash
./scripts/run_voice_nav2_demo.sh --backend whisper
```

## Contrato de acciones actual

Endpoint:

```text
http://127.0.0.1:8000/api/action-contract
```

Acciones ya contempladas:

- `stop`: parada de sistema.
- `move_forward`, `move_backward`, `turn_left`, `turn_right`: movimiento basico acotado.
- `go_to_pose`: objetivo de navegacion, futuro `Nav2 NavigateToPose`.
- `return_home`: vuelta al origen.
- `take_snapshot`: captura de camara, accion de solo lectura.
- `approach_marker`: aproximacion a marcador ArUco.
- `inspect_marker`: inspeccion asociada a marcador y futuro brazo/MoveIt.
- `arm_ready`, `arm_stow`, `gripper_open`, `gripper_close`: acciones basicas de brazo.
- `status`: estado del sistema.

Politica de seguridad:

- comando desconocido: bloqueado;
- movimiento largo: confirmacion o bloqueo segun distancia;
- navegacion autonoma: confirmacion humana;
- brazo: confirmacion humana;
- camara/snapshot: permitido por ser lectura;
- stop: permitido siempre.

## Flujo de uso en la reunion

1. Abre el lanzador de escritorio `TFG Voz + Nav2 Demo` o ejecuta `./scripts/run_voice_nav2_demo.sh --backend whisper`.
2. Espera a que aparezcan Gazebo, RViz2 y el navegador.
3. En el panel web, manten pulsado el boton de microfono y di una frase.
4. Comprueba en pantalla el texto reconocido.
5. Comprueba la accion prevista y los parametros.
6. Pulsa `Confirmar y ejecutar en simulador`.
7. Mira RViz/Gazebo para ver el movimiento o el objetivo.

Nota practica de audio:

- el navegador debe estar abierto en el escritorio Ubuntu con `http://127.0.0.1:8000/demo`;
- si abres el panel desde Windows contra la IP de Ubuntu, el navegador puede bloquear el microfono por no ser un contexto seguro;
- al dar permiso de microfono, el panel muestra el dispositivo elegido por el navegador;
- si quieres usar un micro concreto, seleccionalo en la configuracion de sonido de Ubuntu o en el selector de permisos del navegador antes de grabar.

## Campania de demo

Nombre:

```text
professor_voice_demo
```

Incluye:

- estado inicial,
- snapshot frontal,
- navegacion a `x=1, y=2` bloqueada hasta confirmar,
- navegacion confirmada,
- aproximacion a ArUco 23,
- inspeccion de ArUco 23,
- vuelta al origen,
- stop por audio mock.

Ejecutar solo la campania:

```powershell
.\scripts\run_mock_scenarios.ps1 -Campaign professor_voice_demo
```

Para backends de micro real o cloud, usar la variante sin audio sintetico:

```powershell
.\scripts\run_mock_scenarios.ps1 -Campaign professor_visual_demo_text
```

## Backends de voz

### Camino estable de demo

- `VOICE_GATEWAY_TRANSCRIBER=faster_whisper`: recomendado para hablar por microfono sin depender de API cloud.
- `VOICE_GATEWAY_TRANSCRIBER=mock`: permite probar el flujo completo sin micro real.

Parametros utiles de `faster_whisper`:

- `VOICE_GATEWAY_FASTER_WHISPER_MODEL=small`: equilibrio razonable para demo en CPU.
- `VOICE_GATEWAY_FASTER_WHISPER_VAD_FILTER=1`: filtra silencios y reduce basura en frases cortas.
- `VOICE_GATEWAY_FASTER_WHISPER_BEAM_SIZE=5`: mejora reconocimiento a costa de algo mas de latencia.
- `VOICE_GATEWAY_FASTER_WHISPER_INITIAL_PROMPT`: contexto de comandos roboticos en espanol para reducir errores de transcripcion.

### Camino cloud opcional

- `VOICE_GATEWAY_TRANSCRIBER=openai`
- `OPENAI_API_KEY=<clave>`
- `VOICE_GATEWAY_OPENAI_TRANSCRIBE_MODEL=gpt-4o-mini-transcribe`

Este backend usa la API de transcripcion de OpenAI. No es obligatorio para la reunion. Si falla por red, cuota o credenciales, la demo vuelve a `mock` o `faster_whisper`.

### Cuenta y API key

ChatGPT Plus no incluye automaticamente acceso a la API de OpenAI. Para usar `-Backend openai` necesitas una API key de <https://platform.openai.com/> con billing/creditos activos. Si no quieres pagar API, usa `-Backend whisper`.

El archivo local para pegar claves es:

```text
C:\TFG\TFG\.env
```

En Ubuntu sera:

```text
~/TFG/TFG/.env
```

Ese archivo no se sube a Git. La plantilla versionada es `.env.example`.

## Estrategia de modelos 2026-05-21

El stack no debe fijarse a un unico nombre de modelo porque OpenAI, Google y otros proveedores estan cambiando rapido sus familias de audio.

Decision actual:

- demo grafica: `mock`, siempre reproducible;
- micro real local: `faster_whisper`;
- cloud HTTP opcional: OpenAI transcribe configurable con `VOICE_GATEWAY_OPENAI_TRANSCRIBE_MODEL`;
- streaming futuro: OpenAI Realtime o Gemini Live, siempre como proveedor de transcripcion/intencion, nunca como actuador directo;
- salida hacia robot: siempre pasa por `intent_parser`, `safety_supervisor` y `task_manager`.

Snapshot de modelos a vigilar segun disponibilidad de cuenta en mayo de 2026:

- OpenAI: modelos de transcripcion HTTP compatibles con la API, familias `gpt-realtime*`, familias `gpt-audio*`, `gpt-4o-mini-transcribe` y `gpt-4o-transcribe`.
- Gemini: Gemini Live de baja latencia, Gemini Flash Live y nuevas generaciones Flash/Live disponibles por cuenta.
- Local/offline: `faster-whisper` sigue siendo la ruta de contingencia mas controlable para demo y laboratorio.

Si se actualiza el proveedor, el cambio correcto es anadir un backend nuevo de ASR/LLM que devuelva texto o JSON validado. No se debe conectar un modelo realtime directamente a comandos de movimiento.

Referencias publicas a revisar antes de cambiar proveedor:

- OpenAI models: <https://platform.openai.com/docs/models>
- OpenAI speech-to-text: <https://platform.openai.com/docs/guides/speech-to-text>
- OpenAI realtime transcription: <https://platform.openai.com/docs/guides/realtime-transcription>
- Vertex AI/Gemini models: <https://docs.cloud.google.com/vertex-ai/generative-ai/docs/models>

## Guion visual de reunion

Antes de empezar:

1. Ejecuta `./scripts/run_voice_nav2_demo.sh --backend whisper` en Ubuntu local.
2. Coloca en pantalla navegador, RViz2 y Gazebo.
3. Ten abierto `/api/action-contract` en otra pestana si quieres ensenar el contrato.

Secuencia recomendada:

1. Di "robot, estado" y ensena que se reconoce texto sin movimiento.
2. Di "robot, avanza medio metro", revisa la intencion y pulsa ejecutar; Gazebo debe mostrar movimiento por `/cmd_vel`.
3. Di "robot, navega a x 1 y 2", revisa `go_to_pose` y pulsa ejecutar; RViz/Nav2 debe recibir objetivo.
4. Di "robot, vuelve al origen", confirma y observa la vuelta.
5. Di "robot, acercate al marcador aruco 23", explica que hoy el marcador es simulado y luego vendra de ArUco real.
6. Di "robot para" para cerrar con una orden segura.

## Guion para explicar a profesores

1. "Hoy no estoy usando el robot real; estoy ensenando la capa HRI conectada a una simulacion ROS con TurtleBot3/Nav2."
2. "La voz entra por navegador/FastAPI, se transcribe y se convierte en una accion de alto nivel."
3. "Antes de ejecutar, el sistema muestra el texto reconocido, la accion interpretada y la decision de seguridad."
4. "Nada autonomo se ejecuta sin confirmacion humana desde el panel."
5. "Al confirmar, el comando entra en ROS y el adaptador lo traduce a `/cmd_vel` o a `NavigateToPose` de Nav2."
6. "Cada orden deja trazas, metricas y reporte JSON para poder auditar lo que paso."
7. "El siguiente paso con robot sera sustituir TurtleBot3 por Go2 y conectar ArUco/MoveIt/D1 manteniendo el mismo contrato."

## Que no prometer

- No decir que el brazo D1 ya se mueve.
- No decir que Nav2 ya gobierna el Go2 real.
- No decir que ArUco real ya cierra el lazo con el brazo.
- No decir que el modelo cloud es obligatorio.

La promesa realista es: el contrato HRI, la seguridad, la confirmacion humana y la conexion a simulacion ROS/Nav2 ya estan preparados para conectar hardware cuando haya acceso estable al laboratorio.

## Si Gazebo/RViz no se mueven

Diagnostico rapido:

```bash
cd ~/TFG/TFG
./scripts/smoke_voice_nav2_motion.sh
ros2 topic info /cmd_vel
ros2 topic echo --once /odom
ros2 topic echo --once /tfg/sim_demo/status
```

Interpretacion:

- si el panel reconoce voz pero `/tfg/sim_demo/status` no cambia, falla el puente HRI hacia ROS;
- si el estado cambia pero `/cmd_vel` no tiene suscriptores, Gazebo no tiene robot activo;
- si `/cmd_vel` tiene suscriptor pero `/odom` no cambia, falla el plugin de control del robot;
- si `/odom` cambia pero no lo ves, el problema esta en la camara/vista de Gazebo o en RViz, no en el backend.
