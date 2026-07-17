"""Contrato del bridge Go2: traduce el envelope del runtime a un comando del
vendor, SIN conectar ni publicar (stub testeable). El dia de laboratorio solo hay
que rellenar `publish()` con la conexion WebRTC/AES real; el parseo, la validacion
y el mapeo ya estan hechos y testeados.

Flujo: UnitreeRealRuntime emite un envelope JSON al topic fijo
`/tfg/go2/high_level_command`. Este modulo lo valida y lo mapea a:
- Sport Mode: `rt/api/sport/request` con api_id (StopMove=1003, Move=1008, ...).
- uSLAM: `rt/uslam/client_command` con el string de enum cerrado.

Defensa en profundidad: el bridge re-valida (topic fijo, vendor_routing presente,
acrobacias bloqueadas y un TECHO de velocidad lineal/angular propio) de forma
independiente al runtime; rechaza fail-closed cualquier velocidad fuera de su
limite aunque el runtime la firmase. NUNCA publica por si mismo: el publisher por
defecto lanza NotImplementedError.

Sin credenciales ni AES en este fichero (eso va fuera de git, en el laboratorio).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
import math
import time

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

# Techo de velocidad PROPIO del bridge, independiente de los caps del runtime
# (defensa en profundidad real, no solo declarativa). Tiene holgura por encima de
# los valores legitimos del runtime (lineal max 0.8 m/s; angular de barrido 0.25
# rad/s), de modo que NUNCA rechaza un comando bien formado, pero un envelope
# manipulado o con un bug que pida mas (p.ej. vyaw=5.0) se rechaza fail-closed.
BRIDGE_MAX_LINEAR_MPS = 1.0
BRIDGE_MAX_ANGULAR_RADPS = 1.5
BRIDGE_MAX_SCAN_SEGMENTS = 48
BRIDGE_MAX_SCAN_STEP_HOLD_S = 8.0
BRIDGE_MAX_SCAN_TOTAL_HOLD_S = 90.0
BRIDGE_MIN_SCAN_ANGULAR_RADPS = 0.1
BRIDGE_MAX_BOUNDED_STEP_HOLD_S = 5.0
BRIDGE_MAX_BOUNDED_TOTAL_HOLD_S = 12.0
_LINEAR_VELOCITY_KEYS = ("vx", "vy")
_ANGULAR_VELOCITY_KEYS = ("vyaw", "angular_speed_rad_s")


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

    @staticmethod
    def _enforce_velocity_ceiling(params: dict[str, object]) -> None:
        """Rechaza (fail-closed) cualquier velocidad que supere el techo del bridge.

        Independiente del runtime: el bridge nunca comanda por encima de su propio
        limite de seguridad, aunque el envelope (manipulado o con bug) pida mas.
        """
        for key in _LINEAR_VELOCITY_KEYS:
            value = params.get(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                if abs(float(value)) > BRIDGE_MAX_LINEAR_MPS:
                    raise ValueError(
                        f"Velocidad lineal {key}={value} supera el techo del bridge "
                        f"({BRIDGE_MAX_LINEAR_MPS} m/s); comando rechazado."
                    )
        for key in _ANGULAR_VELOCITY_KEYS:
            value = params.get(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                if abs(float(value)) > BRIDGE_MAX_ANGULAR_RADPS:
                    raise ValueError(
                        f"Velocidad angular {key}={value} supera el techo del "
                        f"bridge ({BRIDGE_MAX_ANGULAR_RADPS} rad/s); comando "
                        f"rechazado."
                    )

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
                for key in (
                    "dx_m",
                    "dy_m",
                    "dyaw_rad",
                    "bounded",
                    "stop_after",
                    "scan_pattern",
                    "total_yaw_rad",
                    "absolute_total_yaw_rad",
                    "segment_count",
                    "segment_yaw_rad",
                    "angular_speed_rad_s",
                    "segment_duration_s",
                    "dwell_after_segment_s",
                    "total_duration_s_max",
                    "stop_after_each_segment",
                    "perception_expected",
                    "inventory_topic",
                ):
                    if key in src:
                        params[key] = src[key]
        self._enforce_velocity_ceiling(params)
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


# --- Ejecucion del barrido 360 por segmentos (finito y frenado) ---
SPORT_STOPMOVE_API_ID = 1003
SPORT_STOPMOVE_API_NAME = "StopMove"


@dataclass(frozen=True)
class ScanStep:
    """Un paso del barrido: rotar un tramo o frenar/asentar (percibir)."""

    kind: str  # "rotate" | "settle"
    command: VendorCommand
    hold_s: float
    segment_index: int
    purpose: str


def is_scan_command(vendor_command: VendorCommand) -> bool:
    params = vendor_command.parameters
    return (
        not vendor_command.is_stop
        and str(params.get("scan_pattern", "")) == "in_place_360"
        and int(params.get("segment_count", 0) or 0) > 0
        and bool(params.get("stop_after_each_segment"))
    )


def has_scan_metadata(vendor_command: VendorCommand) -> bool:
    return "scan_pattern" in vendor_command.parameters


def _finite_number(params: dict[str, object], key: str) -> float:
    value = params.get(key, 0.0)
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise ValueError(f"{key} debe ser un numero finito.")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{key} debe ser un numero finito.")
    return result


def _stop_command(reference: VendorCommand) -> VendorCommand:
    return VendorCommand(
        transport="sport_api",
        topic=reference.topic,
        api_id=SPORT_STOPMOVE_API_ID,
        api_name=SPORT_STOPMOVE_API_NAME,
        parameters={},
        is_stop=True,
    )


def plan_bounded_move_steps(vendor_command: VendorCommand) -> list[ScanStep]:
    """Turn a relative Move into finite per-axis Move/Stop pairs."""

    params = vendor_command.parameters
    if vendor_command.api_name != "Move" or vendor_command.is_stop:
        raise ValueError("El plan acotado solo admite Move.")
    if params.get("bounded") is not True or params.get("stop_after") is not True:
        raise ValueError("SDK2 exige bounded=true y stop_after=true para cada Move.")
    if has_scan_metadata(vendor_command):
        raise ValueError("Un barrido debe pasar por plan_scan_segments.")

    stop = _stop_command(vendor_command)
    axes = (
        ("x", "dx_m", "vx"),
        ("y", "dy_m", "vy"),
        ("yaw", "dyaw_rad", "vyaw"),
    )
    steps: list[ScanStep] = []
    total_hold_s = 0.0
    for index, (axis, displacement_key, velocity_key) in enumerate(axes):
        displacement = _finite_number(params, displacement_key)
        velocity = _finite_number(params, velocity_key)
        if abs(displacement) < 1e-6:
            if abs(velocity) >= 1e-6:
                raise ValueError(
                    f"Move acotado inconsistente: {velocity_key} sin {displacement_key}."
                )
            continue
        if abs(velocity) < 1e-6 or displacement * velocity <= 0.0:
            raise ValueError(
                f"Move acotado inconsistente: {displacement_key} y {velocity_key} "
                "deben ser no nulos y compartir sentido."
            )
        hold_s = abs(displacement / velocity)
        if hold_s > BRIDGE_MAX_BOUNDED_STEP_HOLD_S:
            raise ValueError(
                f"Move acotado en {axis} dura {hold_s:.2f}s; limite "
                f"{BRIDGE_MAX_BOUNDED_STEP_HOLD_S:.2f}s."
            )
        total_hold_s += hold_s
        move_params = {"vx": 0.0, "vy": 0.0, "vyaw": 0.0, "bounded": True}
        move_params[velocity_key] = velocity
        move = VendorCommand(
            transport="sport_api",
            topic=vendor_command.topic,
            api_id=vendor_command.api_id,
            api_name=vendor_command.api_name,
            parameters=move_params,
            is_stop=False,
        )
        steps.append(ScanStep(f"move_{axis}", move, hold_s, index, "bounded_axis"))
        steps.append(ScanStep("bounded_stop", stop, 0.0, index, "stop_after_axis"))

    if not steps:
        raise ValueError("Move acotado sin desplazamiento; debe enrutarse a StopMove.")
    if total_hold_s > BRIDGE_MAX_BOUNDED_TOTAL_HOLD_S:
        raise ValueError(
            f"Move acotado demasiado largo ({total_hold_s:.2f}s); limite "
            f"{BRIDGE_MAX_BOUNDED_TOTAL_HOLD_S:.2f}s."
        )
    return steps


def plan_scan_segments(vendor_command: VendorCommand) -> list[ScanStep]:
    """Expande un Move de barrido 360 en una secuencia FINITA y FRENADA.

    Por cada segmento: una rotacion acotada (Move, hold=segment_duration_s) seguida
    de un freno (StopMove, hold=dwell_after_segment_s para percibir). Termina SIEMPRE
    en StopMove, por lo que nunca es un giro indefinido. Es PURA: no envia ni duerme;
    el ejecutor de laboratorio solo itera los pasos y respeta hold_s entre envios.
    """
    if not is_scan_command(vendor_command):
        raise ValueError("plan_scan_segments requiere un Move de barrido 360 valido.")
    params = vendor_command.parameters
    if vendor_command.api_name != "Move":
        raise ValueError("El barrido 360 solo admite la API Move.")
    segment_count = int(params["segment_count"])
    if not 1 <= segment_count <= BRIDGE_MAX_SCAN_SEGMENTS:
        raise ValueError(
            f"Barrido 360 con segment_count={segment_count}; limite del bridge "
            f"1..{BRIDGE_MAX_SCAN_SEGMENTS}."
        )
    segment_duration_s = max(0.0, float(params.get("segment_duration_s", 0.0)))
    dwell_s = max(0.0, float(params.get("dwell_after_segment_s", 0.0)))
    if segment_duration_s > BRIDGE_MAX_SCAN_STEP_HOLD_S:
        raise ValueError(
            f"segment_duration_s={segment_duration_s} supera el limite del bridge "
            f"({BRIDGE_MAX_SCAN_STEP_HOLD_S}s)."
        )
    if dwell_s > BRIDGE_MAX_SCAN_STEP_HOLD_S:
        raise ValueError(
            f"dwell_after_segment_s={dwell_s} supera el limite del bridge "
            f"({BRIDGE_MAX_SCAN_STEP_HOLD_S}s)."
        )
    total_hold_s = segment_count * (segment_duration_s + dwell_s)
    if total_hold_s > BRIDGE_MAX_SCAN_TOTAL_HOLD_S:
        raise ValueError(
            f"Barrido 360 demasiado largo ({total_hold_s:.1f}s); limite "
            f"{BRIDGE_MAX_SCAN_TOTAL_HOLD_S}s."
        )
    if params.get("bounded") is not True or params.get("stop_after") is not True:
        raise ValueError("El barrido 360 debe ser bounded y terminar en StopMove.")
    if params.get("perception_expected") is not True:
        raise ValueError("El barrido 360 debe declarar perception_expected=true.")
    vx = _finite_number(params, "vx")
    vy = _finite_number(params, "vy")
    vyaw = _finite_number(params, "vyaw")
    angular_speed = _finite_number(params, "angular_speed_rad_s")
    segment_yaw_rad = _finite_number(params, "segment_yaw_rad")
    total_yaw_rad = _finite_number(params, "total_yaw_rad")
    absolute_total = _finite_number(params, "absolute_total_yaw_rad")
    if abs(vx) >= 1e-6 or abs(vy) >= 1e-6:
        raise ValueError("El barrido in_place_360 no puede incluir traslacion.")
    if abs(vyaw) < BRIDGE_MIN_SCAN_ANGULAR_RADPS:
        raise ValueError("Velocidad angular de barrido demasiado baja o nula.")
    if abs(vyaw - angular_speed) > 1e-6:
        raise ValueError("vyaw y angular_speed_rad_s no coinciden.")
    if vyaw * segment_yaw_rad <= 0.0 or vyaw * total_yaw_rad <= 0.0:
        raise ValueError("El sentido angular del barrido es inconsistente.")
    if (
        abs(absolute_total - math.tau) > 0.05
        or abs(abs(total_yaw_rad) - math.tau) > 0.05
    ):
        raise ValueError("El barrido in_place_360 debe cubrir aproximadamente 2*pi.")
    if abs((segment_yaw_rad * segment_count) - total_yaw_rad) > 0.05:
        raise ValueError("La suma de segmentos no coincide con el giro total.")
    expected_duration = abs(segment_yaw_rad / vyaw)
    if abs(segment_duration_s - expected_duration) > max(
        0.05, expected_duration * 0.05
    ):
        raise ValueError("segment_duration_s no coincide con angulo/velocidad.")

    stop_command = _stop_command(vendor_command)
    steps: list[ScanStep] = []
    for index in range(segment_count):
        rotate = VendorCommand(
            transport="sport_api",
            topic=vendor_command.topic,
            api_id=vendor_command.api_id,
            api_name=vendor_command.api_name,
            parameters={
                "vx": 0.0,
                "vy": 0.0,
                "vyaw": vyaw,
                "segment_index": index,
                "segment_yaw_rad": segment_yaw_rad,
                "bounded": True,
            },
            is_stop=False,
        )
        steps.append(
            ScanStep("rotate", rotate, segment_duration_s, index, "rotate_segment")
        )
        steps.append(
            ScanStep("settle", stop_command, dwell_s, index, "brake_and_perceive")
        )
    return steps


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
        sleep_fn: Callable[[float], None] | None = None,
    ) -> None:
        self.publisher = publisher or UnimplementedBridgePublisher()
        self.translator = translator or EnvelopeTranslator()
        self._sleep_fn = sleep_fn or time.sleep

    def _publish_scan_steps(self, steps: list[ScanStep]) -> list[VendorCommand]:
        sent: list[VendorCommand] = []
        for step in steps:
            self.publisher.publish(step.command)
            sent.append(step.command)
            if step.hold_s > 0.0:
                self._sleep_fn(step.hold_s)
        return sent

    def handle_envelope(self, envelope: dict[str, object]) -> VendorCommand:
        vendor_command = self.translator.translate(envelope)
        # Un barrido 360 no se envia como un unico Move (giro sin fin hasta el
        # timeout): se expande en una secuencia finita y frenada por segmentos.
        if is_scan_command(vendor_command):
            self._publish_scan_steps(plan_scan_segments(vendor_command))
            return vendor_command
        if vendor_command.api_name == "Move":
            self._publish_scan_steps(plan_bounded_move_steps(vendor_command))
            return vendor_command
        self.publisher.publish(vendor_command)
        return vendor_command

    def handle_scan_envelope(self, envelope: dict[str, object]) -> list[VendorCommand]:
        """Traduce y publica el barrido 360 como secuencia finita Move->StopMove.

        Devuelve la lista exacta de comandos enviados (rotaciones y frenos), util
        para auditar que la secuencia es finita y termina frenada. Este metodo
        respeta `hold_s` de cada ScanStep entre envios; los tests inyectan un
        sleep_fn nulo para no esperar el tiempo fisico del robot.
        """
        vendor_command = self.translator.translate(envelope)
        if is_scan_command(vendor_command):
            return self._publish_scan_steps(plan_scan_segments(vendor_command))
        if vendor_command.api_name == "Move":
            return self._publish_scan_steps(plan_bounded_move_steps(vendor_command))
        self.publisher.publish(vendor_command)
        return [vendor_command]
