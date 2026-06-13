"""Contrato del bridge Go2: traduce el envelope del runtime a un comando del
vendor, SIN conectar ni publicar (stub testeable). El dia de laboratorio solo hay
que rellenar `publish()` con la conexion WebRTC/AES real; el parseo, la validacion
y el mapeo ya estan hechos y testeados.

Flujo: UnitreeRealRuntime emite un envelope JSON al topic fijo
`/tfg/go2/high_level_command`. Este modulo lo valida y lo mapea a:
- Sport Mode: `rt/api/sport/request` con api_id (StopMove=1003, Move=1008, ...).
- uSLAM: `rt/uslam/client_command` con el string de enum cerrado.

Defensa en profundidad: el bridge re-valida (topic fijo, vendor_routing presente,
acrobacias bloqueadas) de forma independiente al runtime. NUNCA publica por si
mismo: el publisher por defecto lanza NotImplementedError.

Sin credenciales ni AES en este fichero (eso va fuera de git, en el laboratorio).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

# Debe coincidir con GO2_BRIDGE_TOPIC del runtime (verificado por test).
GO2_BRIDGE_TOPIC = "/tfg/go2/high_level_command"
GO2_REAL_COMMAND_SCHEMA = "tfg.go2.real_command.v1"
GO2_USLAM_COMMAND_SCHEMA = "tfg.go2.uslam_command.v1"
SPORT_REQUEST_TOPIC = "rt/api/sport/request"
USLAM_COMMAND_TOPIC = "rt/uslam/client_command"

# Acrobacias/danzas que el bridge rechaza siempre (independiente del runtime).
HARD_BLOCKED_API = {
    "FrontFlip",
    "BackFlip",
    "LeftFlip",
    "RightFlip",
    "FrontJump",
    "FrontPounce",
    "Handstand",
    "Bound",
    "MoonWalk",
    "Dance1",
    "Dance2",
    "Hello",
    "Stretch",
    "Scrape",
    "WiggleHips",
    "FingerHeart",
    "Pose",
}


@dataclass(frozen=True)
class VendorCommand:
    transport: str  # "sport_api" | "uslam_string"
    topic: str
    api_id: int | None = None
    api_name: str | None = None
    command_string: str | None = None
    parameters: dict[str, object] = field(default_factory=dict)
    is_stop: bool = False


class EnvelopeTranslator:
    def translate(self, envelope: dict[str, object]) -> VendorCommand:
        schema = envelope.get("schema")
        if schema == GO2_USLAM_COMMAND_SCHEMA:
            return self._translate_uslam(envelope)
        if schema == GO2_REAL_COMMAND_SCHEMA:
            return self._translate_sport(envelope)
        raise ValueError(f"Schema de envelope no soportado por el bridge: {schema!r}")

    def _translate_sport(self, envelope: dict[str, object]) -> VendorCommand:
        if envelope.get("topic") != GO2_BRIDGE_TOPIC:
            raise ValueError(
                f"El bridge solo acepta el topic fijo {GO2_BRIDGE_TOPIC}, no "
                f"{envelope.get('topic')!r}."
            )
        category = envelope.get("category")
        routing = envelope.get("vendor_routing")
        if category not in {"locomotion", "safety"} or not isinstance(routing, dict):
            raise ValueError(
                "Envelope de base sin vendor_routing: el bridge no traduce a Sport."
            )
        api_name = routing.get("api_name")
        if api_name in HARD_BLOCKED_API:
            raise ValueError(f"Accion {api_name} prohibida por el bridge (acrobacia).")
        is_stop = bool(routing.get("is_stop"))
        params: dict[str, object] = {}
        if not is_stop:
            capped = routing.get("capped_velocity")
            if isinstance(capped, dict):
                params.update(capped)
            src = envelope.get("parameters", {})
            if isinstance(src, dict):
                for key in ("dx_m", "dy_m", "dyaw_rad", "bounded", "stop_after"):
                    if key in src:
                        params[key] = src[key]
        api_id = routing.get("api_id")
        return VendorCommand(
            transport="sport_api",
            topic=SPORT_REQUEST_TOPIC,
            api_id=int(api_id) if isinstance(api_id, (int, float)) else None,
            api_name=str(api_name) if api_name is not None else None,
            parameters=params,
            is_stop=is_stop,
        )

    def _translate_uslam(self, envelope: dict[str, object]) -> VendorCommand:
        command_string = envelope.get("command_string")
        if not isinstance(command_string, str) or "/" not in command_string:
            raise ValueError("Envelope uSLAM sin command_string valido.")
        return VendorCommand(
            transport="uslam_string",
            topic=USLAM_COMMAND_TOPIC,
            command_string=command_string,
        )


class AbstractBridgePublisher(ABC):
    @abstractmethod
    def publish(self, vendor_command: VendorCommand) -> None:
        """Envia el comando al robot. La implementacion real abre el canal WebRTC."""


class UnimplementedBridgePublisher(AbstractBridgePublisher):
    """Publisher por defecto: marca el unico punto a rellenar en el laboratorio."""

    def publish(self, vendor_command: VendorCommand) -> None:
        raise NotImplementedError(
            "Conexion WebRTC/AES del Go2 sin implementar. Rellenar publish() en el "
            "laboratorio (sin credenciales en git): abrir el DataChannel y enviar "
            f"{vendor_command.topic} con api_id/command_string. El resto ya esta hecho."
        )


class DryRunBridge(AbstractBridgePublisher):
    """Publisher de pruebas: registra lo que se publicaria, sin tocar el robot."""

    def __init__(self) -> None:
        self.sent: list[VendorCommand] = []

    def publish(self, vendor_command: VendorCommand) -> None:
        self.sent.append(vendor_command)


class Go2Bridge:
    """Orquesta: valida/traduce el envelope y delega el envio en el publisher."""

    def __init__(
        self,
        publisher: AbstractBridgePublisher | None = None,
        translator: EnvelopeTranslator | None = None,
    ) -> None:
        self.publisher = publisher or UnimplementedBridgePublisher()
        self.translator = translator or EnvelopeTranslator()

    def handle_envelope(self, envelope: dict[str, object]) -> VendorCommand:
        vendor_command = self.translator.translate(envelope)
        self.publisher.publish(vendor_command)
        return vendor_command
