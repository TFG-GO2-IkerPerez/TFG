# Go2: Contrato De Fusion Sensorial Y Calibracion Estatica

## Estado

Contrato de diseño para la siguiente sesión presencial. No publica ROS, no
autoriza movimiento y no sustituye una validación de seguridad física.

La caracterización del 2026-07-30 registró un área azul aproximada de `2,75 m
x 2,00 m`, D455 orbital, cámara frontal del Go2 y LiDAR activo. En reposo no
se observó una cadena fresca `map -> odom -> base`, por lo que ninguna fuente
puede producir aún una meta de movimiento.

## Roles De Cada Fuente

| Fuente | Aporta | No puede afirmar por sí sola |
| --- | --- | --- |
| D455 orbital RGB/RGB-D | Contexto global, inventario visual, cambios, detecciones YOLO 2D, profundidad alineada y `CameraInfo` | Pose del robot, meta navegable, autorización de movimiento |
| Cámara frontal Go2 | Perspectiva a ras de robot, evidencia de foto e inspección cercana | Distancia fiable, identidad espacial global o ruta |
| LiDAR Go2 | Geometría local, distancia a superficies y obstáculo cercano | Clase, color, identidad semántica o pose global sin transformaciones |
| Rectángulo azul | Límite físico observado para construir la geocerca | Localización dinámica del robot u objetos |

La orbital es útil para construir y revisar un mapa visual, pero no se trata
como referencia eterna: mover su soporte, altura, zoom, orientación o cambiar
el encuadre invalida su calibración. La nueva sesión debe comprobar referencias
visuales y metadatos de montaje antes de reutilizar cualquier transformación.

## Contrato De La Camara Frontal Observada

La captura real de `/frontvideostream` del 2026-07-30 es H.264 Annex-B dentro
de CDR little-endian (`time_frame`, calidad, longitud, payload y padding). No
coincide con el relay heredado basado en un IDL de arrays JPEG. Por tanto, ese
relay y su fallback JPEG quedan fuera de cualquier sesion de hardware hasta
que un decoder H.264 generico se valide de forma aislada contra el rosbag
capturado.

Mientras tanto, el primer frame extraido es evidencia privada de perspectiva
del robot. No publica `CameraInfo`, TF, poses, metas ni autorizacion de
movimiento. El contador `time_frame` se conserva opaco: no se convierte en
timestamp ROS de captura sin una prueba del reloj del fabricante.

La bolsa observada empieza a mitad de GOP: durante la decodificacion offline
pueden aparecer avisos transitorios de PPS antes del primer frame valido. Un
relay posterior debe reiniciar su decoder ante perdida o cambio de calidad y
esperar SPS/PPS/IDR; no debe publicar una imagen parcial ni declarar una
calibracion a partir de ese flujo.

## Regla De Autoridad

Una observación de YOLO es siempre diagnóstica hasta que se cumplan todos estos
criterios en la misma sesión:

1. marco de cámara y calibración versiónados, con error aceptado;
2. pose del robot y cadena TF fresca y comprobada;
3. objeto observado con timestamp reciente, clase/confianza aceptadas y
   asociación espacial consistente;
4. geometría local LiDAR libre hacia una pose de aproximación, sin inferir
   etiquetas desde la nube;
5. objetivo dentro de una geocerca física validada y de su margen interior;
6. supervisores, parada física y completion autorizados separadamente.

Si falta un criterio, el sistema puede describir lo visto, pedir una foto o
repetir la observación, pero no genera una meta ni libera movimiento.

## Calibración Posterior

1. Marcar en el suelo el origen y cuatro esquinas del rectángulo azul con
   identificadores reproducibles; registrar su medida física y un margen
   interior conservador.
2. Fijar el soporte de la D455, fotografiar la escena y registrar altura,
   orientación y cualquier desplazamiento del soporte.
3. Capturar RGB, profundidad alineada, `CameraInfo`, nube LiDAR, cámara frontal
   y telemetría con timestamps comunes mientras el robot está quieto.
4. Construir un borrador planar solo para revisión visual. Para aceptar una
   transformación 3D se requieren correspondencias medidas y una validación de
   error; un rectángulo coplanar no basta para inventar `map_T_camera` 3D.
5. Repetir la observación de botella verde, pelota naranja y pelota azul en
   posiciones separadas de bordes, muebles y personas. Guardar detección,
   profundidad y evidencia de ausencia/falso positivo.
6. Validar de forma independiente TF, odometría, geocerca, parada física,
   supervisión y límite de micro-movimiento antes de ejecutar una sola orden
   actuante.

Si la telemetría del Go2 no publica todavía una cadena global útil, un panel
ArUco rígido sobre el lomo puede producir un candidato aislado
`map -> go2_orbital_base` a partir de la D455 ya calibrada. Requiere marcadores
medidos, consenso multi-etiqueta y health fresco; no reemplaza `base_link` ni
autoriza movimiento. El procedimiento operativo está en
[16_GO2_orbital_3d_localization_closure.md](16_GO2_orbital_3d_localization_closure.md).

## Evidencia De Partida

La evidencia privada de la sesión está en
`var/go2_lab_capture/go2-static-lab-20260730/`. Incluye RGB-D orbital, imagen
YOLO anotada, H.264 frontal, nubes LiDAR, IMU, estados, bags, plano métrico
marcado como borrador y preflight. No debe publicarse sin revisión de personas
visibles, identificadores y contenido del laboratorio.

El procedimiento reproducible que separa observación 2D, objeto localizado en
`map`, pose fresca del Go2 y candidato de aproximación está en
[16_GO2_orbital_3d_localization_closure.md](16_GO2_orbital_3d_localization_closure.md).
Hasta que complete todos sus gates presenciales, este contrato conserva
`movement_authority=none`.
