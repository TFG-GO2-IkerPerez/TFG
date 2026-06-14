# Checkpoint de realidad - 2026-06-13

> Documento historico. El checkpoint operativo actual es
> [08_reality_checkpoint_2026-06-14.md](08_reality_checkpoint_2026-06-14.md).
> En esta fecha las capas Go2 real aun estaban fuera de `main`; despues quedaron
> integradas como software offline/gated, sin validacion fisica todavia.

## Estado real del proyecto

`main` debe entenderse como la base estable de simulacion y HRI sin robot real.
La funcionalidad de producto ya no es una demo suelta: el flujo canonico es el
Centro de Control, que arranca y supervisa el gateway de voz, escenarios de
simulacion, visualizadores nativos y panel tecnico.

Lo que esta cerrado en `main`:

- HRI conversacional por grafo cerrado, sin LLM controlando ROS.
- Router semantico determinista con `semantic_frame`.
- Cola de acciones, confirmaciones, anti-replay y parada extrema.
- Centro de Control como UI canonica; `/demo` queda como panel avanzado.
- Simulacion Gazebo/Nav2/RViz con escenarios `lab_*`.
- Seguridad simulada fail-closed: `/cmd_vel -> collision_monitor -> /cmd_vel_safe`.
- Mocks ROS sustituibles para camara, ArUco, entorno y brazo D1.
- Gates offline y smokes sin robot.

Lo que no esta cerrado:

- Movimiento real del Go2.
- Mapa real del laboratorio.
- Canal de parada fisica homologado.
- Bridge real Go2/D1 con publicacion activa.
- Vision inteligente real; por ahora se trata como observacion o mock.
- Brazo D1 real con MoveIt validado.

## Frontera sim-to-real

La simulacion puede ejecutar rutas amplias y escenarios ricos. El robot real no
hereda esas rutas: empieza en `HARDWARE_SAFE_LAB`, donde solo se permite
observabilidad, snapshot/camara si el bridge existe, rosbag, estado, voz y
parada. Los micro-movimientos y navegacion real requieren otra fase y gates
presenciales.

## Politica de voz

Piper local es el TTS por defecto. Si Piper no genera audio, el sistema mantiene
la respuesta en texto. No se activa voz del navegador de forma automatica porque
en pruebas genero doble voz y degradacion del flujo half-duplex.

## Criterio para mergear nuevas capacidades

Una capacidad nueva debe cumplir antes de llegar a `main`:

1. contrato cerrado y documentado,
2. tests unitarios de parser/gateway/safety/runtime,
3. smoke offline sin robot si aplica,
4. evidencia en Ubuntu nativo,
5. documentacion actualizada,
6. sin artefactos privados ni logs en Git,
7. si toca hardware real, modo `audit_log` primero y publicacion real solo con
   gates presenciales.

## Riesgos abiertos

- Riesgo historico ya resuelto: las capas Go2 real dejaron de estar solo en ramas
  de integracion y pasaron a `main` como preparacion offline/gated. La validacion
  fisica sigue pendiente.
- Los scripts ejecutados en worktrees limpios necesitan venv explicito o una
  comprobacion de dependencias mas clara.
- La documentacion historica es extensa; el indice y este checkpoint deben
  actuar como entrada principal para evitar leer estados antiguos como si fueran
  actuales.
