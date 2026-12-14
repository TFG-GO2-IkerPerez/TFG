# Siguientes pasos

La tarjeta operativa condensada de la siguiente sesion es
[14_GO2_sesion_presencial_mapa_voz_evidencias.md](../operations/14_GO2_sesion_presencial_mapa_voz_evidencias.md).

## Secuencia inmediata

1. Conectar robot y D455, ejecutar `ip -br link` e identificar presencialmente
   la Ethernet correcta; no reutilizar un nombre recordado.
2. Reanudar el bundle privado `go2-static-lab-20260730`, inspeccionar
   `--plan` y repetir con `--interface IFACE_VERIFICADA`:

   ```bash
   cd /home/tfgold/TFG/TFG
   export GO2_SESSION_ID=go2-static-lab-20260730
   ./scripts/go2_lab_session_bundle.py \
     --session "$GO2_SESSION_ID" \
     --resume \
     --interface IFACE_VERIFICADA \
     --plan
   ```

3. Ejecutar exclusivamente `--run-preflight`: debe dar `observation=PASS`,
   `yolo=PASS`, `relative_micro_movement=BLOCKED` y
   `object_navigation=BLOCKED`.

   ```bash
   ./scripts/go2_lab_session_bundle.py \
     --session "$GO2_SESSION_ID" \
     --resume \
     --interface IFACE_VERIFICADA \
     --run-preflight
   ```

4. Abrir `V2 00 Centro de Control.desktop`, entrar en
   `http://127.0.0.1:8010/control`, seleccionar **Robot real seguro**, verificar
   la Ethernet precargada e iniciar `HARDWARE_SAFE_LAB` tras marcar solo
   lectura. Esperar a que perfil lanzado y gateway coincidan; no usar el
   selector de fase para intentar cambiar el proceso.
5. Registrar rosbag y capturas D455 con la UI y los comandos exactos del
   bundle; no publicar control. La frontal se conserva como H.264 diagnostico
   y no se inicia el relay JPEG heredado hasta validar el decoder en replay
   aislado.
6. Probar voz solo en modo read-only y conservar transcripcion, inventario y
   respuesta. Las ordenes espaciales deben bloquearse.
7. Identificar firmware, `api_id`, topics y command-set vendor con supervisor.
8. Validar la ruta de parada fisica/vendor y medir latencia; la parada software
   del host no es un E-stop fisico certificado.
9. Medir seis o mas correspondencias 3D no coplanares y ejecutar primero el
   ajuste orbital `--dry-run`; no aceptar el manifiesto si supera los umbrales.
   Consultar el procedimiento y el contrato de estados en
   [16_GO2_orbital_3d_localization_closure.md](../operations/16_GO2_orbital_3d_localization_closure.md).
10. Tras aceptar el manifiesto, levantar exclusivamente el publicador
   `map -> camera` versionado y comprobar que YOLO produce
   `object_frame_tf_valid=true` pero conserva `robot_pose_ready=false` mientras
   el Go2 permanezca en reposo. Esta es una validacion perceptiva no actuante,
   no una autorizacion de navegacion.
11. Si la telemetria no entrega `map -> odom -> base`, medir una placa ArUco
   rigida sobre el Go2, validar en reposo el candidato aislado
   `map -> go2_orbital_base` con dos o mas etiquetas coherentes y conservar su
   health mediante `tools/check_orbital_aruco_base_pose.py --live-read-only`.
   Consultar la seccion correspondiente de
   [16_GO2_orbital_3d_localization_closure.md](../operations/16_GO2_orbital_3d_localization_closure.md).
   No sustituir `base_link` ni habilitar movimiento en esta fase.
12. Validar por separado una cadena `map -> odom -> base` fresca o el candidato
   orbital ya caracterizado, el geofence, la parada fisica y los limites de
   micro-movimiento. Solo entonces puede aparecer un candidato de aproximacion;
   el planner y SafetySupervisor siguen siendo gates independientes.
13. Generar y revisar el informe `tfg.go2.gate-report.v2`. Mientras falte un
   gate, mantener `HARDWARE_SAFE_LAB`, backend `dry_run` y
   `physical_motion_allowed=false`.
14. Solo con gates presenciales completos y un launcher actuante propiedad del
   supervisor valorar un micro-movimiento acotado,
   con rosbag y criterio de abortar previamente acordados.

## Despues de los gates fisicos

- completar calibracion de camara, `CameraInfo`, TF, sincronizacion y medida de
  error antes de usar detecciones 2D para localizacion; una coordenada en
  `map` sin pose fresca del Go2 sigue siendo solo observacion;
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
con mapa real, parada fisica, localizacion 3D validada presencialmente, SDK2
real, D1 real o una promocion estricta del modelo. Los mocks y la simulacion
siguen siendo evidencia de software, no de hardware.
