# AGENTS.md

## Disciplina documental del TFG

Cuando se modifiquen scripts, doctors, smokes, flujo frio, orquestadores, launchers, Ubuntu/ROS/Gazebo/Nav2/MoveIt/ArUco/Tailscale/NVIDIA o procedimientos de migracion, usa la skill local:

`$tfg-documentation-discipline` en `C:\Users\ijpg1\.codex\skills\tfg-documentation-discipline\SKILL.md`

Reglas operativas:

- actualizar la guia de usuario mas cercana en `docs/usuario/`;
- actualizar `docs/status/` si cambia una fase, riesgo o decision;
- no prometer hardware, GPU, VPN, DDS real, robot o brazo si no esta validado;
- dejar smokes/doctors con `WARN` o `PENDING` cuando dependan de login, GPU, Secure Boot, red real o hardware;
- no guardar credenciales, auth keys, passwords ni reparaciones de GRUB/boot en Git.
