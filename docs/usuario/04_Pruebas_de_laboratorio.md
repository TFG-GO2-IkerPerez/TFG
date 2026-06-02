# Pruebas de laboratorio

## Que se considera hoy una prueba seria

No basta con ver `status: ok`. Una pasada util debe cubrir:

- tests Python,
- compilacion Python,
- Compose valido para `sim`, `voice`, `release` y `hw`,
- campanas mock,
- trazabilidad de actividad,
- bundle de diagnostico.

## Ruta rapida local

### Windows

```powershell
cd C:\TFG\LOCAL\LOCALTFG
.\scripts\validate_repo.ps1
.\scripts\doctor_tfg_host.ps1
.\scripts\collect_diagnostics.ps1
```

### Ubuntu o WSL

```bash
cd ~/TFG/TFG
./scripts/doctor_bootstrap_ready.sh
```

## Ruta ampliada mock

### Windows

```powershell
cd C:\TFG\LOCAL\LOCALTFG
.\scripts\run_mock_stack.ps1
.\scripts\validate_mock_campaigns.ps1
.\scripts\collect_diagnostics.ps1
.\scripts\down_tfg_stack.ps1
```

Demo de voz para reunion sin robot:

```powershell
cd C:\TFG\TFG
.\scripts\run_voice_demo.ps1
```

### Ubuntu o WSL

```bash
cd ~/TFG/TFG
./scripts/doctor_bootstrap_ready.sh --with-mock
```

## Ruta GHCR

### Windows

```powershell
cd C:\TFG\LOCAL\LOCALTFG
.\scripts\validate_ghcr_release.ps1
```

### Ubuntu

```bash
cd ~/TFG/LOCAL/LOCALTFG
./scripts/validate_ghcr_release.sh
```

## Ruta nativa Ubuntu para preparar hardware

```bash
cd ~/TFG/LOCAL/LOCALTFG
./scripts/bootstrap_native_tfg.sh
cd ~/TFG/TFG
./scripts/doctor_bootstrap_ready.sh
```

## Evidencia minima que debe quedar

- `var/mock_reports/latest.json`
- `var/diagnostics/bundles/latest.zip`
- `var/host_audit/latest/doctor_bootstrap_ready_summary.json`
- `var/mock_hw/command_log.jsonl`
- `var/voice_gateway_activity/events/*.json`

## Demo de voz actual

La campania `professor_voice_demo` cubre voz/texto, confirmaciones, navegacion simulada, snapshot, aproximacion a ArUco e inspeccion de marcador. Es la ruta recomendada para ensenar avances sin robot fisico.

## Que sigue fuera de cierre

- `hw-release` con robot real
- DDS real en red de laboratorio
- adaptadores reales `Go2W` y `D1`
