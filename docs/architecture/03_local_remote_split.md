# Separacion local y remota

## Offboard

Se ejecuta fuera del robot:

- UI web
- ASR
- FastAPI
- parser y supervisor
- orquestacion de alto nivel

Es la parte que mas cambia y la que necesita CPU/GPU externa.

## Onboard

Se ejecuta en el robot o muy cerca de su control real:

- bridges de bajo nivel
- estado del robot
- controladores concretos
- posible maquina de estados ligera

## Motivo de la separacion

- reduce carga en el robot
- permite avanzar con mocks
- facilita demo y desarrollo desde Windows
- deja la validacion real concentrada en `Ubuntu 22.04 + Docker + CycloneDDS`

## Regla

La parte offboard puede evolucionar rapido, pero la interfaz entre offboard y onboard debe permanecer estable y documentada.

## Cadena de velocidad y perfiles (estado 2026-07-13)

En simulacion, la frontera offboard->onboard de velocidad es fail-closed: el offboard publica en `/cmd_vel`, un `nav2_collision_monitor` lo filtra a `/cmd_vel_safe`, y el robot (onboard) solo se suscribe a `/cmd_vel_safe`. Sin el monitor no hay movimiento. Un keepout de costmap replica el geofence dentro de Nav2.

Para el robot real, el onboard arranca en `HARDWARE_SAFE_LAB` (solo
lectura/parada, `physical_motion_allowed=false`). Los perfiles
`HARDWARE_MICRO_LAB`, `HARDWARE_MAPPED_LAB`, `HARDWARE_ARM_LAB` y
`HARDWARE_FULL_LAB` son rutas de software explicitamente seleccionadas y
gated. Su seleccion no abre por si sola un canal vendor: siguen haciendo falta
confirmaciones, estado de seguridad en vivo, bridge armado, informe presencial
fresco y validacion fisica. El offboard nunca hereda rutas grandes de
simulacion hacia el robot real.
