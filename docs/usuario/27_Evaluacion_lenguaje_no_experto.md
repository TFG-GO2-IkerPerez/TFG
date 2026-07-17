# Evaluacion offline de lenguaje no experto

El asistente no depende de un LLM para entender las tareas aceptadas. Su router
cerrado se valida con un corpus separado de los playbooks funcionales:

```text
config/hri/non_expert_utterance_corpus.json
```

El corpus usa frases coloquiales y parafrasis para comprobar conversacion,
vision de solo lectura, objetos seguros, contacto bloqueado, navegacion,
contingencias, parada y perfil `HARDWARE_SAFE_LAB`.

## Ejecutar

```bash
cd ~/TFG/TFG
./scripts/smoke_hri_utterance_eval.sh
```

El informe JSON queda por defecto fuera del repo:

```text
/tmp/tfg_hri_utterance_eval.json
```

Desde el Centro de Control, el mismo gate aparece como test tecnico
`Evaluacion frases HRI`. En ese caso el lanzador fuerza la salida a:

```text
var/control_center/evidence/hri_utterance/latest.json
```

El resultado queda adjunto al run del test y puede exportarse junto con el
paquete de evidencia del Centro.

Para conservar una evidencia concreta:

```bash
TFG_HRI_UTTERANCE_REPORT="$HOME/hri_utterance_eval.json" \
  ./scripts/smoke_hri_utterance_eval.sh
```

## Interpretar

El gate exige `pass_rate=1.0`. Una frase nueva no se añade como capacidad
soportada hasta que:

1. produce un frame semántico cerrado;
2. respeta affordances y bloqueos;
3. pasa `SafetySupervisor`;
4. tiene regresión en corpus o playbook;
5. no habilita movimiento real por defecto.

El informe incluye `expectation_summary`: total de expectativas comprobadas,
expectativas superadas y desglose por prefijo (`command`, `safety`,
`semantic_interpreter`, etc.). El prefijo `semantic_interpreter` permite
confirmar que la capa de comprension no actuante tambien entiende las frases
coloquiales cubiertas, no solo que el grafo cierre el dialogo.

Esta evaluacion mide robustez determinista dentro del alcance declarado. No
pretende resolver lenguaje abierto ilimitado.
