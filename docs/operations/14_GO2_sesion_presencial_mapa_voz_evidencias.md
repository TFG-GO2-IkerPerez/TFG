# Go2: Tarjeta De Sesion Presencial

Fecha de preparacion: 2026-07-29

Objetivo: aprovechar una sesion con el Go2, la D455 orbital y el operador para
obtener primero evidencia estatica, construir una referencia espacial medida y,
solo si los gates fisicos pasan, probar movimiento relativo controlado y valorar
una aproximacion a objeto. El brazo real queda fuera de alcance.

## Resultado Que Si Esta Preparado

- Bundle privado reanudable con preflight, rosbag, capturas y analisis offline.
- D455 orbital como fuente RGB-D primaria.
- Camara frontal Go2 como apoyo diagnostico y fotografia cercana.
- Perfil YOLOE local de botella verde, pelota naranja y pelota azul, ligado a
  pesos e informe por SHA-256.
- Calculo offline reproducible de `map_T_camera`.
- Voz read-only, HRI, reglas, modelo local, SafetySupervisor y TaskManager.
- Bridge SDK2 cerrado para `Move` y `StopMove`, con autorizacion, allowlist,
  telemetria terminal y gates fail-closed.

Esto reduce la programacion presencial, pero no sustituye tres mediciones que
solo existen con hardware: interfaz y dominio reales, geometria/calibracion del
laboratorio y parada vendor/fisica.

## Ruta Minima En El Centro De Control

La interfaz canonica es `http://127.0.0.1:8010/control`. El panel tecnico del
gateway en el puerto 8000 no sustituye al Centro de Control.

1. Abrir `V2 00 Centro de Control.desktop` una sola vez.
2. Entrar en **Robot real seguro**.
3. Verificar la interfaz Ethernet que aparece precargada. No aceptar una
   interfaz de dock o Wi-Fi solo porque este activa.
4. Mantener activados preflight y visualizadores, marcar la confirmacion de
   solo lectura y pulsar **Iniciar modo Go2 seguro**.
5. No continuar hasta ver simultaneamente:
   - `Gateway: activo`;
   - estado de arranque `HARDWARE_SAFE_LAB listo`;
   - `Perfil lanzado: hardware safe lab / hardware safe lab`;
   - movimiento `BLOQUEADO`.
6. Iniciar el rosbag desde la pestaña tecnica y realizar observacion, camaras,
   inventario y voz.
7. Usar **Verificar fase activa** solo para comprobar el perfil ya lanzado.
   Este control no cambia procesos, no promociona el runtime seguro y no
   habilita movimiento.

Si el proceso esta activo pero el gateway no confirma el mismo perfil, parar
desde el Centro, conservar `start.log` y repetir el arranque. No corregir la
pantalla seleccionando manualmente otra fase.

### Semaforo De Preparacion

| Indicador UI | Para observacion | Para movimiento |
| --- | --- | --- |
| Perfil lanzado y gateway coinciden | Obligatorio | Obligatorio |
| Gateway y ASR activos | Obligatorio | Obligatorio |
| Inventario/health fresco | Obligatorio para objetos | Obligatorio |
| Release evidence y command-set | Informativo | Obligatorio |
| Bridge SDK2 armado y fresco | No | Obligatorio |
| Telemetria de motion gates | No | Obligatorio |
| Doble confirmacion humana | No | Obligatorio por accion |

Un indicador rojo o ausente mantiene la sesion en observacion. La UI no permite
convertir un perfil `HARDWARE_SAFE_LAB` en `HARDWARE_MICRO_LAB` mediante un
cambio de selector.

## Frontera Honesta

| Nivel | Estado antes de conectar | Resultado presencial requerido |
| --- | --- | --- |
| Observacion, YOLO 2D, voz y captura | Preparado | Confirmar topics, frames, cadencia y objetos reales |
| Mapa visual medido | Herramientas preparadas | Medir limites, obstaculos, pose inicial y correspondencias |
| Micro-movimiento relativo | Implementado pero bloqueado | Validar identidad, parada, zona, telemetria y completion |
| Navegacion autonoma a objeto | No acreditada | Requiere mapa, localizacion y adaptador de navegacion fisico validados |

El SDK2 preparado permite pasos relativos acotados mediante `Move` y parada
mediante `StopMove`. El transporte fisico uSLAM para crear/cargar mapa y
navegar a una etiqueta no esta validado todavía. Por tanto, no se debe prometer
una aproximacion autonoma a botella o pelota hasta comprobar ese transporte o
integrar una alternativa supervisada con evidencia real.

## Minuto 0-10: Inmovilizar Y Resolver Red

1. Go2 en reposo, zona libre y operador junto a la parada vendor.
2. Fijar fisicamente la D455; no moverla despues de calibrar.
3. Conectar Ethernet y ejecutar:

   ```bash
   cd /home/tfgold/TFG/TFG
   ip -br link
   export GO2_SESSION_ID=go2-mini-demo-ready-20260729
   ```

4. Sustituir `IFACE_VERIFICADA` solo tras identificar el cable:

   ```bash
   ./scripts/go2_lab_session_bundle.py \
     --session "$GO2_SESSION_ID" \
     --resume \
     --interface IFACE_VERIFICADA \
     --plan
   ```

5. Confirmar que no existe bridge de comandos activo.

## Minuto 10-25: Preflight Y Captura Estatica

Ejecutar exclusivamente:

```bash
./scripts/go2_lab_session_bundle.py \
  --session "$GO2_SESSION_ID" \
  --resume \
  --interface IFACE_VERIFICADA \
  --run-preflight
```

Resultado inicial correcto:

```text
observation=PASS
yolo=PASS
relative_micro_movement=BLOCKED
object_navigation=BLOCKED
activation=none
```

Volver a imprimir `--plan` y ejecutar sus pasos read-only en este orden:

1. `record_read_only_rosbag`;
2. `capture_orbital_d455`;
3. `capture_front_diagnostic`, solo si el topic frontal real existe;
4. consultas de voz read-only;
5. analisis offline.

El bag debe cubrir, cuando existan, RGB, profundidad alineada, CameraInfo,
LaserScan/nube, TF, odometria, telemetria Unitree, inventario, health y estados
HRI. Las fotos del movil son evidencia complementaria, no sustituyen timestamps
ni datos ROS.

## Minuto 25-45: Construir Referencia Espacial

1. Definir `map` con un origen fisico reproducible, preferiblemente una marca
   medida en el suelo. Registrar la pose inicial del Go2 respecto a ese origen.
2. Medir el perimetro transitable. Mesas, sillas, paredes y soportes se marcan
   ocupados; aplicar margen adicional para huella, error y personas.
3. Separar:
   - geofence exterior infranqueable;
   - obstaculos permanentes;
   - obstaculos moviles;
   - zona inicial de micro-movimiento;
   - objetos HRI.
4. Capturar botella verde y una pelota por vez, separadas de bordes y muebles.
5. Crear al menos seis correspondencias 3D no coplanares para
   `orbital-map-correspondences.json`.
6. Ejecutar primero el paso `calibrate_orbital_map_dry_run` del bundle.
7. Aceptar el manifiesto solo si pasa RMSE, outliers, TF, CameraInfo, revision
   de mapa y hashes.

Una sola lectura LiDAR desde reposo solo acredita el entorno local visible. No
se presenta como mapa completo del laboratorio. La imagen orbital ayuda a
dibujar y verificar limites, pero una caja 2D no crea una celda navegable ni una
pose de objeto.

## Minuto 45-60: Voz Y Parada

Primero, sin movimiento:

- `robot, estado`;
- `robot, que objetos ves`;
- `robot, saca una foto`;
- `robot, para`.

Comprobar transcripcion, respuesta Piper, inventario y evidencia de cámara. Una
respuesta visual en UI sin TTS no aprueba la prueba.

Después validar presencialmente:

- parada vendor/fisica y latencia;
- StopMove por el camino supervisado;
- identidad del robot;
- modo Sport requerido;
- telemetria fresca;
- zona despejada;
- doble confirmacion del operador;
- criterio de abortar acordado.

## Micro-Movimiento Condicional

Solo si el gate `HARDWARE_MICRO_LAB` resulta PASS:

1. avance maximo de 0,20 m;
2. StopMove y verificacion terminal;
3. retroceso maximo de 0,10 m;
4. StopMove y verificacion terminal;
5. giro maximo de 15 grados;
6. StopMove y cierre.

Cada accion se ejecuta una vez, con el operador sobre la parada, rosbag activa y
sin usar YOLO para decidir el movimiento inicial. Un timeout, ausencia de
completion, dato obsoleto o perdida de sensor cancela la fase.

El launcher canonico del Centro de Control disponible antes de conectar solo
arranca `HARDWARE_SAFE_LAB`. La fase micro no se considera disponible desde la
UI hasta que una puesta en marcha presencial lance un runtime actuante
propiedad del supervisor, con ese perfil exacto y todos los gates vivos. El
selector de fase no sustituye ese launcher.

## Aproximacion A Objetos

Solo se habilita si además existe:

- mapa/geofence revisados;
- localizacion fresca y pose inicial comprobada;
- `map -> odom -> base_link` valido;
- objeto localizado en 3D mediante RGB-depth calibrado;
- cuatro observaciones espaciales consecutivas y estables;
- objetivo de aproximacion libre y dentro del geofence;
- LiDAR local sano;
- adaptador fisico de navegacion validado;
- parada y completion ya probados.

Hasta entonces, la UI puede reconocer el objeto, describirlo y fotografiarlo,
pero debe bloquear `acercate`, `ve a`, `empuja` y cualquier contacto real.

## Criterios De Cierre

Registrar por separado:

- `OBSERVATION_PASS`: sensores, YOLO, voz y captura reales.
- `MAP_DRAFT_PASS`: referencia, limites, obstaculos, objetos y calibracion
  medidos, todavía sin autoridad de movimiento.
- `MICRO_MOVE_PASS`: pasos relativos y parada con completion autenticado.
- `OBJECT_NAV_PASS`: solo tras navegación física y aproximación verificadas.

No promover un nivel porque el anterior haya pasado. Guardar todo bajo
`var/go2_lab_capture/$GO2_SESSION_ID/` y conservar también el vídeo del móvil,
sin añadir capturas, bags, seriales, claves ni calibraciones privadas a Git.
