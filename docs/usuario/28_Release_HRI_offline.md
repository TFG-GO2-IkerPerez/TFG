# Release HRI offline

Antes de usar Gazebo, Nav2 o el Go2 real se puede validar toda la capa HRI sin
robot y sin GUI:

```bash
cd ~/TFG/TFG
./scripts/validate_hri_offline_release.sh
```

El orquestador ejecuta:

1. sintaxis JSON de grafo, playbooks, schema y corpus;
2. `git diff --check`;
3. suite Python completa;
4. baseline HRI encadenado;
5. TTS local o fallback de navegador.

Cada paso deja un log. El resumen queda en:

```text
var/hri_offline_release/latest.txt
var/hri_offline_release/latest.json
```

Este gate no abre GUI, no necesita ROS gráfico y no publica movimiento. El
orquestador general `scripts/tfg_ubuntu_workstation.sh smoke` lo ejecuta antes
de pasar a `rosbag2`, ArUco, MoveIt y Nav2.

Un `PASS` significa que la capa de interacción sigue coherente. No sustituye la
validación supervisada del adaptador físico ni de la parada real.
