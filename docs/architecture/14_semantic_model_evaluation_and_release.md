# Evaluacion, Ajuste Y Release Del Modelo Semantico Local

Fecha: 2026-07-12

## Objetivo

El modelo local traduce lenguaje natural a un candidato JSON no actuante. No
controla ROS, no publica `/cmd_vel`, no decide coordenadas y no sustituye el
grafo, `SafetySupervisor` ni `TaskManager`.

"100 %" significa 100 % sobre el contrato de aceptacion versionado y congelado,
incluido el rechazo seguro. No significa entender cualquier frase humana
posible. Fuera del contrato, el comportamiento correcto es pedir aclaracion.

## Corpus Congelado

El generador deriva casos de las acciones, clases, affordances y politicas del
grafo real. No se mantienen miles de frases manuales redundantes.

| Split | Casos | Uso |
|---|---:|---|
| `train` | 1834 | ajuste QLoRA, incluido el holdout v3 ya consumido |
| `dev` | 636 | early stopping y gate previo a release |
| `test` | 632 | holdout v7 derivado, nuevo y de consumo unico |

El total son 3102 casos de 97 familias. Hay 18 clases del grafo, 1140 bloqueos
por affordance, 75 politicas contextuales y 42 entradas adversariales. Las
familias no se reparten entre splits y el holdout nunca se exporta a SFT. La
asignacion de objetos contextuales rota respecto a v3 mediante
`context_split_offset=1`, evitando reutilizar sus casos `test`.

El curriculo v6 contiene 11.329 filas SFT: 3034 referencias de reglas, 1807
variantes con pista `unknown` y 6488 variantes con una pista plausible pero
semanticamente equivocada. Los casos `test` consumidos por v5 se etiquetan
`v3_consumed_holdout` y pasan solo a `train`; el nuevo holdout usa familias y
superficies diferentes. Esto entrena el caso real en el que una parafrasis
dificil activa una intencion plausible pero incorrecta sin contaminar `dev` ni
el nuevo `test`.

`var/semantic/corpus/manifest.json` conserva la fuente de verdad exacta usada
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

## Cierre De v6 Y Reserva v7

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

V7 mantiene congelado el mismo GGUF y conserva `train/dev` byte por byte. Solo
rota las formulaciones y los IDs del `test`. Primero se repite DEV contra el
manifiesto derivado; si pasa, se sella una campana nueva y `systemd` consume el
holdout v7 una sola vez. Este procedimiento recupera una evaluacion valida sin
usar los fallos parciales de v6 para ajustar el modelo.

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
./scripts/semantic_training_campaign.sh start
./scripts/semantic_training_campaign.sh status
./scripts/semantic_training_campaign.sh checkpoints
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
| `final` | 32 | 5e-5 | 3 | curriculo consumido v6 y evaluacion por lotes |

Todos usan train/dev trazables, loss solo de respuesta, early stopping y
Q4_K_M. El perfil `final` mantiene batch efectivo 8, reduce el contexto maximo
a 1536 tokens tras auditar longitudes, reduce la evaluacion a cada 50 pasos y
usa dos workers. El perfil queda guardado en `campaign.env`; cambiarlo durante una
reanudacion se rechaza.

La unidad ejecuta `run_semantic_campaign_guard.py`. El guard consulta corriente
y temperatura cada cinco segundos, pausa todo el grupo POSIX con `SIGSTOP` al
perder alimentacion o alcanzar 86 C y solo lo reanuda con corriente y 78 C o
menos. `SIGINT` y `SIGTERM` se propagan como interrupcion limpia para conservar
la reanudabilidad de checkpoints.

La campana escribe evidencia incremental bajo
`var/semantic/campaigns/hri-qwen3-1.7b-v6/`. Un resultado `dev` valido puede
rechazar el candidato sin que la ejecucion sea defectuosa: significa que no
alcanzo los gates. No se modifica `var/semantic/local_model.env` y no se consume
el holdout en ese caso.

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
  --dataset var/semantic/corpus/eval-v7.jsonl \
  --contexts var/semantic/corpus/contexts.json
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
