# Problemas conocidos

- El robot Go2 y su red de laboratorio no estan validados en este corte.
- DDS/discovery, firmware, `api_id`, topics, command-set y telemetria real
  requieren una sesion presencial supervisada.
- El bridge SDK2 esta implementado y protegido, pero permanece en `dry_run`;
  no existe evidencia de envio SDK2 real ni de parada fisica.
- La parada software del host no equivale a un E-stop fisico certificado.
- La camara 2D es read-only y no habilita localizacion 3D sin calibracion,
  `CameraInfo`, TF y sincronizacion medidos.
- Mapa, geofence, localizacion, micro-movimientos y D1/MoveIt siguen pendientes.
- La regresion v8 es 81/83 y no justifica promocion estricta ni PASS final,
  aunque schema e invariantes de seguridad sean 100 %.
- ASR/TTS local dependen de modelos y binarios ya disponibles en el host; el
  runtime no debe descargarlos.
- Los scripts deben ejecutarse con el `.venv` del repositorio o con un Python
  compatible; si faltan dependencias deben fallar de forma explicita.
