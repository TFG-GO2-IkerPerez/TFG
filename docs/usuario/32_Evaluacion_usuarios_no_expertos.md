# Evaluacion con usuarios no expertos

## Objetivo

Demostrar que el valor del TFG no es solo ejecutar comandos ROS, sino permitir
que una persona sin robotica interactue con el robot de forma natural, guiada y
segura.

El protocolo no requiere robot fisico por defecto. Puede ejecutarse sobre la
simulacion o sobre `HARDWARE_SAFE_LAB_READ_ONLY`, manteniendo movimiento fisico
bloqueado.

## Preparar pack

```bash
cd ~/TFG/TFG
./scripts/prepare_hri_user_study_pack.sh
```

Genera:

```text
var/hri_user_study/latest/pauta_usuario_no_experto.md
var/hri_user_study/latest/hoja_metricas_usuario_no_experto.md
var/hri_user_study/latest/summary.json
```

## Validar protocolo

```bash
./scripts/audit_hri_user_study_protocol.sh
./scripts/smoke_hri_user_study_protocol.sh
```

## Analizar resultados

Cuando tengas sesiones anonimas, guarda un JSON `results.json` con codigos de
sesion, tareas y metricas. No guardes nombres.

```bash
./scripts/analyze_hri_user_study_results.sh var/hri_user_study/latest/results.json
```

Genera:

```text
var/hri_user_study/analysis_latest/analysis.json
var/hri_user_study/analysis_latest/analysis.txt
```

El analisis comprueba tasas de exito, explicacion de seguridad, confianza,
naturalidad y rescates del operador frente a los umbrales del protocolo.

## Tareas cubiertas

- preguntar capacidades;
- botella verde;
- pelota naranja;
- objeto desconocido;
- marcador 32;
- persona/distancia;
- parada extrema;
- recuperacion tras bloqueo.

## Metricas

- exito o bloqueo seguro;
- numero de aclaraciones;
- seguridad entendida;
- confianza 1-5;
- naturalidad percibida 1-5.

El resultado sirve para la memoria final: si usuarios no expertos entienden las
capacidades, los bloqueos y las alternativas, la capa HRI cumple su objetivo.
