# Next Goal HRI Voz Y Percepcion

Fecha: 2026-07-08
Entorno objetivo: Ubuntu nativo, ROS2 Humble, CycloneDDS, NVIDIA RTX 4060 Laptop GPU

## Estado De Partida

La rama `feature/environment-discovery-hri` ya contiene:

- `SemanticInterpreter` como capa no actuante para estructurar lenguaje natural;
- backend `cloud_gemini` opcional con fallback a `rules`;
- `unknown_intent` tratado como aclaracion, no como emergencia;
- inventario perceptivo con bloqueo de movimiento si no hay validacion espacial;
- watchdog GPU visible desde el Centro de Control;
- smoke grafico del Centro de Control aislado en `ROS_LOCALHOST_ONLY=1`;
- endpoint `/api/asr/status` para comprobar si el ASR esta listo sin cargar modelos.
- script `prepare_faster_whisper_asr.sh` para auditar o precachear un modelo
  local de ASR antes de la demo. Por defecto no descarga; `--execute` es
  obligatorio para preparar el modelo y genera `var/asr/faster_whisper_local.env`.
- panel de inventario que muestra cuantos objetos tienen movimiento validado y
  el motivo visible cuando un objeto queda limitado a observacion.
- dialogo HRI que distingue entre objeto observado y objetivo movible: si falta
  validacion espacial, bloquea acercamiento y ofrece foto, inspeccion sin contacto
  o repetir reconocimiento.
- Centro de Control con motivo HRI visible en cada turno bloqueado, separado del
  resumen general de seguridad y persistente tras limpiar candidatos ROS.
- Estado ASR visible con tono operativo en el panel HRI: offline listo, revisar
  release o no disponible, sin cargar modelos ni depender de red.
- El estado ASR muestra tambien causa operativa legible: modelo local OK, ruta
  inexistente, paquete ausente o modelo no local bloqueado por contrato offline.
- Resumen de runtime con duracion visible desde `started_at`, para que un
  arranque largo de Gazebo/Nav2 no parezca bloqueo silencioso.
- Durante transiciones, el resumen de siguiente accion muestra el ultimo evento
  reciente del supervisor (`Paso: Ejecutando arranque`, `Paso: Runtime listo`,
  etc.) en vez de quedarse en un mensaje generico.
- El supervisor convierte hitos estables de `start.log` en eventos visibles:
  paquetes ROS preparados, Gazebo listo, cadena `cmd_vel_safe`, Nav2 operativo,
  build/arranque del gateway y demo lista.
- El smoke headless del Centro de Control valida que esos hitos llegan por
  `/api/control/events` durante un arranque real antes de aceptar el runtime.
- El mismo smoke captura `/api/control/resources` y exige schema/politica segura
  de GPU/RAM: observabilidad local, sin `gpu-reset` y sin dependencia cloud.
- `smoke_perception_inventory.sh` valida ya el contrato vivo de inventario:
  `/api/perception/inventory`, `/api/environment`, objetivo validado por LiDAR
  y bloqueo de deteccion solo visual para movimiento.
- `smoke_semantic_gemini_config.sh` valida el backend `cloud_gemini` sin red:
  sin `GEMINI_API_KEY` cae a `rules_fallback`; con clave falsa se comprueba la
  peticion Gemini Structured Outputs y que el candidato no puede publicar ROS ni
  llamar a `TaskManager`.
- `smoke_semantic_gemini_live.sh --require-key` valida la clave real desde
  `.env` con una unica llamada. Si Gemini devuelve cuota/RPM/alta demanda, el
  smoke acepta `rules_fallback` seguro; `--require-cloud` fuerza que la llamada
  real responda como `cloud_gemini`.
- La politica runtime es `rules-first`: con `TFG_SEMANTIC_BACKEND=cloud`,
  Gemini solo se llama si rules devuelve `unknown`, `needs_clarification`,
  ambiguedad o baja confianza. Frases claras como `robot estado` no consumen
  RPM.
- El flujo de comando real (`/api/text-command` y `/api/audio-command`) expone
  `semantic_recovery`: indica si una frase `unknown` fue recuperada por
  `SemanticInterpreter` o ayuda de voz, que frase canonica se reparseo y que
  backend la propuso. La recuperacion minima configurable es
  `VOICE_GATEWAY_SEMANTIC_INTERPRETER_RECOVERY_MIN_CONFIDENCE=0.80`.
- `/api/dialogue-turn` reutiliza el candidato `semantic_interpreter` ya adjunto
  para recuperar el turno y evita una segunda llamada Gemini para la misma
  frase. Esto mantiene viable el modo cloud con limites bajos de RPM.
- Se puede preparar una lista de modelos con
  `VOICE_GATEWAY_SEMANTIC_INTERPRETER_GEMINI_MODELS`. Si un modelo devuelve
  `429`, `503` o timeout, queda en backoff y el siguiente modelo configurado se
  intenta antes de caer a `rules_fallback`.
- Se puede poner delante un `local_model` prearrancado en loopback para reservar
  Gemini como recuperacion final cuando el limite de RPM sea bajo. El gateway
  acepta endpoints `127.0.0.1`, `localhost` o `::1` en formatos `openai_chat`,
  `ollama_chat` o `llama_completion`; no arranca, descarga ni llama endpoints
  externos como backend local.
- `smoke_semantic_local_model_config.sh` valida esa cadena sin red ni modelo
  real: servidor falso loopback, frase clara resuelta por `rules`, frase ambigua
  recuperada por `local_model`, Gemini no intentado y endpoint externo bloqueado.
- `validate_hri_offline_release.sh` incluye ese smoke como paso
  `semantic_local_model`, de modo que el fallback local se valida dentro del gate
  offline antes de preparar simulacion o robot real.
- El mismo gate ejecuta tambien `smoke_asr_readiness.sh` y
  `smoke_gpu_watchdog.sh`: ASR queda validado sin descargas en runtime y la
  telemetria de recursos confirma politica segura sin `gpu-reset`.
- El smoke `smoke_semantic_gemini_config.sh` tambien queda dentro del gate
  offline: valida fallback sin clave y peticion con JSON Schema mediante clave
  falsa, sin llamada real ni consumo de cuota.
- El Centro de Control expone el ultimo `validate_hri_offline_release.sh` como
  `release_gate` en `/api/control/state` y lo resume en la cabecera como
  `Release PASS`, para que el operador sepa si el cierre offline esta verde
  antes de arrancar simulacion o preparar robot real.
- Tambien expone el ultimo `go2_lab_static_readiness.sh` como `go2_readiness`
  en `/api/control/state` y lo resume en la cabecera como `Go2 WARN/PASS`, sin
  enviar movimiento real ni hacer probes desde la UI.
- El Centro de Control carga `~/TFG/TFG/.env` si existe. Para Gemini opcional,
  copiar `.env.example` a `.env`, poner `TFG_SEMANTIC_BACKEND=cloud` y definir
  `GEMINI_API_KEY`. Ese fichero esta ignorado por Git.
- El panel HRI del Centro de Control muestra tambien el estado Gemini/API:
  proveedor, modelo, timeout, si hay `GEMINI_API_KEY`, fallback y backoff por
  limite de frecuencia o alta demanda. La UI conserva la lista de modelos
  preparados en el tooltip del estado cloud para diagnosticar rapido si el
  sistema esta usando el modelo primario o esperando recuperacion. Sigue siendo
  observabilidad; el backend no puede ejecutar ROS.
- El Centro de Control expone el test tecnico `go2_static_readiness`, que ejecuta
  `scripts/go2_lab_static_readiness.sh --no-preflight --no-ping --no-probe`
  desde el allowlist de pruebas. Es una auditoria de solo lectura para preparar
  sim-to-real y generar evidencia sin activar movimiento real ni depender de
  que las IPs del Go2 respondan en ese momento.
- Ese test recoge como artefacto estructurado el `summary.txt` generado bajo
  `var/go2_lab_safe/static_readiness_*`: `status`, `pass`, `warn`, `fail`,
  entorno ROS y politica de movimiento bloqueado, ignorando rutas fuera del
  arbol seguro de evidencias Go2.

## Objetivo Del Siguiente Goal

Cerrar el bucle de uso por voz para simulacion y preparacion sim-to-real:

```text
microfono o texto
  -> ASR local/cloud opcional
  -> SemanticInterpreter validado
  -> grafo HRI y affordances
  -> SafetySupervisor
  -> TaskManager / ROS2
  -> action_state real
  -> respuesta hablada local
  -> evidencia en Centro de Control
```

El resultado debe ser usable por una persona no experta sin memorizar comandos
exactos, pero sin convertir el robot en un sistema gobernado por un LLM.

## Principios Cerrados

- Local-first: el sistema debe funcionar sin internet.
- Cloud opcional: solo mejora comprension semantica, nunca parada ni control.
- ASR local recomendado: `faster-whisper` con modelo local preparado antes de la demo.
- TTS local: Piper sigue siendo la unica voz automatica preferente.
- Percepcion local: la camara no se envia a cloud.
- LiDAR/scan valida distancia u ocupacion; no se promete precision 3D fina sin calibracion.
- SafetySupervisor conserva la autoridad final.
- No usar `nvidia-smi --gpu-reset` como parada normal.
- No introducir frameworks nuevos de agentes o Pydantic AI sin prueba minima aislada.

## Trabajo Recomendado

### 1. Preparacion ASR Local

- Mantener `scripts/smoke_asr_readiness.sh` como gate de readiness ASR.
- Usar `scripts/prepare_faster_whisper_asr.sh --model small` como auditoria seca.
- Usar `scripts/prepare_faster_whisper_asr.sh --execute --model small` solo en
  preparacion controlada, nunca durante el runtime de demo.
- Los lanzadores publicos cargan automaticamente
  `var/asr/faster_whisper_local.env` cuando existe; `.env` puede sobrescribirlo.
- Ejecutar `scripts/smoke_asr_local_inference.sh` para validar una inferencia
  CUDA real y el filtro VAD antes de una demostracion.
- En Docker, ejecutar una vez
  `scripts/configure_nvidia_container_toolkit.sh` con credenciales `sudo`; el
  doctor del host falla de forma explicita si Docker no puede exponer la GPU.
- Evitar cualquier descarga en runtime de demo.
- Mantener `VOICE_GATEWAY_FASTER_WHISPER_ALLOW_MODEL_DOWNLOAD=0` por defecto;
  usar `1` solo para preparar/cachear modelos antes de una demo.
- Baseline validada en RTX 4060 con `small`, CUDA y `float16`: aproximadamente
  1.1 segundos incluyendo carga para una muestra corta sintetica. Repetir el
  smoke tras cambios de driver, modelo o imagen Docker.

### 2. Bucle Voz HRI Minimalista

- Mantener un corpus pequeno y representativo.
- Cubrir solo clases de uso reales: escanear, estado, acercarse, foto, inspeccionar,
  parar, confirmar, cancelar y pedir capacidades.
- No ampliar cientos de frases sin evidencia.
- Priorizar recuperacion segura: aclarar, preguntar, bloquear o proponer escaneo.

### 3. Centro De Control Como Producto

- Mostrar en el primer flujo visible:
  - ASR activo y readiness;
  - backend semantico activo;
  - accion ROS actual;
  - objetos detectados;
  - bloqueo o motivo de no movimiento;
  - GPU/RAM;
  - boton rojo persistente.
- Mantener JSON tecnico plegado o en paneles secundarios.

### 4. Percepcion Y Validacion Espacial

- Consolidar `/api/perception/inventory` como fuente de UI.
- Seguir bloqueando movimiento hacia objetos visual-only en hardware.
- Medir candidatos de vision por evidencia local: YOLO26, YOLO-World, D-FINE u otros.
- Evaluar Roboflow Supervision como adaptador ligero de postprocesado 2D
  (`sv.Detections`, ByteTrack/BoT-SORT, anotadores y zonas de imagen) si reduce
  codigo especifico de modelo. No convertirlo en dependencia obligatoria hasta
  medir latencia, CPU/RAM, estabilidad de IDs y compatibilidad con el contrato
  `/api/perception/inventory`. La decision queda acotada en
  `docs/architecture/12_supervision_perception_adapter.md`.
- No sustituir el runtime por un modelo nuevo sin benchmark reproducible.

### 5. Cloud Semantico Opcional

- Evaluar `cloud_gemini` solo con corpus pequeno y coste/latencia medidos.
- Mantener timeout corto y fallback a `rules`.
- No enviar imagen, rosbag, mapas privados ni telemetria extensa.

## Criterio De Aceptacion

Antes de considerar cerrado el siguiente goal:

```bash
git diff --check
.venv/bin/python -m pytest -q --maxfail=1 tests/test_voice_gateway_api.py tests/test_control_center.py
./scripts/validate_hri_offline_release.sh
./scripts/smoke_asr_readiness.sh
./scripts/smoke_semantic_local_model_config.sh
./scripts/smoke_tfg_control_center.sh
./scripts/smoke_perception_inventory.sh
./scripts/smoke_gpu_watchdog.sh
./scripts/smoke_v2_desktop_launchers.sh --installed
```

Si se toca simulacion grafica:

```bash
DISPLAY=:0 WAYLAND_DISPLAY=wayland-0 XDG_RUNTIME_DIR=/run/user/1000 \
  ./scripts/smoke_tfg_control_center_graphical.sh
```

## No Hacer En Esta Fase

- No reescribir el gateway.
- No meter un LLM local pesado como dependencia obligatoria.
- No depender de API cloud para una demo critica.
- No aceptar `unknown_intent` como parada o abort por defecto.
- No prometer agarre fino con LiDAR 2D.
- No mezclar cambios de la rama Windows archivada sin review por piezas.
- No cambiar CycloneDDS por Zenoh como default sin medicion de red real.
