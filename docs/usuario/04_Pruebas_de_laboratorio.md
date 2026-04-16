# Pruebas de laboratorio

## Qué se considera hoy una prueba seria

No basta con ver `status: ok`. Una pasada útil debe cubrir:

- tests Python,
- compilación Python,
- Compose válido para `sim`, `voice`, `release` y `hw`,
- campañas mock,
- trazabilidad de actividad,
- bundle de diagnóstico.

## Ruta rápida local

### Windows

```powershell
cd C:\TFG\TFG
.\scripts\validate_repo.ps1
.\scripts\doctor_tfg_host.ps1
.\scripts\collect_diagnostics.ps1
```

### Ubuntu

```bash
cd ~/TFG/TFG
./scripts/validate_repo.sh
./scripts/doctor_tfg_host.sh
./scripts/collect_diagnostics.sh
```

## Ruta ampliada mock

### Windows

```powershell
cd C:\TFG\TFG
.\scripts\run_mock_stack.ps1
.\scripts\validate_mock_campaigns.ps1
.\scripts\collect_diagnostics.ps1
.\scripts\down_tfg_stack.ps1
```

### Ubuntu

```bash
cd ~/TFG/TFG
./scripts/run_mock_stack.sh
./scripts/validate_mock_campaigns.sh
./scripts/collect_diagnostics.sh
./scripts/down_tfg_stack.sh
```

## Ruta GHCR

### Windows

```powershell
cd C:\TFG\TFG
.\scripts\validate_ghcr_release.ps1
```

### Ubuntu

```bash
cd ~/TFG/TFG
./scripts/validate_ghcr_release.sh
```

## Ruta nativa Ubuntu para preparar hardware

```bash
./scripts/check_ubuntu_prereqs.sh
./scripts/bootstrap_ubuntu_host.sh
./scripts/bootstrap_ubuntu_tfg.sh
./scripts/doctor_ubuntu_host.sh
./scripts/collect_ubuntu_audit_bundle.sh
```

## Evidencia mínima que debe quedar

- `var/mock_reports/latest.json`
- `var/diagnostics/bundles/latest.zip`
- `var/host_audit/latest/summary.json`
- `var/mock_hw/command_log.jsonl`
- `var/voice_gateway_activity/events/*.json`

## Qué sigue fuera de cierre

- `hw-release` con robot real
- DDS real en red de laboratorio
- adaptadores reales `Go2W` y `D1`
