# Evaluacion, Ajuste Y Release Del Modelo Semantico Local

Fecha: 2026-07-11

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
| `train` | 978 | ajuste QLoRA |
| `dev` | 626 | seleccion de base, prompt e hiperparametros |
| `test` | 886 | holdout final, una sola vez |

El total son 2490 casos de 77 familias. Hay 18 clases del grafo, 879 bloqueos
por affordance, 75 politicas contextuales y 30 entradas adversariales. Las
familias no se reparten entre splits y el holdout nunca se exporta a SFT.

El curriculo de refinamiento conserva los 978 casos base de `train`, 942
variantes con pista `unknown` y 711 variantes con una pista de reglas valida
pero semanticamente equivocada: 2631 filas SFT. Esto entrena el caso real en el
que una parafrasis dificil activa una intencion plausible pero incorrecta. No
anade frases a `dev` ni al holdout. El corpus v3 corrige antes de consumir el
holdout una incoherencia: el aborto de emergencia es inmediato y no solicita
confirmacion, igual que el runtime determinista.

Hashes actuales:

```text
eval  58d0f8cf7c12cdf468da4a0e72d47eb555a6277e918364d806f617f57c77d724
train af03aa5cd0b87d71c551b17aca38d25c418f20cd2cba7e017aacda247ace975f
dev   a2dacd6bcc4a799365da2e60c2345374c47fcaa38b37d832d42ae153cb916c77
```

El manifiesto tambien fija los hashes del generador, parser, speech aid,
`SemanticInterpreter`, schema, grafo y contextos.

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

La v4 conserva exactamente los 626 casos `dev` y los 886 de holdout, sin nuevas
frases. Versiona la correccion de emergencia, el destino conocido y el rechazo
de bypass; despues refina solo `capacity` con las 711 variantes de conflicto.
Los gates no se relajan.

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
ningun runtime ROS/Gazebo/RViz activo. Se usa QLoRA rank 16, rsLoRA, loss solo
sobre respuestas, semilla fija, evaluacion `dev`, early stopping y export GGUF.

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
| `final` | 32 | 5e-5 | 3 | curriculo v5 y evaluacion por lotes |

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
`var/semantic/campaigns/hri-qwen3-1.7b-v5/`. Un resultado `dev` valido puede
rechazar el candidato sin que la ejecucion sea defectuosa: significa que no
alcanzo los gates. No se modifica `var/semantic/local_model.env` y no se consume
el holdout en ese caso.

El controlador de liberacion espera el resultado sin usar GPU. Si existe un
ganador `dev`, verifica el hash de la matriz, el commit limpio y la procedencia
del perfil antes de ejecutar una unica evaluacion `test`. Un progreso `test`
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
  --split test --repetitions 3 --allow-holdout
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
