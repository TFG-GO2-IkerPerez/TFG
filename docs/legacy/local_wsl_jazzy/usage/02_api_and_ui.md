# Uso de la API y la UI

## Objetivo

Documentar los contratos operativos del gateway web y la forma correcta de usar la UI movil final, ya orientada a un estilo app.

## Cuando aplica

- al integrar la web del movil
- al depurar la API del gateway
- al preparar demos internas
- al validar la orquestacion antes de tocar hardware real

## Endpoints principales

### Health check

```bash
curl http://127.0.0.1:8000/api/health
```

### Comando por texto

```bash
curl -X POST http://127.0.0.1:8000/api/text-command \
  -H "Content-Type: application/json" \
  -d '{"text":"robot, avanza medio metro","auto_confirm":false,"source":"cli"}'
```

### Comando por audio en modo mock

```bash
curl -X POST http://127.0.0.1:8000/api/audio-command \
  -F "audio=@sample.webm" \
  -F "mock_transcript=abre pinza" \
  -F "auto_confirm=false"
```

### Comando por audio en HTTPS local

```bash
curl -k -X POST https://localhost:8443/api/audio-command \
  -F "audio=@sample.wav" \
  -F "auto_confirm=false"
```

## UI web

### Rutas soportadas

- `http://127.0.0.1:8000/` para mock simple
- `https://localhost:8443/` para flujo HTTPS local
- `https://<tu-dns-de-tailscale>/` para uso real desde movil

## Estructura actual de la interfaz

### Barra superior

- identidad corta del sistema
- accion de refresco del estado
- composicion compacta tipo app movil

### Tarjeta de estado

Resume:

- gateway
- backend ASR
- canal de ejecucion
- estado actual del sistema

### Tarjeta principal de voz

- boton grande `Mantener para hablar`
- atajos visibles `Estado` y `STOP`
- control de auto-confirmacion

### Tarjeta de comandos

Da acceso a modos secundarios sin llenar la pantalla:

- `Modo rapido` abre un bottom sheet con categorias `Base`, `Brazo` y `Sistema`
- `Texto` despliega el editor solo cuando hace falta

### Bottom sheet de modo rapido

- muestra solo una familia de acciones cada vez
- reduce ruido visual frente a una cuadricula completa siempre visible
- se cierra tras ejecutar una accion

### Dock inferior

La navegacion fija del final de pantalla deja cuatro accesos estables:

- `Estado`
- `Rapido`
- `Texto`
- `STOP`

### Tarjeta de resultado

Muestra:

- transcripcion
- accion
- seguridad
- ejecucion

Tambien incluye:

- historial reutilizable de comandos
- payload tecnico en JSON

## Notas tecnicas

- si el canal indica `ROS service`, la UI sigue siendo valida
- parte del detalle de seguridad puede venir resumido por el orquestador y no por el runtime local
- los tutoriales operativos y pasos manuales del usuario viven solo en `docs/usuario`

## Validacion esperada

- `/api/health` devuelve `status=ok`
- `/api/text-command` genera un `HighLevelCommand`
- `/api/audio-command` devuelve transcripcion y resultado de seguridad
- el bottom sheet de `Modo rapido` funciona y se cierra tras ejecutar
- el bottom sheet permite cambiar de categoria sin abandonar la pantalla
- el panel `Texto` se despliega bajo demanda
- el historial guarda y reejecuta comandos recientes
- la UI sirve como PoC local y como demo movil
