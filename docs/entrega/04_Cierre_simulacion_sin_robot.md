# Cierre de fase: simulacion sin robot real

## Alcance cerrado

La fase cerrada corresponde al sistema HRI sin robot fisico:

- panel de voz y texto,
- router semantico cerrado,
- dialogo proactivo por grafo,
- affordances por objeto,
- `SafetySupervisor`,
- simulacion ROS2 Humble con Gazebo, Nav2 y RViz2,
- mocks ROS sustituibles de camaras, ArUco y brazo D1,
- TTS local Piper o fallback textual,
- smokes y evidencia repetible.

No se declara cerrado el Go2 real. El robot fisico queda para un goal futuro
con acceso al laboratorio, supervisor, zona medida, parada fisica y adaptador
Unitree homologado.

## Evidencia vigente

El cierre no depende de nombres de directorio historicos. La evidencia canonica
de simulacion es `var/simulation_release/latest.json`; solo es valida cuando su
schema es `tfg.simulation-release.v2`, el estado es `PASS`, esta completa, exige
evidencia grafica, coincide con el `HEAD` actual y sigue dentro de su ventana de
frescura.

Tras completar el release final de simulacion se ejecuta el gate no actuante:

```text
./scripts/validate_pre_lab_release_gate.sh
```

Su resultado canonico es `var/pre_lab_release/latest.json`. Combina la evidencia
final de simulacion con rehearsal Go2 seguro, static readiness en modo audit-only
y el paquete documental. No configura red, no ejecuta probe real, no publica
movimiento y mantiene `physical_motion_allowed=false`.

La ausencia de robot, supervisor o parada fisica validada antes del laboratorio
no se rellena con evidencia sintetica ni bloquea este cierre de simulacion. Esos
gates se registran como `DEFERRED_TO_SUPERVISED_LAB` y deben superarse en una
sesion posterior antes de cualquier autorizacion fisica.

## Que se puede demostrar sin robot

- Usuario no experto da una frase o usa la interfaz.
- El sistema reconoce la intencion y muestra parametros.
- El grafo HRI propone, aclara o bloquea segun el objeto.
- La accion segura se confirma.
- La base se mueve realmente en Gazebo/Nav2.
- RViz2 muestra escena, TF, estado, estaciones, mocks y trayectoria.
- El boton de parada extrema corta el flujo y publica parada logica.
- Las acciones de vision y brazo se ejecutan como mocks ROS explicitamente
  etiquetados para sustitucion futura.

## Frontera no cerrada

Queda fuera de esta fase:

- movimiento real del Go2,
- mapa real del laboratorio,
- geofence fisico medido,
- parada fisica validada,
- adaptador Unitree de locomocion,
- integracion real del D1,
- vision real inteligente sobre camaras del robot.

El valor de esta separacion es que la demo sin robot queda estable y defendible
sin contaminarla con permisos fisicos no homologados.
