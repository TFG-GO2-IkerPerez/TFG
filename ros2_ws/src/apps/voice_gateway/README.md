# voice_gateway

## Propósito

Gestiona transporte HTTP, UI web y entrada/salida del flujo mock.

## Dependencias

- `fastapi`
- `uvicorn`
- `intent_parser`
- `task_manager`

## Entradas y salidas

- entrada: texto y audio por HTTP
- salida: transcripción, comando parseado, estado y resultado de ejecución

## Estado

Implementado para PoC local. El backend ASR real queda sujeto al entorno Ubuntu.

