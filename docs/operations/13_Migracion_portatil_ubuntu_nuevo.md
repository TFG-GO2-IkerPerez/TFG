# Migracion a portatil Ubuntu nuevo

## Objetivo

Cambiar el host canonico del TFG desde el Ubuntu nativo viejo a un portatil mas
moderno sin arrastrar caches, configuraciones rotas ni rutas antiguas. El nuevo
host debe quedar validado antes de usarlo para simulacion, percepcion YOLO26 o
robot real.

La regla principal es:

```text
Git + base fria + scripts frios + gates de aceptacion
```

No se considera migracion valida copiar manualmente `build/`, `install/`, `log/`,
`var/`, `.venv`, `.deps` o configuraciones privadas del host viejo como fuente de
verdad.

## Decision de sistema operativo

Usar **Ubuntu 22.04 LTS nativo** como primera opcion.

Motivo: el stack actual esta homologado sobre ROS2 Humble. Ubuntu 24.04 implica
cambiar de distribucion ROS o mantener Humble fuera de su plataforma principal,
lo que aumenta riesgo justo cuando se busca estabilidad. Ubuntu 24.04 solo debe
abrirse como rama de migracion ROS posterior.

## Estado que debe viajar por Git

Antes de preparar el portatil nuevo, en el host actual:

```bash
cd ~/TFG/TFG
./scripts/export_ubuntu_migration_manifest.sh
git status --short --branch
```

Despues:

1. revisar los cambios locales;
2. commitear lo que deba ser parte del producto;
3. empujar la rama a GitHub;
4. confirmar que el nuevo portatil clona exactamente esa rama.

Si hay trabajo experimental que no debe ir a `main`, crear una rama corta y
pushearla. Evitar transferir el estado mediante carpetas sueltas porque rompe la
trazabilidad y mezcla evidencias con codigo.

## Que no debe viajar como codigo fuente

No copiar como estado canonico:

- `build/`
- `install/`
- `log/`
- `var/voice_nav2_demo/`
- `var/control_center/`
- `var/hri_offline_release/`
- `var/rosbags/`
- `.venv/`
- `.deps/`
- `.env`, `compose/.env` o secretos

Las evidencias utiles se exportan como artefactos o informes, pero el nuevo host
debe poder regenerarlas con scripts.



## Dimensionamiento de disco recomendado

El host viejo tiene una particion raiz de unos 219 GiB con 177 GiB usados. La
parte grande no es el repo: `~/TFG/TFG` ronda los 2 GiB. La ocupacion anomala
esta en `/var/lib/containerd`, asociada a cache de compilacion Docker/BuildKit
acumulada por builds repetidos.

Lectura actual del host viejo:

```text
/                 219 GiB aprox., 86% usado
/home/tfgold/TFG  2.1 GiB aprox.
/var              160 GiB aprox.
/var/lib/containerd 152 GiB aprox.
Docker Build Cache 160.7 GB, reclaimable 152.1 GB
```

Para el portatil RTX, si el maximo disponible para Ubuntu es 150 GB, reservar
los **150 GB completos**. Es suficiente para ROS2, Gazebo/RViz2, modelos YOLO,
datasets pequenos de laboratorio, rosbags controlados, snapshots y builds Docker
puntuales, siempre que no se acumulen caches. Gate minimo: 140 GiB de raiz y al
menos 45 GiB libres despues del bootstrap.

No copiar `/var`, caches Docker, `build/`, `install/`, `log/`, `.venv`, `.deps`
ni evidencias pesadas del host viejo. Si Docker vuelve a crecer, revisar antes
de borrar:

```bash
docker system df -v
```

Y limpiar solo cuando no haya builds en curso ni contenedores necesarios:

```bash
./scripts/prune_docker_build_cache.sh --dry-run
./scripts/prune_docker_build_cache.sh --execute --older-than 168h
# mas agresivo y manual, solo si se acepta reconstruir imagenes y caches:
docker system prune -a
```

El doctor del host acelerado valida ahora:

- raiz Ubuntu >= 140 GiB;
- espacio libre >= 45 GiB;
- cache Docker BuildKit <= 40 GiB por defecto, o WARN si supera ese umbral.
  Durante rebuilds pesados de imagenes ROS/Gazebo se puede aceptar hasta 50 GiB
  (`--max-cache-gib 50` o `TFG_MAX_DOCKER_BUILD_CACHE_GIB=50`) si quedan al
  menos 45 GiB libres en `/`; para discos ajustados, usar 30 GiB.

## Toolchain IA y librerias externas

La separacion arquitectonica sigue siendo obligatoria:

- Runtime ROS/robot: ROS2 Humble, Nav2, MoveIt, `geometry_msgs`, `sensor_msgs`,
  `tf2` y contratos propios del proyecto.
- Workspace de agentes/desarrollo: herramientas flexibles para busqueda,
  indexado, memoria, analitica de evidencias y documentacion.

`turbovec` puede evaluarse en el segundo grupo, no en el primero. Es interesante
para indices locales de embeddings/documentacion/evidencias porque ofrece Rust +
Python, compresion TurboQuant y busqueda local. No debe convertirse en dependencia
de nodos ROS, `TaskManager`, `SafetySupervisor`, adaptadores de movimiento ni
contratos que vayan al robot. Si se prueba, que sea en `.deps/agent_tools/`,
`tools/` o `privado/`, con lock de version y benchmarks offline.

El nuevo Codex/agente debe preferir:

- `codegraph` para entender simbolos y flujos antes de editar;
- `agentmemory` solo como memoria auxiliar si esta sano, sin depender de exports
  gigantes ni meter secretos;
- `understand-anything` para documentacion externa, no para runtime;
- busqueda web solo para dependencias/modelos/herramientas actuales que cambian;
- `tools/build_agent_context_index.py` para crear un indice local de contexto y,
  opcionalmente, TurboVec para acelerar busquedas vectoriales offline.

Preparacion recomendada del agente:

```bash
./scripts/prepare_agent_toolchain.sh --build-index --include-private
# opcional, con red y si se quiere evaluar TurboVec:
./scripts/prepare_agent_toolchain.sh --install-turbovec --build-index --include-private
```

## Perfil recomendado del portatil nuevo

El portatil objetivo previsto tiene GPU NVIDIA RTX 4060 Laptop con 8 GB de VRAM.
El proyecto no fija a mano una version concreta de driver: se usa el driver
recomendado por Ubuntu (`ubuntu-drivers`) y se valida que el resultado no vuelva a
caer en `llvmpipe`.

Doctor especifico del host acelerado:

```bash
cd ~/TFG/TFG
./scripts/doctor_ubuntu_accelerated_host.sh
```

Criterios de aceptacion del perfil acelerado:

- Ubuntu 22.04 nativo, no WSL.
- `nomodeset` desactivado.
- `nvidia-smi` operativo.
- GPU detectada compatible con `RTX 4060` o regex configurada en
  `TFG_EXPECTED_GPU_REGEX`.
- VRAM total al menos `7000 MiB` por defecto (`TFG_MIN_GPU_MEMORY_MIB`).
- En sesion grafica, renderer OpenGL no debe ser `llvmpipe`/software.
- Docker, ROS2, RViz2 y Gazebo visibles tras bootstrap.

Este doctor no instala nada y no toca GRUB. Si falla, se corrige el host antes de
usar el Centro de Control como entorno principal.

## Preparacion del portatil nuevo

En el portatil nuevo, instalar Ubuntu 22.04 y actualizar el sistema base. Luego
copiar la carpeta `base fria/` desde el repo, USB o GitHub, y ejecutar:

```bash
bash "base fria/00-preparar-acceso.sh"
```

Este paso deja SSH, firewall y Tailscale preparados. Desde Windows se entra por:

```powershell
ssh <usuario>@<ip-del-portatil>
```

Despues, en el portatil nuevo:

```bash
bash "base fria/01-instalar-stack-tfg.sh"
```

El bootstrap usa `main` como fuente canonica. `TFG_BRANCH` queda reservado para
una rama temporal revisada de forma explicita; no se necesita en una migracion
normal.

## Bootstrap caliente tras clonar

Cuando el repo ya exista:

```bash
cd ~/TFG/TFG
./scripts/tfg_ubuntu_workstation.sh setup --headless
./scripts/tfg_ubuntu_workstation.sh validate
```

Solo desde la sesion grafica local del portatil:

```bash
cd ~/TFG/TFG
DISPLAY=:0 WAYLAND_DISPLAY=wayland-0 XDG_RUNTIME_DIR=/run/user/1000 \
  ./scripts/smoke_tfg_control_center_graphical.sh
```

## Configuracion grafica y acceso remoto

El portatil nuevo debe usar su sesion GNOME local como sesion principal. Windows
queda solo como cliente de escritorio remoto y navegador.

Comprobaciones en Ubuntu:

```bash
systemctl --user status gnome-remote-desktop.service
grdctl status
hostname -I
```

Si Windows muestra error de autenticacion a nivel de red, el `.rdp` debe usar CredSSP/NLA activo:

```text
enablecredsspsupport:i:1
authentication level:i:2
prompt for credentials:i:1
```

No guardar claves ni passwords en Git.


## Gate agregado de migracion

Antes de mover la rama al portatil nuevo, ejecutar en el host actual:

```bash
cd ~/TFG/TFG
./scripts/validate_migration_readiness.sh --source-host --allow-dirty
```

Ese modo permite trabajo local sucio para auditar la preparacion y tambien
comprueba que se puede generar y verificar un bundle publico de handoff. La
migracion real exige dejar el repo limpio. Cuando ya este commiteado y pusheado:

```bash
./scripts/validate_migration_readiness.sh --source-host --full
```

En el portatil nuevo, tras instalar la base fria y clonar la rama exacta:

```bash
./scripts/validate_migration_readiness.sh --target-host --full
```

`--target-host --full` es el gate final: exige host acelerado valido, suite,
release offline, inventario hardware simulado y `lab_discovery`.

## Comparacion source-target

Guardar el manifiesto generado en el host viejo como evidencia de origen. En el
portatil nuevo, tras clonar la rama exacta, generar un manifiesto destino y
comparar ambos:

```bash
cd ~/TFG/TFG
./scripts/accept_ubuntu_migration_target.sh \
  --source-snapshot /ruta/tfg_source_migration_snapshot_<timestamp>.tar.gz \
  --step-timeout 1200
```

El comparador exige mismo remoto, rama y commit. En `--target-host` tambien
comprueba Ubuntu 22.04, rutas criticas del repo, `nvidia-smi`, GPU compatible con
RTX 4060 y VRAM minima.

`accept_ubuntu_migration_target.sh` genera manifiesto destino, ejecuta el
comparador y lanza `validate_migration_readiness.sh --target-host --full`.

El modo recomendado es copiar al portatil nuevo el
`tfg_source_migration_snapshot_*.tar.gz` generado por el host origen y pasarlo a
`accept_ubuntu_migration_target.sh --source-snapshot`. El script extrae el
`source_manifest.json` y deja evidencia completa en `var/migration/target-acceptance/`.

## Gates de aceptacion del nuevo host

El portatil nuevo no pasa a ser canonico hasta que estos comandos pasen o queden
con `WARN` justificado por hardware no critico:

```bash
cd ~/TFG/TFG
./scripts/doctor_bootstrap_ready.sh
./scripts/doctor_ubuntu_robotics_tools.sh
./scripts/doctor_ubuntu_accelerated_host.sh
./scripts/validate_hri_offline_release.sh
./scripts/audit_perception_inventory_contract.sh \
  --generate-lab-discovery --seed 42 --min-objects 8 --max-objects 8 --mode hardware
./scripts/smoke_tfg_control_center.sh
```

Desde GNOME local:

```bash
DISPLAY=:0 WAYLAND_DISPLAY=wayland-0 XDG_RUNTIME_DIR=/run/user/1000 \
  ./scripts/smoke_tfg_control_center_graphical.sh
```

Para validar el modo de laboratorio simulado con objetos aleatorios:

```bash
TFG_DISCOVERY_SEED=42 TFG_DISCOVERY_MIN_OBJECTS=8 TFG_DISCOVERY_MAX_OBJECTS=8 \
  ./scripts/smoke_lab_discovery_hri.sh
```

## Validacion visual de simulacion

Una vez instalado:

```bash
cd ~/TFG/TFG
./scripts/tfg_control_center.sh
```

Desde el Centro de Control:

1. seleccionar `lab_discovery`;
2. lanzar simulacion;
3. confirmar que Gazebo y RViz2 se abren como ventanas nativas;
4. comprobar que el inventario orbital inicial aparece fresco y validado sin
   giro de la base;
5. pedir una actualizacion perceptiva y verificar que conserva la fuente orbital;
6. solo si falta cobertura espacial, ejecutar la recuperacion explicita
   `in_place_360` y comprobar que no introduce traslacion;
7. pedir una accion sobre un objeto descubierto;
8. pulsar parada roja y confirmar limpieza del runtime.

## Validacion de percepcion YOLO26

La percepcion real no debe depender de descargas en runtime. Preparar pesos y
manifiesto fuera de la ejecucion de robot:

```bash
./scripts/prepare_yolo26_perception.sh
./scripts/export_yolo26_perception.sh \
  /ruta/best.pt /ruta/evaluation.json /ruta/acceptance.json \
  .deps/perception/deployment onnx
```

Luego definir:

```bash
export TFG_YOLO26_WEIGHTS="$PWD/.deps/perception/deployment/yolo26_lab.onnx"
export TFG_YOLO26_DEPLOYMENT_MANIFEST="$PWD/.deps/perception/deployment/deployment_manifest.json"
```

`HARDWARE_SAFE_LAB` puede arrancar en observacion. Perfiles con movimiento deben
fallar si el manifiesto no existe, no coincide o no esta aceptado.

## Criterio para apagar el host viejo

No retirar el Ubuntu viejo hasta que el nuevo tenga:

- repo clonado desde Git y en rama correcta;
- gates offline verdes;
- Centro de Control arrancando;
- smoke grafico abriendo Gazebo/RViz2;
- `lab_discovery` con inventario y accion sobre objeto;
- GNOME Remote Desktop o SSH estable;
- evidencia nueva en `var/` generada por el propio portatil.

El host viejo queda como fallback hasta cumplir estos puntos.

## Resultado esperado

Al terminar, el flujo diario vuelve a ser:

```bash
cd ~/TFG/TFG
./scripts/tfg_control_center.sh
```

Y la validacion tecnica:

```bash
./scripts/validate_hri_offline_release.sh
./scripts/smoke_lab_discovery_hri.sh
```
