# intent_parser

## Propósito

Convierte texto controlado en una intención estructurada de alto nivel.

## Dependencias

- `pydantic`

## Entradas y salidas

- entrada: texto desde UI, audio o pruebas
- salida: `HighLevelCommand`

Parser cerrado por reglas (sin LLM): sub-parsers por prioridad sobre un
catálogo auditado de 23 acciones ejecutables (`/api/action-contract`),
con alias de localizaciones amigables para demo y desambiguación del
«para» imperativo (STOP) frente al preposicional («gira para la derecha»).

## Estado

Implementado y cubierto por `tests/test_intent_parser.py` y
`tests/test_hri_contract_integrity.py` (cada ejemplo del contrato debe
parsear a su acción declarada).
