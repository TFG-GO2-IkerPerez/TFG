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
