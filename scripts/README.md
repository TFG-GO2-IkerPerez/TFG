# Scripts del proyecto

Este directorio contiene entrypoints publicos y utilidades internas. La carpeta
esta intencionadamente mantenida compatible: muchos documentos, iconos de
escritorio y smokes llaman a rutas como `scripts/run_voice_nav2_demo.sh`.

## Entrada Pre-Laboratorio Go2

La interfaz canonica es `./scripts/tfg_control_center.sh` o `V2 00 Centro de
Control`. Para una sesion conectada pero no actuante, el comando canonico es:

```bash
export TFG_GO2_INTERFACE=<interfaz-ethernet-del-go2>
./scripts/go2_lab_day.sh session --interface "$TFG_GO2_INTERFACE" --backend whisper
```

Exige confirmacion humana de solo lectura, informe `HARDWARE_SAFE_LAB` completo
y telemetria fresca; conserva `TFG_GO2_REAL_MOTION_ENABLE=0` y
`TFG_GO2_COMMAND_TRANSPORT=audit_log`. `V2 18 Go2 Lab Voz Segura` invoca esa
misma sesion sin saltar la confirmacion. `V2 20 Go2 Lab STOP` cierra la sesion.
`V2 05 PARADA SOFTWARE` ejecuta el abort/frenado software y no es una parada
fisica homologada. La progresion a micro-movimientos sigue pendiente de
aprobacion presencial del command-set/firmware, HMAC, gates, telemetria y
validacion fisica. Ver
[estado pre-laboratorio](../docs/status/11_pre_laboratory_state_2026-07-14.md).

La voz local usa `faster-whisper` con modelo preparado fuera de runtime y Piper
para TTS. Rules es la primera ruta semantica; Qwen v8 solo propone candidatos
no actuantes y Gemini solo puede recuperarse desde `.env` mediante
`GEMINI_API_KEY`, que nunca se versiona.

## Entry points publicos

Usar estos como comandos estables:

- `tfg_control_center.sh`: entrada grafica principal para simulacion, robot real seguro y panel tecnico.
- `tfg_ubuntu_workstation.sh`: orquestador caliente de workstation Ubuntu.
- `run_voice_nav2_demo.sh`: demo HRI con voz/texto, Gazebo, Nav2 y RViz2.
- `stop_voice_nav2_demo.sh`: parada ordenada de la demo de simulacion.
- `emergency_stop_sim.sh`: parada extrema logica de simulacion.
- `go2_lab_day.sh`: jornada Go2 segura por subcomandos.
- `go2_lab_static_readiness.sh`: auditoria estatica Go2 de solo lectura; desde
  el Centro de Control se ofrece como test tecnico `go2_static_readiness` con
  `--no-preflight --no-ping --no-probe` para preparacion sim-to-real sin
  movimiento ni dependencia de IPs del robot.
- `analyze_go2_offline_capture.sh`: analiza una rosbag Go2 ya capturada desde
  almacenamiento local, sin `rclpy`, red, grafo DDS ni publicaciones. Usa por
  defecto el puntero privado
  `var/go2_lab_capture/static_decoded_bag_latest.txt` y genera el informe
  privado `var/go2_lab_capture/static_observability_analysis_latest.json`.
  Reconoce las variantes vendor con y sin prefijo `/lf` y conserva resultados
  separados cuando una bolsa contiene ambas.
  Acepta `BAG` como primer argumento y `--output RUTA` para otra salida:

  ```bash
  ./scripts/analyze_go2_offline_capture.sh
  ./scripts/analyze_go2_offline_capture.sh /ruta/privada/captura \
    --output var/go2_lab_capture/analisis.json
  ```

  Exige que los flags de movimiento, navegacion, brazo, publicacion supervisada
  y bridge armado esten desactivados. Carga los overlays locales necesarios y
  falla cerrado si falta la bolsa privada o el soporte de tipos. El resultado
  es evidencia historica read-only: no identifica el firmware del Go2, no
  convierte contadores `lost` en fallos actuales, no usa `source_stamp` cero
  para frescura y no autoriza hardware ni movimiento. Omite `LowState.sn`,
  pero conserva metadata tecnica no saneada y marca `public_safe=false`; no se
  debe publicar el JSON fuera de `var/`.
- `go2_lab_day.sh bridge-preflight`: preflight SDK2 estrictamente local. Valida
  informe v2, contenido de evidencias, HMAC, atestacion de telemetria,
  aprobacion del command-set e identidad configurada antes de cargar ROS o SDK2.
  No sustituye `static-readiness`: no consulta el grafo, no abre red y no toca
  el robot.
- `run_go2_lab_safe_voice.sh`: panel voz contra Go2 en modo read-only; exige
  interfaz real, informe `HARDWARE_SAFE_LAB`, confirmacion y telemetria fresca.
- `run_orbital_aruco_base_pose.sh`: valida y, solo con una geometria privada
  medida, publica un candidato read-only `map -> go2_orbital_base` y su health.
  No abre SDK2, no publica control ni reemplaza `base_link` por defecto.
- `probe_go2_observability.sh --require-telemetry`: comprueba muestras reales
  de estado/pose/IMU por ROS o estado por DDS; la camara sola no da readiness.
- `run_go2_command_bridge.sh --preflight-only --sdk2 --armed`: backend del
  comando anterior. Falla cerrado si `go2_bridge.command_bridge` no enlaza
  `ObservedRobotIdentityLatch`; una identidad pseudonima dentro de la aprobacion
  no acredita por si sola que el robot conectado sea el aprobado.
- `stop_go2_lab_safe_voice.sh`: cierre del panel Go2 seguro.
- `validate_hri_offline_release.sh`: gate offline sin robot ni GUI.
- `smoke_tfg_control_center.sh`: smoke headless del Centro de Control, incluyendo start/stop de simulacion, eventos de hitos de arranque y limpieza de procesos.
- `smoke_tfg_control_center_graphical.sh`: smoke desde GNOME para validar apertura nativa de Gazebo/RViz2.
- `validate_lab_discovery_release.sh`: ejecuta scan-first, inventario,
  aclaracion ordinal, navegacion y parada; conserva log, resumen y gate bajo
  `var/control_center/evidence/lab_discovery_release/`.
- `validate_simulation_release.sh`: gate final secuencial sin robot real;
  combina auditorias de repo/Compose, pytest, doctors, voz local real, modelo
  semantico promovido, release HRI, Centro de Control headless, capas de
  seguridad Nav2, ciclo HRI, `lab_discovery`, GUI Gazebo/RViz2 y limpieza
  estricta de procesos, puertos y contenedores. Conserva evidencia bajo
  `var/simulation_release/`; `--headless-only` sirve solo como prevalidacion.
- `smoke_v2_desktop_launchers.sh`: audita los accesos V2 del escritorio Ubuntu y, con `--install`, los reinstala y valida.

La simulacion integrada usa `ROS_LOCALHOST_ONLY=1` por defecto para quedar
aislada de interfaces Unitree y de cambios de red del host. Cada arranque genera
`var/voice_nav2_demo/latest/runtime.env` con su dominio y `CYCLONEDDS_URI`;
smokes, RViz y accesos V2 cargan ese archivo mediante
`source_active_simulation_env.sh`. Los entrypoints Go2 reales no lo reutilizan:
preparan su perfil DDS de laboratorio y desactivan `ROS_LOCALHOST_ONLY`.
- `smoke_semantic_interpreter_contract.sh`: gate offline del contrato `natural_text -> semantic_interpreter_candidate`, con backend `rules`, fallback opcional y frontera no ejecutora.
- `smoke_semantic_local_model_config.sh`: gate sin red del backend `local_model`; levanta un servidor falso en `127.0.0.1` y valida `rules -> local_model -> rules_fallback` sin Gemini ni ROS.
- `prepare_local_semantic_model.sh`: prepara de forma explicita el GGUF local
  fijado por revision y lo registra en Ollama como candidato. Solo escribe un
  contrato bajo `var/semantic/candidates/`; la promocion estricta queda
  reservada a `promote_semantic_model.sh` tras aprobar el holdout.
- `build_semantic_failure_regression.sh`: deriva y sella todos los IDs unicos
  fallidos de un holdout ya consumido. Opcionalmente aplica un contrato de
  overrides explicito y hasheado para migrar expectativas obsoletas sin tocar
  el holdout congelado.
- `activate_guarded_semantic_model.sh`: activa de forma explicita un candidato
  no actuante que no supero exactitud estricta pero si los gates operativos de
  schema, seguridad, categorias criticas, estabilidad, utilidad y procedencia.
  No convierte esa activacion en una promocion estricta. Exige un benchmark
  local actual, ligado al commit limpio, al nombre/ID Ollama/SHA-256 exactos y
  a los hashes de sus entradas; el benchmark protegido usa solo la regresion
  derivada de un holdout ya consumido.
- `run_semantic_training_campaign.sh`: planifica o ejecuta una campana QLoRA
  reproducible sobre `train/dev`, con perfiles versionados, checkpoints y registro de
  candidatos. Nunca consume el holdout ni activa el runtime.
- `semantic_training_campaign.sh`: supervisor `systemd` de sistema para iniciar,
  observar, interrumpir y reanudar la campana y su liberacion sin depender de
  Codex, una terminal o la sesion grafica. Ejecuta como `tfgold`, no usa
  `linger`, conserva checkpoints y no relanza una campana terminada. El guard
  pausa el grupo si se pierde corriente o la GPU alcanza 86 C y lo reanuda al
  recuperar condiciones seguras.
- `tools/run_semantic_release_controller.py`: espera la matriz `dev`, bloquea
  si no existe un ganador, consume el holdout completo una sola vez y promociona
  exclusivamente el artefacto que supera procedencia, seguridad, exactitud,
  estabilidad y latencia. Un holdout parcial nunca se repite automaticamente.
- `start_local_semantic_model.sh` / `stop_local_semantic_model.sh`: precarga o
  libera solo el modelo semantico propio, sin `gpu-reset` ni procesos ROS.
- `smoke_semantic_local_model_live.sh`: inferencia local real con inventario
  acotado y recuperacion completa hasta `mock_runtime`, sin Gemini ni ROS.
- `smoke_semantic_gemini_config.sh`: gate sin red del backend opcional Gemini; valida fallback sin `GEMINI_API_KEY` y request con JSON Schema usando clave falsa.
- `smoke_perception_inventory.sh`: gate offline del inventario perceptivo; valida contratos y endpoints `/api/perception/inventory` + `/api/environment` con LiDAR/fusion como objetivo movible y vision 2D como solo observacion.
- `validate_sim_yolo_observer.sh`: gate vivo, acotado y no actuante del
  observador YOLO de simulacion. Reutiliza el dominio de la simulacion activa,
  correlaciona RGB orbital e imagen anotada, exige una deteccion real y conserva
  snapshot e informe bajo `var/voice_nav2_demo/latest/`. No crea publishers ni
  convierte cajas 2D en posiciones.
- `video_visualizers.sh`: sirve en loopback las camaras orbital, frontal y YOLO
  junto con telemetria ROS/host de solo lectura. `start` levanta solo las
  fuentes ligeras de OBS; `preview` abre visualizadores duplicados exclusivamente
  para inspeccion, no para grabar.
- `video_obs_prepare.sh`: crea copia de seguridad de OBS, inicia el perfil
  persistente `TFG_Production` y reconstruye las 15 escenas de
  `Plan_Maestro_TFG` sin reiniciar la simulacion. Configura 1440p60, NVENC CQP,
  MKV y tres pistas de audio.
- `video_obs_scene.sh`: selecciona por nombre una escena gestionada a traves del
  WebSocket autenticado de OBS.
- `video_preflight.sh`: gate previo a la produccion. Usa
  `--require-obs-live` para exigir perfil, escenas, fuentes y audio; combina
  `--require-live-yolo --require-obs-live` antes de la toma de percepcion.
- `smoke_asr_readiness.sh`: gate offline del ASR; valida `/api/asr/status`, que `mock` esta listo y que `faster-whisper` no local queda bloqueado por defecto para evitar descargas/cache en runtime.
- `prepare_faster_whisper_asr.sh`: prepara o audita un modelo local de
  `faster-whisper` antes de la demo. Por defecto es dry-run; solo descarga con
  `--execute`, escribe `var/asr/faster_whisper_local.env` y deja el runtime con
  `VOICE_GATEWAY_FASTER_WHISPER_ALLOW_MODEL_DOWNLOAD=0`.
- `yolo26_prepare_service.sh`: instala y supervisa como unidad de sistema la
  preparacion fijada de YOLO26. Continua sin terminal, reintenta fallos de red,
  se recupera tras reinicio y no repite el trabajo cuando venv, pesos, lock e
  inferencia CPU de aceptacion estan completos. Mantiene CUDA oculta durante la
  instalacion para no competir con entrenamiento o simulacion.
- `yolo26_runtime_validation_service.sh`: espera de forma persistente a que la
  evaluacion V8 libere la GPU, revalida el entorno fijado, ejecuta inferencia
  CUDA real y los contratos de inventario/fusion. Su estado final diferencia el
  baseline operativo del modelo propio, que permanece bloqueado hasta disponer
  de un dataset real etiquetado y auditado.
- `monitor_tfg_background_jobs.sh`: panel unificado de V8, controlador de
  promocion, preparacion YOLO26, inferencia de aceptacion, GPU y disco. Usa
  `--watch 5` para refresco continuo o `--follow-yolo` para seguir el journal.
- `smoke_asr_local_inference.sh`: ejecuta una inferencia real con el modelo
  local preparado, valida CUDA/float16 y comprueba que VAD descarta ruido tonal.
- `smoke_voice_local_roundtrip.sh`: sintetiza seis ordenes con Piper local,
  las transcribe con `faster-whisper` CUDA y exige que el parser HRI cerrado
  recupere las acciones esperadas, incluida una orden fuera de catalogo. No
  publica ROS ni llama a `TaskManager`; conserva audio, latencia y resultados
  bajo `var/asr/local_voice_roundtrip/`.
- `configure_nvidia_container_toolkit.sh`: instala y configura, con `sudo`, el
  runtime NVIDIA que Docker necesita para exponer la GPU a Whisper.
- `smoke_hri_utterance_eval.sh`: gate offline del corpus de frases no expertas; desde el Centro de Control se lanza como test tecnico y conserva el informe JSON en `var/control_center/evidence/hri_utterance/`.
- `smoke_gpu_watchdog.sh`: gate offline del endpoint `/api/control/resources`; valida RAM/GPU y la politica segura sin `gpu-reset`.
- `benchmark_semantic_interpreters.sh`: benchmark contextual de
  `SemanticInterpreter`; por defecto es offline y usa el grafo/inventario de
  referencia. `--live-models` habilita explicitamente los backends preparados.
  `--guarded-activation-evidence` solo admite `local_model` forzado y crea la
  atestacion hasheada que consume la activacion protegida, sin rotar ni repetir
  el holdout.
- `audit_public_repo.sh`: auditoria previa a abrir el repo a revisores.
- `audit_docs_links.sh`: auditoria de enlaces Markdown internos en `docs/` y `README.md`.
- `export_ubuntu_migration_manifest.sh`: inventario local previo a migrar el host canonico a otro portatil Ubuntu.
- `prepare_ubuntu_migration_source_snapshot.sh`: comando unico para preparar manifiesto fuente, bundle privado verificable, readiness corto y README para el portatil nuevo.
- `accept_ubuntu_migration_target.sh`: comando unico en el portatil nuevo para generar manifiesto target, comparar source-target y ejecutar readiness target.
- `doctor_ubuntu_accelerated_host.sh`: doctor no destructivo para validar un portatil Ubuntu con GPU NVIDIA/RTX y VRAM suficiente.
- `prune_docker_build_cache.sh`: limpieza controlada de Docker BuildKit; por defecto dry-run, no toca imagenes ni volumenes.
- `prepare_agent_toolchain.sh`: prepara venv local de herramientas del agente e indice de contexto opcional con TurboVec.
- `validate_migration_readiness.sh`: gate agregado antes de migrar rama/host; valida Git, docs, auditor publico, scripts, manifest y opcionalmente smokes largos.
- `audit_script_syntax.sh` / `audit_script_syntax.ps1`: sintaxis de scripts shell y PowerShell.
- `install_v2_visualizacion_desktop.sh`: iconos V2 de escritorio Ubuntu.

## Tests y gates sin bloqueo

Para validar el gateway sin levantar ROS ni esperar discovery DDS:

```bash
VOICE_GATEWAY_TRANSCRIBER=mock \
VOICE_GATEWAY_USE_ROS_ORCHESTRATOR=0 \
python -m pytest tests/test_voice_gateway_api.py -ra -vv --maxfail=1 --durations=20
```

Para validar solo la nueva frontera inteligente sin ROS, GUI ni modelos:

```bash
./scripts/smoke_semantic_interpreter_contract.sh
./scripts/smoke_semantic_local_model_config.sh
./scripts/smoke_semantic_gemini_config.sh
./scripts/smoke_asr_readiness.sh
./scripts/smoke_perception_inventory.sh
./scripts/smoke_hri_utterance_eval.sh
./scripts/smoke_hri_semantic_schema.sh
./scripts/benchmark_semantic_interpreters.sh --backend rules --compact
```

Para preparar y validar un candidato semantico local:

```bash
# Dry-run: escribe contrato de candidato/informe, sin descargar ni registrar.
./scripts/prepare_local_semantic_model.sh --json

# Registro explicito de un GGUF candidato ya entrenado. No lo activa.
export TFG_SEMANTIC_CANDIDATE_MODEL="<nombre-candidato>"
./scripts/prepare_local_semantic_model.sh \
  --target var/models/tfg-semantic-qwen3-1.7b-lora/gguf \
  --filename MODEL.gguf \
  --model-name "$TFG_SEMANTIC_CANDIDATE_MODEL" \
  --report var/semantic/candidates/model_registration.json \
  --register --warmup

# Comparacion contextual real en dev; no usa Gemini.
.venv/bin/python tools/run_semantic_model_matrix.py \
  --model "$TFG_SEMANTIC_CANDIDATE_MODEL" --split dev
```

Para ejecutar la seleccion larga de forma desacoplada:

```bash
# Fija una campana y su corpus inmutable antes de instalar las unidades.
export TFG_SEMANTIC_CAMPAIGN=hri-qwen3-1.7b-v8
export TFG_SEMANTIC_PROFILE=final
export TFG_SEMANTIC_CORPUS_MANIFEST=/home/tfgold/TFG/TFG/var/semantic/corpus-v8/manifest.json
./scripts/semantic_training_campaign.sh start

# Observacion y verificacion de que no depende de una terminal.
./scripts/semantic_training_campaign.sh status
./scripts/semantic_training_campaign.sh checkpoints
./scripts/semantic_training_campaign.sh verify
./scripts/semantic_training_campaign.sh logs
./scripts/monitor_tfg_background_jobs.sh --watch 5

# Un fallo transitorio masivo de Ollama previo al holdout se archiva y repite
# solo si la herramienta demuestra que no es un fallo semantico del candidato.
./scripts/semantic_training_campaign.sh retry-dev
```

El perfil y la ruta absoluta del manifiesto quedan fijados en el `campaign.env`
de la instancia. El supervisor
siempre usa `--resume`: un perfil terminado se reutiliza y uno
interrumpido solo continua si checkpoint, corpus, commit e hiperparametros
coinciden con su contrato original. `stop` envia una interrupcion limpia por
`systemd`; `verify` confirma la habilitacion en `multi-user.target` y que ambos
cgroups no pertenecen a una terminal. No se habilita `linger`, por lo que el
servicio no crea una sesion grafica de usuario durante el arranque. La matriz
de seleccion usa dos repeticiones de
`dev`. Solo si un candidato pasa todos sus gates, el controlador ejecuta una
vez el `test` completo con tres repeticiones. Git sucio, deriva de fuentes,
repeticion parcial o fallo de seguridad detienen la promocion.

La campana instala un drop-in acotado de Ollama: cache de prompt de 512 MiB,
una peticion y un modelo concurrentes, KV `q8_0`, Flash Attention y limites de
memoria de cgroup. `start` y `retry-dev` reinician Ollama solo si ese contrato
cambia y esperan a que el endpoint local responda antes de iniciar trabajo.

Para reevaluar un artefacto ya entrenado desde un commit descendiente limpio,
sin repetir LoRA ni abrir el holdout antes de pasar DEV:

```bash
TFG_SEMANTIC_CAMPAIGN=hri-qwen3-1.7b-v8-context-r2 \
  ./scripts/semantic_evaluation_campaign.sh start

./scripts/monitor_tfg_background_jobs.sh \
  --campaign hri-qwen3-1.7b-v8-context-r2 --watch 5
```

La unidad persistente ejecuta DEV, sella el contrato, ejecuta el holdout unico y
promueve el modelo solo si todos los campos, categorias seguras, backend local,
latencia y determinismo alcanzan sus gates. `status`, `logs`, `stop` y `verify`
estan disponibles en `semantic_evaluation_campaign.sh`.

Preparar un modelo no lo activa. Ollama escucha solo en `127.0.0.1:11434`; el
Centro de Control obtiene modelo, endpoint, formato, tier y autostart del contrato
verificado `var/semantic/local_model.env`. El modelo vive en el host para acceso
directo a GPU y ciclo de vida simple. Docker sigue encapsulando ROS2, Nav2 y los
servicios reproducibles; los perfiles activos del gateway usan red host para
alcanzar ese endpoint loopback sin exponerlo a la LAN.

`scripts/promote_semantic_model.sh --execute` escribe el nivel estricto tras un
holdout aprobado. `scripts/activate_guarded_semantic_model.sh --execute` puede
escribir el nivel `guarded_operational` solo con su regresion consumida, hashes e
invariantes operativos verificados. En ambos casos
`source_prepared_semantic_env.sh` valida el contrato antes de cargarlo; si falla,
el runtime conserva el backend previamente aceptado o cae a reglas. Los estados
de campana quedan en
`var/semantic/campaigns/<campana>/release-controller.json`.
Un fichero activo legado o manipulado se ignora y no provoca la precarga de
Ollama. El estado y las metricas v8 se detallan en
`docs/architecture/14_semantic_model_evaluation_and_release.md`.

Para preparar voz local real sin descargas durante la demo:

```bash
# Auditoria sin descarga ni carga de modelo.
./scripts/prepare_faster_whisper_asr.sh --model small

# Preparacion explicita fuera de runtime; requiere red y dependencias instaladas.
./scripts/prepare_faster_whisper_asr.sh --execute --model small

# Activar en una terminal concreta antes de lanzar el Centro de Control.
source var/asr/faster_whisper_local.env
./scripts/smoke_asr_readiness.sh
./scripts/tfg_control_center.sh
```

`--load-test` instancia el modelo para verificar que CTranslate2 puede abrirlo,
pero puede consumir CPU/GPU/VRAM. Usarlo solo en preparacion, no como parte de
parada ni de un flujo de robot real en marcha.

El benchmark usa por defecto el corpus local versionado
`config/hri/semantic_interpreter_benchmark_es.jsonl`. Ese fichero es el contrato
de regresion para frases naturales antes de habilitar backends `local_model`,
`api_model` o `cloud_gemini`. Sin `GEMINI_API_KEY`, `cloud_gemini` debe caer a
`rules_fallback` y conservar los mismos resultados offline.

Cada caso recibe una instantanea acotada construida desde el grafo real y
`config/hri/semantic_interpreter_benchmark_context.json`: modo, estado busy,
acciones semanticas, objetos validados y affordances. No incluye `x_m`, `y_m`,
distancia, bearing, approach goals, logs ni topicos. El informe registra
`backend_counts` para distinguir cuantos casos resolvieron `rules`, modelo local,
Gemini o fallback. Para cuotas bajas, limitar las pruebas cloud:

```bash
./scripts/benchmark_semantic_interpreters.sh \
  --backend cloud_gemini --live-models \
  --dataset config/hri/semantic_interpreter_model_benchmark_es.jsonl \
  --max-cases 1 --compact
```

Para probar Gemini sin subir secretos a Git:

```bash
cp .env.example .env
$EDITOR .env
# Dentro de .env:
# TFG_SEMANTIC_BACKEND=cloud
# GEMINI_API_KEY=
# Pega la clave real solo en .env local, despues del signo igual.
./scripts/tfg_control_center.sh
```

`scripts/tfg_control_center.sh` carga `.env` si existe. `run_voice_nav2_demo.sh`
tambien lo hace al arrancar el gateway, igual que el launcher Go2 seguro. `.env`
esta ignorado por Git y `.env.example` deja `GEMINI_API_KEY` vacia. No exportes
la clave en un launcher Desktop ni la pegues en comandos, commits, logs o
evidencias.

El flujo Go2 fuerza
`VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_FIRST_BEFORE_CLOUD=1`. Con
`TFG_SEMANTIC_BACKEND=rules` no usa red. Con `TFG_SEMANTIC_BACKEND=cloud`,
Gemini es solo recuperacion opcional tras rules/modelo local; sin clave o ante
un fallo vuelve a `rules_fallback`. El launcher solo muestra si la clave esta
configurada, nunca su valor.

Para validar la clave real sin gastar varias llamadas ni mover ROS:

```bash
./scripts/smoke_semantic_gemini_live.sh --require-key
```

Ese smoke hace una unica interpretacion. Si Google responde por cuota, RPM o
alta demanda, el resultado aceptado es `rules_fallback` seguro; si se quiere
exigir una respuesta cloud real, usar `--require-cloud`. El backend aplica
backoff local tras `429`, `503` o timeout para no consumir el limite de
peticiones por minuto en bucle.

Politica de uso cloud: aunque `TFG_SEMANTIC_BACKEND=cloud`, el gateway usa
primero `rules`. Solo llama a Gemini cuando el candidato local queda como
`unknown`, `needs_clarification`, ambiguo o de confianza baja. Para preparar
varios modelos sin coste durante la peticion:

```bash
VOICE_GATEWAY_SEMANTIC_INTERPRETER_RECOVERY_MIN_CONFIDENCE=0.80
VOICE_GATEWAY_SEMANTIC_INTERPRETER_GEMINI_MODEL=gemini-3.1-flash-lite
VOICE_GATEWAY_SEMANTIC_INTERPRETER_GEMINI_MODELS=gemini-3.1-flash-lite,gemini-3.5-flash,gemini-2.5-flash-lite,gemini-2.5-flash
```

Si se quiere reservar Gemini para fallback final por limites bajos de RPM, se
mantiene delante el modelo local prearrancado. El gateway no descarga ni levanta
ese modelo durante la peticion; solo llama al endpoint loopback generado:

```bash
set -a
source var/semantic/local_model.env
set +a
printf 'tier=%s model=%s endpoint=%s\n' \
  "$TFG_SEMANTIC_RELEASE_TIER" \
  "$VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_MODEL" \
  "$VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_ENDPOINT"
```

Ese fichero tambien fija formato, keep-alive, autostart y precedencia local antes
de cloud. No se copian nombres de modelo desde esta documentacion al runtime.

Formatos soportados: `openai_chat`, `ollama_chat` y `llama_completion`. El
endpoint debe ser `127.0.0.1`, `localhost` o `::1`; si apunta fuera del equipo se
bloquea y se usa `rules_fallback`. La cadena efectiva queda:

```text
rules -> local_model -> Gemini -> rules_fallback
```

Para validar esa cadena sin arrancar un modelo real ni gastar red:

```bash
./scripts/smoke_semantic_local_model_config.sh
```

Si un modelo cae en `429`, `503` o timeout, queda en backoff y se prueba el
siguiente configurado. Si ninguno esta disponible, se devuelve
`rules_fallback` y se pide aclaracion cuando proceda. El flujo de comando real
tambien expone `semantic_recovery` en `/api/text-command` y `/api/audio-command`
para ver si una frase rara fue reescrita por `rules`, Gemini o ayuda de voz antes
de pasar por el parser cerrado.

`validate_hri_offline_release.sh` fuerza ese mismo modo offline y envuelve
pytest, readiness ASR, modelo semantico local, Gemini sin red, watchdog GPU,
inventario perceptivo, baseline y TTS con timeouts. Si se quiere la suite
completa, usar
`TFG_RELEASE_PYTEST_SCOPE=all`; por defecto se ejecuta el scope rapido para no
dejar procesos silenciosos.

## Familias

| Familia | Patron | Uso |
|---|---|---|
| Arranque | `bootstrap_*`, `configure_*`, `source_*` | preparar host, ROS, red o entorno |
| Ejecucion | `run_*`, `stop_*`, `down_*` | levantar o parar servicios |
| Validacion | `doctor_*`, `smoke_*`, `validate_*`, `audit_*` | evidencias y gates |
| Go2 | `go2_*`, `preflight_go2_*`, `record_go2_*` | laboratorio real seguro |
| Simulacion | `smoke_voice_nav2_*`, `smoke_nav2_safety_layers.sh`, `generate_tfg_semantic_world.sh`, `smoke_tfg_semantic_world.sh` | Gazebo, Nav2, RViz2, escenarios `lab_*`, cadena de seguridad `/cmd_vel_safe` + keepout |
| Observabilidad | `run_foxglove_bridge.sh`, `bootstrap_observability_tools.sh` | Foxglove Bridge, rosbag2 MCAP, PlotJuggler |
| ROS util | `rosbag_*`, `emergency_stop_sim.sh` | evidencia y parada |
| Windows | `*.ps1` | wrappers equivalentes para Windows/PowerShell |

La simulacion visual acepta un escenario runtime sin modificar assets
versionados:

```bash
./scripts/run_voice_nav2_demo.sh --backend whisper --scenario lab_interaction
```

Valores actualmente registrados: `lab_basic`, `lab_semantic`, `lab_obstacles`,
`lab_interaction`, `lab_discovery`, `lab_office` y `lab_stress`. El selector del
Centro de Control se genera desde ese registro y debe mostrar todos los ids,
no una lista mantenida aparte. El default de producto del
Centro de Control es `lab_discovery`; `lab_semantic` queda como escenario tecnico
estable para rutas cerradas, regresion Nav2 y comparativas.

En el Centro de Control, `Levantar todo` envia el escenario seleccionado a
`POST /api/control/start-simulation`. La UI solo anuncia disponibilidad despues
de readiness real: runtime `ready` y `running`, modo `SIMULATION`, gateway
saludable, ASR disponible e interprete semantico listo y utilizable offline.
Una ventana abierta o procesos arrancados no bastan.

`lab_office` es la oficina interactiva con tres mesas, dos armarios, dos
separadores, estaciones y objetos HRI del catalogo estable. Su corredor inicial
y la cadena completa de objetivos se validan con margen Nav2 adicional.

`lab_discovery` representa el uso final de laboratorio abierto: sin paredes
centrales y con doce objetos separados colocados por semilla. El perfil normal
incluye las nueve clases soportadas y variantes de color para pelotas, botellas
y tazas. El perfil explicito de ocho objetos solo se conserva para regresiones
historicas scan-first.
Para inspeccionar el inventario antes de lanzar Gazebo:

```bash
python3 tools/preview_lab_discovery_inventory.py --seed 77 --min-objects 12 --max-objects 12
./scripts/audit_perception_inventory_contract.sh \
  --generate-lab-discovery --seed 77 --min-objects 12 --max-objects 12
TFG_DISCOVERY_SEED=77 TFG_DISCOVERY_MIN_OBJECTS=12 TFG_DISCOVERY_MAX_OBJECTS=12 \
  ./scripts/run_voice_nav2_demo.sh --backend mock --scenario lab_discovery
```

`audit_perception_inventory_contract.sh` tambien acepta `--inventory-json` para
validar un inventario guardado de YOLO/robot real. En `--mode hardware` exige
observaciones validadas y localizadas antes de abrir el gate scan-first.

Los escenarios visuales usan SDF, mapas y objetos generados localmente. No se
importan meshes, texturas ni otros activos externos sin licencia compatible y
procedencia documentada; el manifiesto de objetos conserva la fuente local del
generador.



## Toolchain de agente y contexto local

Para un nuevo Codex/Claude en el portatil Ubuntu, preparar un indice local de
contexto sin tocar runtime ROS:

```bash
./scripts/prepare_agent_toolchain.sh --build-index --include-private
python tools/build_agent_context_index.py search   --index var/agent_context/latest   --query "scan-first lab_discovery migracion portatil" -k 8
```

Si se quiere evaluar TurboVec como motor vectorial offline:

```bash
./scripts/prepare_agent_toolchain.sh --install-turbovec --build-index --include-private
```

Regla: TurboVec y el indice son herramientas de workspace/agente. No importarlos
desde nodos ROS, `TaskManager`, `SafetySupervisor` ni adaptadores de hardware.

## Mantenimiento de espacio Docker

El repo no deberia crecer por `/var`; si `/var/lib/containerd` se dispara, casi
siempre es cache Docker BuildKit. Primero inspeccionar:

```bash
./scripts/prune_docker_build_cache.sh --dry-run
```

Si no hay contenedores activos y se acepta reconstruir cache antigua:

```bash
./scripts/prune_docker_build_cache.sh --execute --older-than 168h
```

Si la cache sigue por encima del umbral, usar el modo automatico agresivo. Sigue
limitado a BuildKit: no ejecuta `docker system prune -a`, no borra volumenes y
no elimina imagenes versionadas.

```bash
./scripts/prune_docker_build_cache.sh \
  --execute --older-than 24h --all --aggressive-if-needed --max-cache-gib 40
```

En el portatil Ubuntu nativo RTX, mantener Build Cache por debajo de 40 GiB como
umbral operativo normal. Durante rebuilds pesados de imagenes ROS/Gazebo se
puede subir temporalmente a 50 GiB con `--max-cache-gib 50` o
`TFG_MAX_DOCKER_BUILD_CACHE_GIB=50`, siempre que queden al menos 45 GiB libres
en `/`. Para discos mas ajustados, usar 30 GiB. El script revalida el umbral
tras limpiar y devuelve WARN si no consigue bajarlo.

## Centro de Control

El uso recomendado para exposicion tecnica y operacion diaria es:

```bash
./scripts/tfg_control_center.sh
```

Ese flujo abre el Centro con `lab_discovery` como escenario diario: primero
acepta el inventario orbital, luego permite actualizarlo y ejecutar acciones
guiadas por objetos detectados. El giro de base queda como recuperacion explicita
si falta cobertura espacial, no como precondicion normal.

Para iterar sobre endpoints Python o la UI web sin levantar simulacion ni robot
real, se puede arrancar Uvicorn con reload controlado:

```bash
./scripts/tfg_control_center.sh --dev-reload --no-browser
```

Este modo reinicia el worker de la API al guardar cambios y es solo para
desarrollo. El lanzador lo rechaza junto a `--start-simulation`; para pruebas
con Gazebo/RViz2/Nav2 o hardware se usa el modo normal.

Este lanzador abre `http://127.0.0.1:8010/control` y desde ahi se pueden iniciar
simulaciones, abrir Gazebo/RViz2/rqt, activar modo Go2 seguro, configurar
`ROS_DOMAIN_ID`/CycloneDDS/perfil hardware, lanzar doctors, grabar `rosbag2`,
consultar logs, parar procesos y generar evidencias. Los scripts existentes
siguen siendo compatibles y pasan a funcionar como backend interno del Centro.

El Centro mantiene registro de procesos y herramientas nativas abiertas desde la
web, las cierra al parar o cambiar de modo, reconcilia estados antiguos que
hayan quedado en `var/control_center/state.json` y permite generar paquetes de
evidencia con tests seleccionados mas diagnostico Git/Docker/ROS. Los modos
reales se muestran en la UI, pero el selector solo verifica el perfil que el
proceso vivo y el gateway ya declaran: no cambia el launcher ni concede
movimiento. El launcher canonico del Centro sigue siendo
`HARDWARE_SAFE_LAB`, en solo lectura. Una fase actuante necesita primero un
launcher presencial propiedad del supervisor y despues todos los gates y
confirmaciones explicitas.

Tras una actualizacion del driver NVIDIA, Ubuntu puede mantener cargado el
modulo anterior hasta el siguiente reinicio. El Centro sigue disponible, pero
Gazebo/RViz2 no deben arrancarse en ese estado. El preflight y
`run_voice_nav2_demo.sh` comparan el modulo cargado con el instalado y muestran
`Reinicia Ubuntu` antes de crear o limpiar un runtime. No se debe resolver
repitiendo el arranque ni reinstalando paquetes.

## Replay offline de observabilidad Go2

Una captura read-only decodificada se puede reutilizar sin Ethernet y sin el
robot. El comando sin ruta usa el puntero privado a la ultima bolsa:

```bash
./scripts/replay_go2_observability_offline.sh --dry-run
./scripts/replay_go2_observability_offline.sh --domain 231 --rate 1.0
```

El launcher valida tipos y lista blanca, rechaza topics de control, dominio 0 y
flags de actuacion, elimina la configuracion DDS del laboratorio y fuerza
`ROS_LOCALHOST_ONLY=1`. Sirve para probar consumidores de telemetria historica;
no simula presencia, frescura ni autoridad de movimiento del hardware.

## Percepcion YOLO26 real

La captura de dataset es read-only: suscribe camara o copia imagenes locales, no
publica movimiento ni descarga modelos:

```bash
./scripts/capture_yolo26_lab_dataset.sh \
  --session-config config/perception/templates/capture_session.yaml \
  --output /ruta/capturas/yolo26-lab-run01
```

La preparacion descarga dependencias/pesos solo de forma explicita. El runtime no
descarga nada:

```bash
TFG_ULTRALYTICS_SPEC="ultralytics==<version-validada>" \
./scripts/prepare_yolo26_perception.sh
./scripts/export_yolo26_perception.sh \
  /ruta/best.pt /ruta/evaluation.json /ruta/acceptance.json \
  .deps/perception/deployment onnx
```

`prepare_yolo26_perception.sh` deja `perception-env-lock.json` y
`perception-python.lock.txt`. Cada ejecucion vuelve a resolver la especificacion
fijada y corrige un venv que contenga otra version; no basta con que el modulo
exista. La preparacion tampoco actualiza `pip` implicitamente. Usa
`--upgrade-deps` solo para abrir una nueva comparativa controlada de dependencias.
El venv es aislado: no hereda paquetes apt de Ubuntu/ROS. La unidad persistente
ejecuta despues una inferencia CPU sin CUDA y sella el resultado en
`.deps/perception/prepared-runtime.json`.

El lock fija tambien `numpy==1.26.4`. ROS 2 Humble distribuye `cv_bridge`
compilado para la ABI NumPy 1.x; inyectar NumPy 2.x desde el venv de inferencia
produce `_ARRAY_API not found`. El verificador rechaza cualquier lock que pierda
esta compatibilidad y `smoke_yolo26_ros_abi.sh` ejecuta un roundtrip real
`NumPy -> sensor_msgs/Image -> NumPy` antes de arrancar el bridge real.

```bash
./scripts/yolo26_prepare_service.sh start
./scripts/yolo26_runtime_validation_service.sh start
./scripts/monitor_tfg_background_jobs.sh --watch 5
```

El monitor muestra por separado preparacion CPU, fase/progreso de la validacion
CUDA y el gate `awaiting_real_labeled_dataset`. Para seguir el journal de la
segunda unidad:

```bash
./scripts/monitor_tfg_background_jobs.sh --follow-yolo-validation
```

Un estado `baseline_ready_awaiting_real_dataset` significa que el runtime
local y la GPU estan listos para observacion. No equivale a pesos propios
aceptados para movimiento: captura, splits congelados, entrenamiento,
evaluacion por clase y exportacion ONNX siguen siendo gates obligatorios.

Para perfiles reales con movimiento, configura el artefacto y su manifiesto:

```bash
export TFG_YOLO26_WEIGHTS="$PWD/.deps/perception/deployment/yolo26_lab.onnx"
export TFG_YOLO26_DEPLOYMENT_MANIFEST="$PWD/.deps/perception/deployment/deployment_manifest.json"
```

El lanzador selecciona CUDA de forma automatica cuando el entorno preparado de
PyTorch la confirma y cae a CPU con un aviso si no esta disponible. Se puede
fijar de forma reproducible con `TFG_YOLO26_DEVICE=0` o `--device cpu`.

La vision primaria real usa la D455 orbital externa. La profundidad debe llegar
alineada al RGB y el manifiesto privado debe fijar `map -> camera`, CameraInfo,
revision del mapa, limites de error y frescura. La ruta read-only sin extrinsecos
publica inventario 2D, pero nunca coordenadas ni goals:

```bash
./scripts/run_yolo26_perception.sh \
  --profile HARDWARE_SAFE_LAB \
  --device auto \
  --image-topic /tfg/orbital/color/image_raw \
  --depth-topic /tfg/orbital/aligned_depth_to_color/image_raw \
  --camera-info-topic /tfg/orbital/color/camera_info \
  --camera-frame orbital_color_optical_frame \
  --camera-source-mode external_rgbd_map \
  --camera-alias primary_orbital_camera \
  --depth-aligned-to-color true
```

Con un manifiesto aceptado, `HARDWARE_SAFE_LAB` inicia antes de YOLO el
publicador dedicado de TF `map -> camera` si
`TFG_PRIMARY_CAMERA_CALIBRATION_TF_AUTOSTART=1` (valor por defecto). El
proceso valida de nuevo hash y vigencia, se registra para cierre seguro y no
abre ninguna ruta de control. Esto permite que el bridge publique una
observacion localizada en `map`, pero no una meta de aproximacion hasta que
exista una pose fresca e independiente `map -> base` del Go2. El procedimiento
completo, los checks y los comandos estan en
[16_GO2_orbital_3d_localization_closure.md](../docs/operations/16_GO2_orbital_3d_localization_closure.md).

El LiDAR del Go2 conserva autoridad local de obstaculos y seguridad. Nunca se
asocian sus muestras `LaserScan` con bbox de la camara orbital; el runner rechaza
esa combinacion. La camara frontal Go2 queda fuera de YOLO26 y solo se habilita
en herramientas diagnosticas opt-in.

`HARDWARE_SAFE_LAB` permite pesos no aceptados exclusivamente para observacion y
calibracion read-only. Los perfiles `MICRO`, `MAPPED` y `FULL` fallan antes de
arrancar ROS si falta el manifiesto o el hash no coincide.

## Regla de layout

No mover scripts publicos sin wrapper de compatibilidad. Antes de reorganizar
fisicamente:

1. crear destino nuevo (`scripts/<familia>/...` o `scripts/lib/...`),
2. dejar wrapper en la ruta antigua,
3. actualizar docs/iconos/tests,
4. pasar `audit_repository_structure.sh`,
5. pasar `validate_hri_offline_release.sh`,
6. pasar `audit_docs_links.sh` y `audit_public_repo.sh`,
7. solo entonces retirar rutas antiguas en una version posterior.

## Migracion a un portatil Ubuntu nuevo

El flujo canonico para cambiar de maquina es Git + base fria, no copia manual de
`build/`, `install/`, `log/` ni caches locales. Antes de tocar el portatil nuevo:

```bash
cd ~/TFG/TFG
./scripts/export_ubuntu_migration_manifest.sh
```

El manifiesto queda en `var/migration/` y resume host, rama, commit, dirty tree,
paquetes ROS/Gazebo/RViz/Docker y comandos de aceptacion. Despues de commitear y
pushear el trabajo que deba viajar, seguir:

```text
docs/operations/13_Migracion_portatil_ubuntu_nuevo.md
```

Windows queda como cliente SSH/RDP/navegador. El desarrollo y validacion final se
ejecutan en Ubuntu nativo.

El resultado preferente para mover al portatil nuevo es
`tfg_source_migration_snapshot_*.tar.gz`, generado por
`prepare_ubuntu_migration_source_snapshot.sh` y consumido por
`accept_ubuntu_migration_target.sh --source-snapshot`.

## Politica de nombres

- `run_*`: arranca un flujo usable por el usuario.
- `stop_*` o `down_*`: detiene un flujo.
- `doctor_*`: inspecciona entorno y dependencias.
- `smoke_*`: prueba funcional corta y repetible.
- `validate_*`: gate estricto de aceptacion.
- `audit_*`: revisa contratos/documentos/evidencias.
- `bootstrap_*`: instala o prepara una fase.

## Estado recomendado

La organizacion inmediata debe ser documental y auditable. La migracion fisica
de carpetas queda como refactor independiente, porque el estado actual ya esta
validado y publicado con rutas estables.
