---
applyTo: "**"
---

- Prioriza bugs funcionales, seguridad, contradicciones entre workflows, scripts y documentación, y riesgos operativos reales.
- Este repositorio es profesor-facing: evita sugerencias que añadan narrativa meta, historial de migración, referencias a Codex/IA o notas de laboratorio en `README.md` y `docs/`.
- Mantén consistencia con estas decisiones activas:
  - `Ubuntu 22.04 + ROS 2 Humble + CycloneDDS` como base canónica.
  - `Windows + Docker Desktop` solo para `dev`, `voice`, `sim` y validación de release.
  - Política de ramas: `PR + validate + 0 approvals`.
  - GHCR público solo para consumo estable (`stable`, `vX.Y.Z`) y paquetes `*-internal` para `integration` y `sha-*`.
- En documentación pública, señala ortografía o acentuación solo si afecta al tono técnico y profesional del repositorio.
