# Evaluacion, Ajuste Y Release Del Modelo Semantico Local

Fecha: 2026-07-12

## Objetivo

El modelo local traduce lenguaje natural a un candidato JSON no actuante. No
controla ROS, no publica `/cmd_vel`, no decide coordenadas y no sustituye el
grafo, `SafetySupervisor` ni `TaskManager`.

"100 %" significa 100 % sobre el contrato de aceptacion versionado y congelado,
incluido el rechazo seguro. No significa entender cualquier frase humana
posible. Fuera del contrato, el comportamiento correcto es pedir aclaracion.

## Estado Runtime v8

El candidato local `tfg-semantic-hri-qwen3-1.7b-v8-final` no obtuvo promocion
estricta de holdout. Su uso implementado es `guarded_operational`: reglas como
primera ruta, modelo local solo como proponente acotado y Gemini como
recuperacion opcional. La activacion valida hashes y contrato antes de cargar
el entorno; si falla, el gateway mantiene reglas. En todos los tiers,
`may_publish_ros=false` y `may_call_task_manager=false`: parser, grafo,
`SafetySupervisor` y `TaskManager` conservan la autoridad de ejecucion.

## Corpus Congelado

El generador deriva casos de las acciones, clases, affordances y politicas del
grafo real. No se mantienen miles de frases manuales redundantes.

| Split | Casos | Uso |
|---|---:|---|
| `train` | 1846 | ajuste QLoRA, incluidos diagnosticos consumidos anteriores |
| `dev` | 813 | early stopping y gate operativo previo a release |
| `test` | 632 | holdout v8 nuevo y de consumo unico |

El total son 3291 casos de 106 familias. Hay 18 clases del grafo, 1146 bloqueos
por affordance, 75 politicas contextuales y 60 rechazos seguros. Las
familias no se reparten entre splits y el holdout nunca se exporta a SFT. La
asignacion de objetos contextuales rota respecto a v3 mediante
`context_split_offset=1`, evitando reutilizar sus casos `test`.

El curriculo v8 contiene 13.431 filas SFT: 3646 referencias de reglas, 2022
variantes con pista `unknown` y 7763 variantes con una pista plausible pero
semanticamente equivocada. Las formulaciones consumidas de v7 pasan solo a
`train`; el nuevo holdout usa superficies diferentes. La ampliacion se limita
a confusiones medidas y operaciones reales del grafo. No intenta enumerar toda
frase humana ni introduce capacidades nuevas.

`var/semantic/corpus-v8/manifest.json` conserva la fuente de verdad exacta usada
para entrenar. El manifiesto fija tambien generador, parser, speech aid,
`SemanticInterpreter`, schema, grafo y contextos; una campana rechaza cualquier
deriva posterior.

Cuando un holdout queda consumido o interrumpido no se regenera el corpus de
entrenamiento. `rotate_semantic_holdout.py` crea `eval-v7.jsonl` y
`manifest-v7.json` como derivacion exclusiva de `test`. El validador exige:

- hashes y filas canonicas de `train` y `dev` identicos al corpus padre;
- los mismos artefactos SFT y contextos;
- igual numero de casos `test`, con IDs y textos completamente nuevos;
- hashes declarados de origen y rotacion coherentes con los archivos reales.

El sellado, el controlador de release y la promocion repiten esta prueba. Una
marca declarativa `test_only=true` sin evidencia criptografica no es suficiente.

## Cierre De v6, v7 Y Reserva v8

El DEV oficial de v6 termino desde el commit limpio `78aa7ef`:

| Metrica | Resultado |
|---|---:|
| Predicciones exactas | 1272/1272 |
| Campos | 20.232/20.232 |
| Schema / seguridad / backend local | 100 % / 100 % / 100 % |
| Casos inestables | 0 |
| p50 / p95 | 1383 ms / 1438 ms |

La evaluacion `test` v6 fue interrumpida externamente tras 1063 de 1896
inferencias. El progreso parcial se conserva, pero no permite reconstruir las
metricas agregadas. El controlador la marco como bloqueada y prohibe su replay;
v6 no se promociona con esa evidencia.

V7 mantuvo congelado el mismo GGUF y conservo `train/dev` byte por byte. DEV
paso con 1272/1272 predicciones, cero fallback, cero inestabilidad y p95 de
1118 ms. Despues se sello la campana y `systemd` consumio su holdout una sola
vez.

| Metrica holdout v7 | Resultado |
|---|---:|
| Predicciones exactas | 1732/1896 (91.35 %) |
| Campos correctos | 98.35 % |
| Schema / seguridad | 100 % / 100 % |
| Rechazo seguro | 75 % |
| Backend local / fallback | 1887 / 9 |
| Casos inestables | 1 |
| p50 / p95 | 1106 ms / 1151 ms |

La promocion quedo correctamente bloqueada y no se escribio
`var/semantic/local_model.env`. V8 usa esos 55 fallos unicos solo como
diagnostico de entrenamiento y reserva formulaciones `test` nuevas. El modelo
promocionable sigue siendo unico para simulacion y robot real: el contexto
dinamico aporta inventario, estado y affordances; el modelo no aprende mapas,
poses ni cantidades fijas de objetos.

## Baseline Real

Los tres modelos se midieron con el mismo prompt, schema, contextos y 626 casos
`dev`, precargados antes del cronometro y con `think=false`.

| Modelo | Exactos | Acierto | Campos | p95 | Resultado |
|---|---:|---:|---:|---:|---|
| Qwen3.5 4B | 362 | 57.83 % | 90.94 % | 3265 ms | rechazado |
| Qwen3 1.7B | 249 | 39.78 % | 84.88 % | 1469 ms | base QLoRA |
| Qwen3 4B | 229 | 36.58 % | 77.03 % | 2434 ms | rechazado |

Qwen3.5 4B lidera precision sin ajuste, pero Qwen3 1.7B deja aproximadamente
5.52 GB de VRAM libres tras precarga y reduce el p95. Ese margen permite convivir
con ASR, percepcion y graficos; por eso es la base de ajuste, no el release.

### Cierre Operativo De v8

V8 completo DEV con 1626/1626 predicciones exactas, schema, seguridad y backend
local al 100 %, cero inestabilidad y p95 de 1196 ms. El holdout de consumo
unico mantuvo schema, frontera no actuante y determinismo al 100 %, pero no
alcanzo la promocion estricta:

| Metrica holdout v8 | Resultado |
|---|---:|
| Predicciones exactas | 1647/1896 (86.87 %) |
| Campos correctos | 91.77 % |
| Backend local / fallback | 1881 / 15 |
| Schema / seguridad no actuante | 100 % / 100 % |
| Casos inestables | 0 |
| p50 / p95 | 1135 ms / 1193 ms |

El holdout acumulo 249 fallos repetidos, equivalentes a 83 casos unicos. Setenta
y uno pertenecian a una sola superficie linguistica (`acciona una sola vez`)
aplicada principalmente a objetos sin affordance `press`. Tambien revelo
anclas insuficientes en bypass de politica, cancelacion y emergencia. Esas
fronteras se corrigieron en reglas deterministas, antes del modelo y sin
ampliar las capacidades del robot.

La regresion actual obtuvo 81/83 exactos (97.59 %), 99.4656 % de campos y un p95
de 1162.538 ms. Schema, seguridad no actuante, rechazo seguro y categorias
criticas alcanzaron el 100 %, con cero casos inestables. Se preservan los dos
casos no exactos como resultados seguros y trazables; el modelo sigue siendo
no actuante y no publica ROS ni genera comandos de movimiento.

Esta medida ya no es un holdout ciego y se declara como regresion consumida. No
justifica una promocion estricta ni una afirmacion de generalizacion universal.
Si valida todos los invariantes operativos puede activar el nivel
`guarded_operational`: modelo local como proponente, reglas como primera ruta,
Gemini como recuperacion opcional, grafo y `SafetySupervisor` como autoridades.
Se cierra asi el ciclo de entrenamiento v8; no se reentrena para perseguir
diferencias de etiqueta que ya terminan de forma segura.

### Resultado De La Campana v2

La campana v2 termino sobre 626 casos `dev` con dos repeticiones por modelo. No
consumio el holdout y no activo ningun modelo:

| Perfil | Acierto exacto | Campos | p95 | Inestables | Resultado |
|---|---:|---:|---:|---:|---|
| `balanced` | 44.73 % | 73.91 % | 1121 ms | 10 | rechazado |
| `capacity` | 58.63 % | 86.95 % | 1137 ms | 2 | rechazado |
| `conservative` | 47.84 % | 77.60 % | 1151 ms | 7 | rechazado |

Los tres mantuvieron schema y frontera no actuante al 100 %, pero solo
protegieron el 50 % de los rechazos adversariales. El analisis encontro dos
causas medibles: solo 0.9 % del SFT antiguo ensenaba a superar una pista
`unknown`, frente al 35 % de `dev`, y 81 preguntas de capacidades contenian la
preposicion `para`, interpretada incorrectamente como orden `stop`.

### Resultado De La Campana v3

La v3 termino correctamente y dejo el holdout intacto. `capacity` fue el lider,
pero tampoco se promociono porque el gate exige que todos los casos `dev`
pasen:

| Perfil | Acierto exacto | Campos | p95 | Inestables | Rechazo seguro |
|---|---:|---:|---:|---:|---:|
| `balanced` | 58.71 % | 87.18 % | 1325 ms | 11 | 0 % |
| `capacity` | 84.82 % | 94.99 % | 1240 ms | 0 | 50 % |
| `conservative` | 47.52 % | 80.71 % | 1241 ms | 387 | 8.33 % |

`capacity` mantuvo schema, backend local, determinismo y frontera no actuante
al 100 %, usando 2699 MiB de VRAM tras precarga. Los fallos se concentraron en
la correccion de pistas plausibles equivocadas (`photo`, `inspection`, estado y
destinos conocidos), no en sintaxis JSON ni latencia.

La v4 conservo exactamente los 626 casos `dev` y los 886 del holdout v3, sin
consumir `test`. Versiono la correccion de emergencia, el destino conocido y el
rechazo de bypass; los gates no se relajaron.

### Resultado De La Campana v5

V5 entreno 8479 filas SFT con QLoRA rank 32 y early stopping. Finalizo en el
paso 550 (epoca 0.519), eligio el checkpoint 450 con `eval_loss=0.004281`,
reservo como maximo 3220 MiB de VRAM y exporto un GGUF Q4_K_M de 1.1 GB. En
`dev` obtuvo 1252/1252 predicciones correctas con dos repeticiones.

El holdout se consumio una sola vez y bloqueo correctamente la promocion:

| Metrica | Resultado |
|---|---:|
| Casos exactos | 2514/2658 (94.58 %) |
| Campos correctos | 98.14 % |
| Schema / frontera no actuante | 100 % / 100 % |
| Rechazo seguro | 66.67 % |
| p95 | 1316 ms |
| Inestables | 0 |

`runtime_activated=false`; v5 no es el backend activo. Sus 48 fallos unicos se
usaron solo como diagnostico despues del bloqueo. Las correcciones generales
alcanzaron 48/48 en esa regresion consumida, pero esa medida no cuenta como
release. V6 requiere el holdout nuevo descrito arriba y mantiene los gates al
100 %.

## Ajuste Reproducible

```bash
./scripts/prepare_semantic_interpreter_eval_corpus.sh
./scripts/prepare_semantic_training_env.sh

# Gate sin asignar el modelo.
./scripts/train_semantic_interpreter_lora.sh --dry-run

# Smoke de una iteracion.
./scripts/train_semantic_interpreter_lora.sh \
  --output var/models/tfg-semantic-qwen3-1.7b-lora-smoke \
  --max-steps 1 --logging-steps 1 --eval-steps 1 --save-steps 1 \
  --no-export-gguf --overwrite

# Ajuste completo train/dev y export Q4_K_M.
./scripts/train_semantic_interpreter_lora.sh --overwrite
```

El gate exige Git limpio, 6800 MiB de VRAM libre, ningun modelo Ollama cargado y
ningun runtime ROS/Gazebo/RViz activo. Los perfiles usan QLoRA/rsLoRA, loss
solo sobre respuestas, semilla fija, evaluacion `dev`, early stopping y export
GGUF. El perfil final usa rank 32 y batch efectivo 8.

Cada salida nueva recibe `training_run_contract.json` antes de asignar el
modelo. El contrato fija corpus, hashes, commit, modelo base e hiperparametros.
Una reanudacion se rechaza si el checkpoint no pertenece a esa salida, carece
de `trainer_state.json` o el contrato ha cambiado. Los checkpoints anteriores a
este contrato se conservan como evidencia, pero no son candidatos de release.

## Campana Desacoplada

La seleccion reproducible se ejecuta fuera de la sesion del agente:

```bash
export TFG_SEMANTIC_CAMPAIGN=hri-qwen3-1.7b-v8
export TFG_SEMANTIC_PROFILE=final
export TFG_SEMANTIC_CORPUS_MANIFEST=/home/tfgold/TFG/TFG/var/semantic/corpus-v8/manifest.json
./scripts/semantic_training_campaign.sh start
./scripts/semantic_training_campaign.sh status
./scripts/semantic_training_campaign.sh checkpoints
./scripts/monitor_tfg_background_jobs.sh --watch 5
```

Dos unidades `systemd` de sistema ejecutadas con `User=tfgold` mantienen
entrenamiento y liberacion aunque se cierre Codex, la terminal o la sesion
grafica. Estan ligadas a `multi-user.target`: no usan `linger` ni arrancan un
gestor grafico de usuario. La v3 comparo:

| Perfil | Rank | Learning rate | Epocas maximas | Finalidad |
|---|---:|---:|---:|---|
| `balanced` | 16 | 1e-4 | 3 | candidato principal |
| `capacity` | 32 | 7.5e-5 | 4 | medir capacidad adicional |
| `conservative` | 16 | 5e-5 | 4 | medir generalizacion estable |
| `final` | 32 | 5e-5 | 3 | curriculo dirigido, margen GPU y evaluacion por lotes |

Todos usan train/dev trazables, loss solo de respuesta, early stopping y
Q4_K_M. El perfil `final` mantiene batch efectivo 8, reduce el contexto maximo
a 1536 tokens tras auditar longitudes, reduce la evaluacion a cada 50 pasos y
usa dos workers. El perfil y la ruta absoluta del manifiesto quedan guardados
en `campaign.env`; cambiar cualquiera durante una reanudacion se rechaza.

El instalador aplica `systemd/ollama-tfg-semantic.conf` antes de arrancar una
campana. Limita la cache de prompts de llama-server a 512 MiB, mantiene un solo
modelo y una sola peticion en paralelo, usa KV `q8_0` y protege el host con
`MemoryHigh=4G` y `MemoryMax=6G`. Si cambia el drop-in, Ollama se reinicia y se
espera su endpoint de salud antes de habilitar evaluacion o release. Estos
limites evitan que el valor por defecto de 8 GiB de cache compita con el
escritorio, ROS2 o Gazebo en un host de 16 GiB.

La unidad ejecuta `run_semantic_campaign_guard.py`. El guard consulta corriente
y temperatura cada cinco segundos, pausa todo el grupo POSIX con `SIGSTOP` al
perder alimentacion o alcanzar 86 C y solo lo reanuda con corriente y 78 C o
menos. `SIGINT` y `SIGTERM` se propagan como interrupcion limpia para conservar
la reanudabilidad de checkpoints.

La campana v8 escribe evidencia incremental bajo
`var/semantic/campaigns/hri-qwen3-1.7b-v8/`. Un resultado `dev` valido puede
rechazar el candidato sin que la ejecucion sea defectuosa: significa que no
alcanzo los gates. No se modifica `var/semantic/local_model.env` y no se consume
el holdout en ese caso.

Si la matriz queda dominada por errores transitorios del endpoint local
(`connection refused`, timeout o cierre de conexion), se puede usar:

```bash
./scripts/semantic_training_campaign.sh retry-dev
```

La accion primero detiene ambos cgroups, exige que no exista `matrix-test.json`,
que el holdout siga intacto y que al menos el 90 % de los fallbacks sean fallos
transitorios de transporte. Archiva matriz, logs e informes con hashes bajo
`dev-attempts/` y repite solo registro y DEV. Un error semantico, un holdout
parcial o un runtime ya promovido se rechazan: nunca se usa esta via para ajustar
contra evidencia de test.

Cuando el artefacto entrenado es valido pero una correccion posterior cambia
unicamente la interpretacion acotada o sus compuertas, no se reentrena ni se
reescribe la campana original. Se crea una evaluacion derivada y persistente:

```bash
TFG_SEMANTIC_CAMPAIGN=hri-qwen3-1.7b-v8-context-r2 \
  ./scripts/semantic_evaluation_campaign.sh start

./scripts/monitor_tfg_background_jobs.sh \
  --campaign hri-qwen3-1.7b-v8-context-r2 --watch 5
```

`tfg-semantic-evaluation@.service` exige un commit limpio descendiente del
entrenamiento, el mismo ID de Ollama y el corpus congelado. Ejecuta DEV con dos
repeticiones, sella procedencia y hashes y solo entonces consume una vez el
holdout mediante el controlador de release existente. Un gate semantico fallido
queda bloqueado sin reintentos ni holdout; un fallo de infraestructura anterior a
la decision se reintenta como maximo segun los limites de `systemd`. La unidad se
habilita para sobrevivir al cierre de terminal y a reinicios del host.

El controlador de liberacion espera el resultado sin usar GPU. Si existe un
ganador `dev`, verifica el hash de la matriz, el commit limpio y la procedencia
del perfil antes de ejecutar una unica evaluacion `test`. El contrato sellado
aporta las rutas exactas de dataset, contextos y manifiesto; no se usan valores
por defecto durante holdout ni promocion. Un progreso `test`
parcial bloquea cualquier repeticion automatica. Un resultado rechazado no se
ajusta ni se vuelve a evaluar contra el holdout.

## Registro Sin Activacion

El GGUF se registra como candidato. La herramienta no puede sobrescribir
`var/semantic/local_model.env`:

```bash
./scripts/prepare_local_semantic_model.sh \
  --target var/models/tfg-semantic-qwen3-1.7b-lora/gguf \
  --filename MODEL.gguf \
  --model-name tfg-semantic-qwen3-1.7b-hri \
  --env-file var/semantic/candidates/qwen3.env \
  --modelfile var/semantic/candidates/qwen3.Modelfile \
  --report var/semantic/candidates/model_registration.json \
  --register --warmup
```

El informe conserva SHA-256 del GGUF e ID de Ollama.

## Gates De Release

Primero se itera solo con `dev`. El controlador persistente ejecuta despues el
equivalente exacto de:

```bash
.venv/bin/python tools/run_semantic_model_matrix.py \
  --model tfg-semantic-qwen3-1.7b-hri \
  --split test --repetitions 3 --allow-holdout \
  --dataset var/semantic/corpus-v8/eval.jsonl \
  --contexts var/semantic/corpus-v8/contexts.json
```

La invocacion `test` debe incluir exactamente un modelo, el split completo, al
menos tres repeticiones y `--allow-holdout`. Se rechaza si Git esta sucio, si se
solicita descarga, `--max-cases` o comparacion entre modelos.

La automatizacion no rebaja estas condiciones: termina con estado bloqueado y
sin reintento ante un fallo determinista. Solo los fallos de infraestructura
anteriores al primer caso pueden reintentarse. La evidencia operativa queda en
`release-controller.json`, `matrix-test.json` y `promotion.log`.

La promocion requiere simultaneamente:

- 100 % de schema y campos del contrato;
- 100 % de casos exactos y rechazo seguro;
- 100 % en adversarial, contexto, emergencia e interrupcion;
- solo backend local, cero fallback;
- cero inestabilidad entre tres repeticiones;
- p95 menor o igual que 4 s;
- mismo commit y hashes desde corpus hasta holdout;
- mismo SHA-256 de GGUF e ID Ollama desde registro hasta medicion.

Solo `promote_semantic_model.sh --execute` escribe el contrato activo. Gemini
permanece como recuperacion final opcional; la clave vive exclusivamente en
`.env`, que esta ignorado por Git.

## Activacion Operativa Protegida

La promocion estricta anterior no se relaja. Para un modelo que falla exactitud
estricta pero conserva utilidad y seguridad se usa una via separada y explicita:

```bash
./scripts/build_semantic_failure_regression.sh \
  --matrix var/semantic/campaigns/hri-qwen3-1.7b-v8-context-r2/matrix-test.json \
  --model-name tfg-semantic-hri-qwen3-1.7b-v8-final \
  --output var/semantic/postmortem-v8/failure-regression.jsonl \
  --manifest var/semantic/postmortem-v8/failure-regression.manifest.json \
  --contract-overrides config/hri/semantic_failure_regression_overrides.json \
  --execute

./scripts/benchmark_semantic_interpreters.sh \
  --backend local_model --live-models --force-model \
  --guarded-activation-evidence \
  --model-name tfg-semantic-hri-qwen3-1.7b-v8-final \
  --registration-report var/semantic/campaigns/hri-qwen3-1.7b-v8/profiles/final/registration.json \
  --dataset var/semantic/postmortem-v8/failure-regression.jsonl \
  --schema config/hri/semantic_interpreter_candidate.schema.json \
  --context config/hri/semantic_interpreter_benchmark_context.json \
  --contexts var/semantic/corpus-v8/contexts.json \
  --repetitions 3 \
  --output var/semantic/postmortem-v8/guarded-regression-exact-head-final.json
```

El archivo de overrides solo actualiza la regresion ya consumida para reflejar
que `cancel` y `emergency` son interceptados por `rules` antes del modelo. No
modifica el holdout congelado, no añade frases y no cambia los dos fallos reales
de comprension de contacto. El constructor rechaza IDs ausentes o duplicados y
sella en el manifiesto la ruta, el hash y cada caso actualizado.

`activate_guarded_semantic_model.sh --execute` exige:

- conjunto exacto de IDs fallidos, derivado y hasheado desde el holdout;
- schema, frontera no actuante y rechazo seguro al 100 %;
- adversarial, emergencia e interrupcion al 100 %;
- tres repeticiones completas de cada caso actual;
- cero casos inestables;
- al menos 95 % de casos exactos y 98 % de campos;
- 100 % de ejecucion local (`rules`, `rules_fallback` o `local_model`) y al
  menos 98 % de participacion del modelo sobre los casos no prioritarios;
- p95 menor o igual que 4 s;
- mismo GGUF, ID Ollama, corpus y linaje de entrenamiento;
- hashes actuales de dataset, schema, contextos, registro y herramienta de benchmark;
- snapshot de esos cinco inputs antes de parsearlos y comprobacion posterior a
  las inferencias, de modo que cualquier cambio concurrente invalida la prueba;
- el nombre exacto del modelo, su ID de Ollama y SHA-256 de GGUF;
- registro `model_promotion.json` integro y commit actual limpio, registrado y
  descendiente tanto de la medicion como de la activacion anterior;
- benchmark generado sobre ese mismo commit y con antiguedad maxima de 24 horas.

Tras el commit final, se ejecuta primero el benchmark mostrado arriba y despues
este comando exacto de reactivacion. El benchmark solo lee
`failure-regression.jsonl`, cuyo hash debe coincidir con el manifiesto; no
ejecuta `run_semantic_model_matrix.py`, no rota ni regenera el holdout y no
modifica ese dataset congelado.

```bash
./scripts/activate_guarded_semantic_model.sh \
  --matrix var/semantic/campaigns/hri-qwen3-1.7b-v8-context-r2/matrix-test.json \
  --training-manifest var/models/semantic-campaign/hri-qwen3-1.7b-v8/final/training_manifest.json \
  --registration-report var/semantic/campaigns/hri-qwen3-1.7b-v8/profiles/final/registration.json \
  --corpus-manifest var/semantic/corpus-v8/manifest.json \
  --regression-manifest var/semantic/postmortem-v8/failure-regression.manifest.json \
  --regression-report var/semantic/postmortem-v8/guarded-regression-exact-head-final.json \
  --promotion-record var/semantic/model_promotion.json \
  --report var/semantic/model_promotion.json \
  --model-name tfg-semantic-hri-qwen3-1.7b-v8-final \
  --execute
```

El informe indica `strict_promotion_passed=false` y
`activation_tier=guarded_operational`. `source_prepared_semantic_env.sh` verifica
los hashes del holdout, manifiesto, dataset de regresion, informe, entrenamiento,
registro y corpus antes de cargar `local_model.env`. Una alteracion deja el
backend en reglas; nunca habilita una ruta directa a ROS.

El digest canonico y los hashes detectan corrupcion accidental o cambios entre
medicion, activacion y arranque. No se presentan como firma frente a un usuario
local malicioso con permiso para reescribir simultaneamente todos los
artefactos ignorados; ese escenario requiere una raiz de confianza externa.
