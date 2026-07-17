# Mejoras y riesgos

## Mejoras inmediatas

- Ejecutar el protocolo presencial de
  `docs/operations/09_go2_real_safety_lab_validation.md` antes de considerar
  cualquier publisher real.
- Mantener `HARDWARE_SAFE_LAB` como perfil read-only y usar la red solo para
  inspeccion de observabilidad; no publicar comandos durante readiness.
- Ejecutar `validate_hri_offline_release.sh`, `audit_public_repo.sh`,
  `audit_docs_links.sh` y los smokes del bridge antes de una sesion.
- Confirmar disponibilidad local de `faster-whisper` y Piper sin descargas en
  runtime.
- Completar evidencia v2 solo con observacion presencial real, supervisor,
  ruta de parada, rosbag y nota trazable. Nunca rellenar un gate con PASS por
  tener el software implementado.

## Riesgos

- La regresion v8 81/83 conserva dos fallos; aunque schema y seguridad son 100 %,
  el resultado no es una promocion estricta ni una garantia de lenguaje general.
- El modelo local, Gemini y cualquier ASR/TTS son auxiliares del flujo HRI; no
  tienen autoridad de ejecucion ni deben recibir secretos, imagenes, audio,
  rosbags o telemetria extensa.
- La deteccion 2D de la camara externa primaria no da posicion 3D. Sin
  calibracion privada valida, fresca y con SHA-256 coincidente, `CameraInfo`, TF,
  sincronizacion y error medido, la percepcion queda en observacion. La camara
  Go2 es solo diagnostico y no se permite asociar bbox externas con su LaserScan.
- El backend SDK2 y los guards son software offline/gated. No prueban firmware,
  topics, latencia ni parada fisica del Go2.
- Un `api_id`, topic o command-set incorrecto puede invalidar cualquier intento
  de integracion fisica aunque los tests locales pasen.
- DDS/discovery, mapa, geofence, localizacion y D1 dependen de interfaces y
  condiciones de laboratorio aun no verificadas.

## Regla de cierre

No declarar PASS final mientras no exista evidencia presencial completa y
revisada. El estado correcto hasta entonces es pendiente o bloqueado fisico.
