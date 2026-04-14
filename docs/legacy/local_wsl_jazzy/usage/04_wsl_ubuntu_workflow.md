# Flujo de trabajo en Ubuntu WSL

## Objetivo

Definir el uso correcto del Ubuntu WSL2 ya preparado para desarrollo diario.

## Cuando aplica

- cuando trabajes desde Ubuntu `24.04.4` con usuario `tfg`
- cuando necesites shell Linux, ROS, ASR o HTTPS
- cuando quieras validar scripts `.sh`

## Flujo recomendado

1. Entra en Ubuntu.
2. Sincroniza la copia nativa si vienes de cambiar algo en `C:\TFG`:

```bash
cd /mnt/c/TFG
./scripts/setup_wsl_home_layout.sh
```

3. Pasa al repo nativo:

```bash
cd ~/TFG/repo
```

4. Ejecuta bootstrap y validacion:

```bash
./scripts/bootstrap_dev.sh
./scripts/validate_repo.sh
```

5. Para validaciones rapidas:

```bash
./scripts/smoke_gateway.sh
./scripts/smoke_ros_orchestrator_wsl.sh
./scripts/smoke_http_ros_bridge_wsl.sh
```

6. Para trabajo completo con UI y ROS:

```bash
./scripts/run_voice_stack_ros_wsl.sh
```

7. Para generar un reporte local del estado de WSL:

```bash
./scripts/collect_wsl_preflight_report.sh
```

## Validacion esperada

- `.venv` operativa
- workspace compilado
- gateway y orquestador listos
- WSL2 util como entorno principal de software

## Bloqueos

- acceso a la LAN del movil requiere paso adicional en Windows
- hardware Unitree real sigue siendo una validacion aparte
