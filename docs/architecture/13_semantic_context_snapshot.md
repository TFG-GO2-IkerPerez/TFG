# Instantanea Semantica Para Modelos Locales Y Cloud

Fecha: 2026-07-10

## Decision

El modelo opcional no recibe el grafo HRI completo ni trabaja sin contexto. El
gateway construye, en cada interpretacion que necesita modelo, una instantanea
semantica acotada a partir de fuentes locales ya normalizadas:

```text
proactive_assistant_graph.json
  + /tfg/hri/action_state
  + inventory-readiness gate
  + /tfg/perception/inventory
  -> tfg.hri.semantic-context.v1
  -> local_model
  -> Gemini solo si el local no alcanza calidad suficiente
```

El modelo sigue siendo no actuante. Su salida solo puede convertirse en una
frase canonica que vuelve a pasar por `RuleIntentParser`, grafo,
`SafetySupervisor`, `TaskManager` y confirmacion ROS real.

## Contenido Permitido

La instantanea contiene:

- version real del grafo;
- modo y perfil de despliegue;
- accion/fase actual y estado busy;
- disponibilidad, freshness y gate de readiness del inventario;
- hasta 12 objetos validados con `object_id`, clase, color y affordances;
- lista cerrada de acciones semanticas disponibles.

Antes de invocar un modelo pequeno, el gateway selecciona los objetos que
coinciden con la clase/color ya extraidos de forma determinista. El inventario
completo sigue siendo la autoridad; la seleccion solo reduce ruido de prompt.

## Datos Excluidos

Nunca se incluyen en el prompt:

- `x_m`, `y_m`, `z_m`;
- distancia, bearing, pose ni `approach_goal`;
- imagenes, video o audio;
- mapas, rosbag, topicos completos o logs;
- claves API o configuracion privada;
- comandos ROS, `/cmd_vel` o parametros de movimiento.

Un `object_id` propuesto por el modelo se descarta y solo se repone si existe
una coincidencia unica en la instantanea. Cero coincidencias produce
`object_missing`; varias producen `multiple_matches`. Una accion de contacto no
declarada por las affordances produce `action_unsupported`.

## Cascada De Interpretacion

```text
rules
  -> modelo local prearrancado en loopback
  -> Gemini Structured Output
  -> rules_fallback / aclaracion
```

Reglas operativas:

- `rules` resuelve todas las frases conocidas sin usar GPU ni cuota;
- el modelo local se acepta solo con `candidate_status=proposed`, schema valido,
  politica valida y confianza minima;
- un anclaje textual inequivoco junto a un objeto unico validado puede elevar la
  confianza local de forma determinista;
- una contradiccion entre el verbo y la accion del modelo descarta el candidato;
- Gemini solo recibe el mismo snapshot si el modelo local falla o queda bajo el
  umbral;
- cualquier fallo termina en reglas/aclaracion, nunca en una accion inventada.

## Runtime Local

El runtime es Ollama nativo, headless y limitado a loopback. LM Studio no es una
dependencia del producto. Qwen3 1.7B es la base de ajuste seleccionada por
latencia y margen de VRAM. Preparar o registrar un GGUF solo crea un candidato y
no cambia el contrato activo:

```bash
export TFG_SEMANTIC_CANDIDATE_MODEL="<nombre-candidato>"
./scripts/prepare_local_semantic_model.sh \
  --target var/models/tfg-semantic-qwen3-1.7b-lora/gguf \
  --filename MODEL.gguf \
  --model-name "$TFG_SEMANTIC_CANDIDATE_MODEL" \
  --report var/semantic/candidates/model_registration.json \
  --register --warmup
```

Los artefactos quedan bajo `.deps/` y `var/semantic/`, ambos fuera de Git. El
lanzador carga exclusivamente el contrato verificado de
`var/semantic/local_model.env`, puede precargar el modelo al inicio y lo libera
durante la parada ordenada. La promocion estricta y la activacion
`guarded_operational` son niveles distintos: el estado vigente y su evidencia se
documentan en
[14_semantic_model_evaluation_and_release.md](14_semantic_model_evaluation_and_release.md).
En el nivel guarded, reglas siguen siendo la primera ruta, el modelo local solo
propone una estructura acotada y grafo/Safety conservan la autoridad. No se usa
`nvidia-smi --gpu-reset`.

## Gemini Y Clave

Gemini es fallback final. La clave se escribe solo en el fichero local ignorado
`/home/tfgold/TFG/TFG/.env`:

```bash
TFG_SEMANTIC_BACKEND=cloud
# Anade localmente la variable de Gemini a .env; nunca escribas su valor en docs.
```

No se escribe la clave en `var/`, logs, evidencia ni documentacion. El cooldown
por modelo, backoff y single-flight protegen limites bajos de RPM.

## Evidencia Local 2026-07-10 - baseline

Mediciones reales sobre los mismos 626 casos `dev`, 77 familias sin fuga entre
splits y el grafo `2026.06.proactive-assistant-graph-v3`:

| Ruta | Casos | Resultado | Latencia observada |
|---|---:|---|---:|
| Qwen3.5 4B base | 626 | 362/626; schema 100 % | p50 2559 ms, p95 3265 ms |
| Qwen3 1.7B base | 626 | 249/626; schema 100 % | p50 1232 ms, p95 1469 ms |
| Qwen3 4B base | 626 | 229/626; schema 100 % | p50 1917 ms, p95 2434 ms |

Estas mediciones justificaron seleccionar Qwen3 1.7B para el ajuste QLoRA. El
resultado posterior v8 y la activacion `guarded_operational` se mantienen en el
documento 14; no se infieren de esta baseline. Gemini sigue siendo recuperacion
final de cuota limitada. El holdout no se usa para seleccionar ni corregir.

## Gates

```bash
./scripts/smoke_semantic_interpreter_contract.sh
./scripts/smoke_semantic_local_model_config.sh
./scripts/smoke_semantic_local_model_live.sh
./scripts/smoke_semantic_gemini_config.sh
./scripts/smoke_semantic_gemini_live.sh --require-cloud
./scripts/benchmark_semantic_interpreters.sh --backend rules --compact
./scripts/prepare_semantic_interpreter_eval_corpus.sh
./scripts/train_semantic_interpreter_lora.sh --dry-run
```

Para una comparacion live con cuota controlada:

```bash
./scripts/benchmark_semantic_interpreters.sh \
  --backend cloud_gemini --live-models \
  --dataset config/hri/semantic_interpreter_model_benchmark_es.jsonl \
  --max-cases 1 --compact
```
