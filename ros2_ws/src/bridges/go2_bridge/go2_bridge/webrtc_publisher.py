"""Esqueleto del publisher REAL WebRTC del bridge Go2 (seam de laboratorio).

Implementa `AbstractBridgePublisher` con TODO el contrato salvo la conexion fisica
al robot. El dia de laboratorio solo hay que aportar una `connection` que abra el
DataChannel WebRTC y cifre AES; el resto (re-validacion, construccion del request
Sport/uSLAM, gates fail-closed) ya esta hecho y testeado offline.

Que hace, sin robot:
- `build_request(vendor_command)` (PURO, testeable): mapea el VendorCommand al
  request del vendor. Sport -> `rt/api/sport/request` con
  `header.identity.{id, api_id}` y `parameter` (JSON). uSLAM ->
  `rt/uslam/client_command` con el string de enum cerrado. Re-valida (acrobacias
  bloqueadas, api_id presente) como defensa en profundidad.
- `publish(vendor_command)`: fail-closed. Envia solo si (a) re-valida, (b) salvo la
  parada, el publisher esta `armed`, y (c) hay `connection` cableada. Si no hay
  connection, lanza NotImplementedError marcando el unico punto a rellenar en lab.

Seguridad e higiene:
- La PARADA (`is_stop`) nunca depende de `armed`: si hay connection, se envia.
- Sin credenciales ni claves AES en git: `robot_ip` viene de env
  (`TFG_GO2_ROBOT_IP`) y el handshake/cifrado AES los gestiona la `connection`.
- El framing exacto del DataChannel y el `api_id` deben verificarse contra el
  firmware del robot (`verify_on_robot: true` en el request).

Credito (forma del protocolo Sport/WebRTC reimplementada, sin copiar codigo):
legion1581/unitree_webrtc_connect (MIT) y tfoldi/go2-webrtc (BSD-2).
"""

from __future__ import annotations

import json
import os
from typing import Protocol, runtime_checkable

from go2_bridge.envelope_translator import (
    HARD_BLOCKED_API,
    SPORT_REQUEST_TOPIC,
    USLAM_COMMAND_TOPIC,
    AbstractBridgePublisher,
    VendorCommand,
)

# Unico api Sport que cuenta como PARADA y puede saltarse el gate `armed`. El flag
# `is_stop` del VendorCommand es auto-reportado; se cruza contra esta whitelist
# para que un movimiento no escale el armado declarandose parada.
STOP_API_NAMES = {"StopMove"}


@runtime_checkable
class BridgeConnection(Protocol):
    """Transporte real al robot (lo implementa el laboratorio).

    Unico contrato: enviar un request ya construido. La implementacion concreta
    abre el DataChannel WebRTC, cifra AES y enmarca el mensaje segun el firmware.
    """

    def send(self, request: dict[str, object]) -> None: ...


class WebRtcBridgePublisher(AbstractBridgePublisher):
    def __init__(
        self,
        *,
        connection: BridgeConnection | None = None,
        armed: bool = False,
        robot_ip: str | None = None,
    ) -> None:
        self._connection = connection
        self.armed = bool(armed)
        self.robot_ip = robot_ip or os.getenv("TFG_GO2_ROBOT_IP", "").strip() or None
        self._request_counter = 0

    def _next_request_id(self) -> int:
        self._request_counter += 1
        return self._request_counter

    def build_request(
        self, vendor_command: VendorCommand, request_id: int = 0
    ) -> dict[str, object]:
        """Construye el request del vendor desde el VendorCommand. PURO + re-valida.

        Es puro: NO consume ids (el `request_id` lo pasa `publish` solo en el envio
        real; por defecto 0 para preview/validacion). Re-valida acrobacias, api_id
        y la coherencia de `is_stop` (un movimiento no puede declararse parada). El
        framing del DataChannel y el cifrado AES los aporta la `connection`.
        """
        if vendor_command.transport == "sport_api":
            if vendor_command.api_name in HARD_BLOCKED_API:
                raise ValueError(
                    f"Accion {vendor_command.api_name} prohibida por el bridge "
                    "(acrobacia); no se construye request."
                )
            if vendor_command.api_id is None:
                raise ValueError(
                    "VendorCommand Sport sin api_id; no se puede construir el request."
                )
            if vendor_command.is_stop and vendor_command.api_name not in STOP_API_NAMES:
                raise ValueError(
                    f"is_stop=True con api_name={vendor_command.api_name!r}, que no es "
                    "una parada conocida. Rechazado: un movimiento no puede saltarse "
                    "el armado declarandose parada."
                )
            return {
                "topic": SPORT_REQUEST_TOPIC,
                "request": {
                    "header": {
                        "identity": {
                            "id": int(request_id),
                            "api_id": vendor_command.api_id,
                        }
                    },
                    "parameter": json.dumps(
                        vendor_command.parameters, ensure_ascii=False, sort_keys=True
                    ),
                },
                "is_stop": vendor_command.is_stop,
                "verify_on_robot": True,
            }
        if vendor_command.transport == "uslam_string":
            if not vendor_command.command_string:
                raise ValueError("VendorCommand uSLAM sin command_string.")
            return {
                "topic": USLAM_COMMAND_TOPIC,
                "request": vendor_command.command_string,
                "is_stop": False,
                "verify_on_robot": True,
            }
        raise ValueError(
            f"Transporte de VendorCommand no soportado: {vendor_command.transport!r}"
        )

    def publish(self, vendor_command: VendorCommand) -> None:
        # Preview puro: valida (acrobacias/api_id/coherencia is_stop) y da el is_stop
        # de CONFIANZA (no el auto-reportado del VendorCommand) para el gate de armado.
        preview = self.build_request(vendor_command)
        if not preview["is_stop"] and not self.armed:
            raise RuntimeError(
                "WebRtcBridgePublisher no armado: arma explicitamente (armed=True) "
                "antes de enviar movimiento al robot. La parada no requiere armado."
            )
        if self._connection is None:
            raise NotImplementedError(
                "SEAM DE LABORATORIO: cablear la conexion WebRTC/AES del Go2. "
                "Construir un objeto BridgeConnection con .send(request) que abra el "
                f"DataChannel (robot_ip={self.robot_ip}) y cifre AES, y pasarlo como "
                "connection=. El contrato (validacion, api_id, parameter, uSLAM, "
                "gates) ya esta hecho; solo falta el transporte fisico."
            )
        # Solo aqui se consume un id real, cuando el envio va a ocurrir de verdad.
        request = self.build_request(vendor_command, self._next_request_id())
        self._connection.send(request)

    def status(self) -> dict[str, object]:
        return {
            "armed": self.armed,
            "connected": self._connection is not None,
            "robot_ip": self.robot_ip,
            "requests_built": self._request_counter,
            "stop_bypasses_armed": True,
        }
