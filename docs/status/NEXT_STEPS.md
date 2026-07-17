# Siguientes pasos

## Secuencia inmediata

1. Ejecutar el gate HRI offline y revisar su evidencia local.
2. Confirmar en Ubuntu la disponibilidad de `faster-whisper` y Piper sin
   descargar modelos durante la sesion.
3. Ejecutar `go2_lab_static_readiness.sh` en la interfaz Ethernet correcta, en
   modo no mutante, y conservar el resultado aunque sea `WARN`.
4. Si el robot esta presente, observar solo topics permitidos y registrar
   rosbag de telemetria; no publicar control.
5. Identificar firmware, `api_id`, topics y command-set vendor con supervisor.
6. Validar la ruta de parada fisica/vendor y medir latencia; la parada software
   del host no es un E-stop fisico certificado.
7. Generar y revisar el informe `tfg.go2.gate-report.v2`. Mientras falte un
   gate, mantener `HARDWARE_SAFE_LAB`, backend `dry_run` y
   `physical_motion_allowed=false`.
8. Solo con gates presenciales completos valorar un micro-movimiento acotado,
   con rosbag y criterio de abortar previamente acordados.

## Despues de los gates fisicos

- completar calibracion de camara, `CameraInfo`, TF, sincronizacion y medida de
  error antes de usar detecciones 2D para localizacion;
- medir la zona y el geofence, y validar mapa/localizacion;
- repetir auditorias publicas y de enlaces despues de cualquier cambio de docs.

La decision vigente supera cualquier plan anterior de bridge D1/MoveIt: D1 se
mantiene solo en simulacion, sin conexion ni publicacion hacia hardware Go2.
Las demostraciones de brazo se hacen exclusivamente en Gazebo. Si existe, la
camara orbital externa es primaria y la camara Go2 solo auxiliar; un giro de
360 grados solo se considera como recuperacion acotada y explicita ante falta
de cobertura LiDAR o percepcion. `SafetySupervisor` y `action_state` mantienen
la verdad de autorizacion y resultado.

## Fuera de alcance del siguiente cierre

No se deben presentar como capacidades actuales el movimiento Go2, navegacion
con mapa real, parada fisica, uso 3D de la camara, SDK2 real, D1 real o una
promocion estricta del modelo. Los mocks y la simulacion siguen siendo evidencia
de software, no de hardware.
