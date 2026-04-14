# Arquitectura del sistema

## Objetivo

Definir la arquitectura base del TFG para control por voz de alto nivel sobre Go2W + D1 usando ROS 2 como columna vertebral.

## Cuándo aplica

- diseño del sistema
- implementación de nuevos paquetes
- revisión de responsabilidades

## Flujo principal

```text
smartphone web / pc mic / texto
            |
            v
      voice_gateway
            |
            v
        asr_backend
            |
            v
      intent_parser
            |
            v
    safety_supervisor
            |
            v
       task_manager
        |        |
        |        +--> d1_bridge
        |
        +-----------> go2_bridge
```

## Responsabilidades

- `voice_gateway`: transporte HTTP, UI y entrada/salida
- `intent_parser`: traducción de texto a intención estructurada
- `safety_supervisor`: política de validación y confirmación
- `task_manager`: orquestación del flujo de ejecución
- `go2_bridge` y `d1_bridge`: integración con hardware real
- `mock_hw`: simulación local del hardware
- `go2_d1_interfaces`: contratos compartidos ROS 2

## Validación esperada

- cada paquete tiene una responsabilidad clara
- el parser no conoce hardware
- el gateway no contiene reglas de dominio
- las interfaces compartidas no están duplicadas

## Bloqueos

- integración real depende de Ubuntu 22.04, ROS 2 Humble y hardware Unitree

