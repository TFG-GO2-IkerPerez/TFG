# Roboflow Supervision Como Adaptador Opcional De Percepcion

Fecha: 2026-07-09

> Estado pre-laboratorio: Supervision es candidato, no dependencia del camino
> de control ni capacidad perceptiva aprobada. Zenoh y D-FINE tambien quedan
> fuera del runtime operativo hasta una evaluacion separada de calidad,
> latencia, memoria, compatibilidad ROS y fallos. Ninguno sustituye
> `CameraInfo`, calibracion, TF/frescura ni los gates de movimiento. Ver
> [estado pre-laboratorio](../status/11_pre_laboratory_state_2026-07-14.md).

## Decision

Roboflow Supervision se considera una libreria candidata para la capa de
postprocesado 2D de vision, pero no se incorpora todavia como dependencia
obligatoria del runtime.

La decision operativa es:

```text
modelo local de vision
  -> adaptador 2D opcional con supervision
  -> contrato interno Detection2D
  -> fusion LiDAR/camara
  -> inventario perceptivo
  -> HRI affordances
```

Supervision puede ayudar a reducir codigo especifico de cada modelo, estabilizar
IDs de objetos y generar overlays de evidencia. No sustituye LiDAR, Safety ni
los contratos ROS2 existentes.

## Encaje Con El Codigo Actual

El proyecto ya tiene un contrato propio:

- `Detection2D` representa una deteccion visual 2D.
- `PerceivedObject.from_detection(...)` convierte una deteccion 2D en objeto
  observado, no localizado ni validado.
- `/api/perception/inventory` expone objetos detectados y su estado de
  validacion.
- La fusion LiDAR/camara decide si un objeto puede pasar de observado a
  motion-ready.

Por tanto, si se adopta Supervision, debe vivir antes de `Detection2D`, no por
encima del inventario ni del HRI.

## Usos Permitidos

- Normalizar salidas heterogeneas de modelos como YOLO26, YOLO-World o D-FINE
  hacia una representacion 2D comun.
- Asignar IDs temporales con ByteTrack o BoT-SORT antes de fusionar con LiDAR.
- Filtrar regiones 2D de interes con zonas de imagen.
- Dibujar cajas, etiquetas y evidencias visuales para el Centro de Control.
- Comparar candidatos de vision con un adaptador comun en benchmarks.

## Usos Prohibidos

- No puede marcar un objeto como seguro para movimiento por si sola.
- No puede inventar distancia, altura ni pose 3D.
- No puede sustituir la validacion LiDAR/camara.
- No puede enviar imagenes a cloud.
- No puede ser requisito de parada, navegacion basica o robot real.
- No debe entrar en el gate offline obligatorio hasta que haya benchmark local
  reproducible.

## Criterios Para Adoptarla

Antes de anadirla a dependencias versionadas:

1. El adaptador debe ser opcional y fallar de forma clara si la libreria no esta
   instalada.
2. `smoke_perception_inventory.sh` debe seguir pasando sin Supervision.
3. Con Supervision habilitada, el contrato `/api/perception/inventory` no debe
   cambiar.
4. El benchmark debe medir latencia, CPU, RAM, estabilidad de IDs y perdida de
   frames.
5. La integracion no debe descargar modelos ni datos durante runtime.
6. El flujo visual-only debe seguir bloqueado para movimiento real si falta
   validacion espacial.

## Plan De Prueba Minima

Crear un spike aislado cuando toque evaluar vision real:

```text
tools/research_benchmarks/supervision_adapter_probe.py
```

Debe aceptar detecciones sinteticas o capturas locales y producir:

- detecciones normalizadas;
- IDs temporales;
- zonas filtradas;
- imagen anotada opcional bajo `var/`;
- metricas JSON de latencia y recursos.

Comandos esperados:

```bash
./scripts/smoke_perception_inventory.sh
./scripts/validate_hri_offline_release.sh
```

Si el spike toca dependencias, debe anadir un smoke propio y no modificar el
runtime principal hasta tener evidencia.

## Veredicto

Supervision es interesante como pegamento de vision 2D y como herramienta de
evidencia visual. La arquitectura correcta sigue siendo local-first:

```text
camara identifica
LiDAR valida geometria
Safety autoriza
ROS ejecuta
HRI explica
```

Adoptarla solo tiene sentido si simplifica adaptadores de modelos o mejora la
estabilidad del inventario sin aumentar fragilidad del cierre sim-to-real.
