# Interfaces publicas

## Contrato HRI minimo

### Servicio

- `/hri/submit_high_level_command`
- tipo: `go2_d1_interfaces/srv/SubmitHighLevelCommand`

### Mensajes

- `go2_d1_interfaces/msg/HighLevelCommand`
- `go2_d1_interfaces/msg/ExecutionResult`

## Semantica

### Entrada de alto nivel

Debe transportar:

- texto original y normalizado
- accion
- objetivo
- parametros serializados
- fuente
- confianza
- necesidad de confirmacion
- `auto_confirm` como compatibilidad historica
- `confirmation_count` para contar confirmaciones humanas explicitas

### Resultado de ejecucion

Debe transportar:

- aceptado o rechazado
- ejecutado o no
- confirmacion requerida o no
- confirmaciones requeridas y confirmaciones aportadas
- estado antes y despues
- motivo o razon de bloqueo
- metadatos de ejecucion

La doble confirmacion es obligatoria para acciones de brazo real y queda
representada en `required_confirmations=2`. Un cliente no debe convertir
`auto_confirm=true` en doble confirmacion.

## Mocks obligatorios

- `mock_hri_input`
- `mock_go2_bridge`
- `mock_d1_bridge`
- `mock_robot_state`
- `mock_execution_feedback`

## Regla

Si una interfaz existe, debe existir tambien un mock que la implemente con la misma firma y el mismo comportamiento contractual basico.
