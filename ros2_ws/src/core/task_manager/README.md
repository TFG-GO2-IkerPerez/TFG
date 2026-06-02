# task_manager

## Propósito

`task_manager` es la costura estable entre:

- parser,
- supervisor de seguridad,
- runtime de ejecución.

## Contrato estable

La interfaz estable del backend es `HardwareRuntime`:

- `execute(command) -> dict`
- `snapshot() -> dict`

Esto permite mantener la misma API HRI por encima del runtime.

## Backends contemplados

### Ya operativo

- `mock_runtime`

### Ya soportado como modo de gateway

- `ros_service_proxy`

En este modo el gateway delega al servicio ROS del orquestador en lugar de ejecutar el runtime local directamente.

### Preparado para futuro, no implementado aún

- `Go2WRuntime`
- `D1Runtime`

## Política

- no romper `HardwareRuntime`,
- no acoplar la API superior a un backend concreto,
- usar el mock contractual como referencia mientras no exista evidencia real de hardware.
