# Contribuciones y evidencias

| Contribucion | Evidencia principal | Validacion |
|---|---|---|
| Reencuadre HRI generalista | `docs/usuario/25_Reencuadre_formal_TFG_HRI.md` | `smoke_hri_baseline.sh` |
| Grafo proactivo cerrado | `config/hri/proactive_assistant_graph.json` | `smoke_hri_coverage_matrix.sh` |
| Ontologia y affordances | `docs/usuario/22_Asistente_proactivo_y_grafo_HRI.md` | `smoke_hri_coverage_matrix.sh` |
| Router semantico versionado | `config/hri/semantic_frame.schema.json` | `smoke_hri_semantic_schema.sh` |
| Evaluacion de frases no expertas | `config/hri/non_expert_utterance_corpus.json` | `smoke_hri_utterance_eval.sh` |
| Demo ROS/Nav2/Gazebo | `docs/usuario/18_Demo_voz_simulacion_profesores.md` | `smoke_voice_nav2_contract.sh` |
| Separacion sim-to-real | `config/hri/project_phase_matrix.json` | `audit_hri_project_phases.sh` |
| Go2 seguro read-only | `config/lab/go2_real_adapter_contract.json` | `go2_lab_day.sh review` |
| Evidencia presencial Go2 | `docs/usuario/29_Evidencia_gates_Go2.md` | `smoke_go2_lab_gate_evidence.sh` |
| Parada fisica | `config/lab/go2_physical_stop_protocol.json` | `smoke_go2_physical_stop_protocol.sh` |
| Estudio usuarios no expertos | `config/hri/non_expert_user_study_protocol.json` | `smoke_hri_user_study_protocol.sh` |
| Analisis de usuarios | `tools/analyze_hri_user_study.py` | `smoke_hri_user_study_analysis.sh` |
| Release offline completo | `docs/usuario/28_Release_HRI_offline.md` | `validate_hri_offline_release.sh` |

## Comando de cierre offline

```bash
cd ~/TFG/TFG
./scripts/validate_hri_offline_release.sh
```

## Comando de readiness Go2

```bash
./scripts/go2_lab_day.sh review
```

El valor esperado antes de validar hardware real es:

```text
physical_motion_allowed=false
```
