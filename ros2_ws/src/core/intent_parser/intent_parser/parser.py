from __future__ import annotations

import re
import unicodedata

from .models import CommandAction, CommandTarget, HighLevelCommand


class RuleIntentParser:
    def parse(self, text: str, source: str = "text") -> HighLevelCommand:
        normalized = self._normalize(text)

        for parser in (
            self._parse_stop,
            self._parse_status,
            self._parse_gripper,
            self._parse_arm_pose,
            self._parse_turn,
            self._parse_move,
            self._parse_inspect,
        ):
            command = parser(normalized, text, source)
            if command:
                return command

        return HighLevelCommand(
            raw_text=text,
            normalized_text=normalized,
            action=CommandAction.UNKNOWN,
            target=CommandTarget.UNKNOWN,
            confidence=0.0,
            source=source,
            matched_rule="unknown",
        )

    def _parse_stop(
        self, normalized: str, raw_text: str, source: str
    ) -> HighLevelCommand | None:
        stop_words = (
            "stop",
            "deten",
            "detente",
            "para",
            "parar",
            "cancela",
            "aborta",
            "quieto",
        )
        if any(self._contains_phrase(normalized, word) for word in stop_words):
            return HighLevelCommand(
                raw_text=raw_text,
                normalized_text=normalized,
                action=CommandAction.STOP,
                target=CommandTarget.SYSTEM,
                confidence=0.99,
                source=source,
                matched_rule="stop",
            )
        return None

    def _parse_status(
        self, normalized: str, raw_text: str, source: str
    ) -> HighLevelCommand | None:
        status_words = ("estado", "status", "como estas", "diagnostico", "resume")
        if any(self._contains_phrase(normalized, word) for word in status_words):
            return HighLevelCommand(
                raw_text=raw_text,
                normalized_text=normalized,
                action=CommandAction.STATUS,
                target=CommandTarget.SYSTEM,
                confidence=0.95,
                source=source,
                matched_rule="status",
            )
        return None

    def _parse_gripper(
        self, normalized: str, raw_text: str, source: str
    ) -> HighLevelCommand | None:
        if "abre pinza" in normalized or "abrir pinza" in normalized:
            return HighLevelCommand(
                raw_text=raw_text,
                normalized_text=normalized,
                action=CommandAction.GRIPPER_OPEN,
                target=CommandTarget.ARM,
                confidence=0.95,
                source=source,
                matched_rule="gripper_open",
            )

        if "cierra pinza" in normalized or "cerrar pinza" in normalized:
            return HighLevelCommand(
                raw_text=raw_text,
                normalized_text=normalized,
                action=CommandAction.GRIPPER_CLOSE,
                target=CommandTarget.ARM,
                confidence=0.95,
                source=source,
                matched_rule="gripper_close",
            )
        return None

    def _parse_arm_pose(
        self, normalized: str, raw_text: str, source: str
    ) -> HighLevelCommand | None:
        if (
            "sube brazo" in normalized
            or "prepara brazo" in normalized
            or "brazo listo" in normalized
        ):
            return HighLevelCommand(
                raw_text=raw_text,
                normalized_text=normalized,
                action=CommandAction.ARM_READY,
                target=CommandTarget.ARM,
                confidence=0.9,
                source=source,
                matched_rule="arm_ready",
            )

        if (
            "recoge brazo" in normalized
            or "repliega brazo" in normalized
            or "guarda brazo" in normalized
        ):
            return HighLevelCommand(
                raw_text=raw_text,
                normalized_text=normalized,
                action=CommandAction.ARM_STOW,
                target=CommandTarget.ARM,
                confidence=0.9,
                source=source,
                matched_rule="arm_stow",
            )
        return None

    def _parse_turn(
        self, normalized: str, raw_text: str, source: str
    ) -> HighLevelCommand | None:
        if "gira" not in normalized:
            return None

        degrees = self._extract_degrees(normalized)
        if "izquierda" in normalized:
            action = CommandAction.TURN_LEFT
            matched_rule = "turn_left"
        elif "derecha" in normalized:
            action = CommandAction.TURN_RIGHT
            matched_rule = "turn_right"
        else:
            return None

        return HighLevelCommand(
            raw_text=raw_text,
            normalized_text=normalized,
            action=action,
            target=CommandTarget.BASE,
            parameters={"degrees": degrees},
            confidence=0.92,
            source=source,
            matched_rule=matched_rule,
        )

    def _parse_move(
        self, normalized: str, raw_text: str, source: str
    ) -> HighLevelCommand | None:
        forward_words = ("avanza", "adelante", "acercate", "acerca", "forward")
        backward_words = ("retrocede", "atras", "backward")

        if any(word in normalized for word in forward_words):
            action = CommandAction.MOVE_FORWARD
            matched_rule = "move_forward"
        elif any(word in normalized for word in backward_words):
            action = CommandAction.MOVE_BACKWARD
            matched_rule = "move_backward"
        else:
            return None

        return HighLevelCommand(
            raw_text=raw_text,
            normalized_text=normalized,
            action=action,
            target=CommandTarget.BASE,
            parameters={"distance_m": self._extract_distance(normalized)},
            confidence=0.9,
            source=source,
            matched_rule=matched_rule,
        )

    def _parse_inspect(
        self, normalized: str, raw_text: str, source: str
    ) -> HighLevelCommand | None:
        inspect_words = ("inspecciona", "inspeccionar", "revisa", "examina", "mira")
        if not any(word in normalized for word in inspect_words):
            return None

        parameters: dict[str, str] = {}
        target_name = self._extract_target_name(normalized)
        if target_name:
            parameters["target_name"] = target_name

        return HighLevelCommand(
            raw_text=raw_text,
            normalized_text=normalized,
            action=CommandAction.INSPECT,
            target=CommandTarget.TASK,
            parameters=parameters,
            confidence=0.88,
            source=source,
            matched_rule="inspect",
        )

    def _normalize(self, text: str) -> str:
        lowered = text.strip().lower()
        without_accents = "".join(
            char
            for char in unicodedata.normalize("NFD", lowered)
            if unicodedata.category(char) != "Mn"
        )
        return re.sub(r"\s+", " ", without_accents)

    def _extract_distance(self, normalized: str) -> float:
        if "medio metro" in normalized:
            return 0.5
        match = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:metros?|m)\b", normalized)
        return float(match.group(1).replace(",", ".")) if match else 1.0

    def _extract_degrees(self, normalized: str) -> float:
        match = re.search(r"(\d+(?:[.,]\d+)?)\s*grados?\b", normalized)
        return float(match.group(1).replace(",", ".")) if match else 90.0

    def _extract_target_name(self, normalized: str) -> str | None:
        match = re.search(
            r"(?:inspecciona|inspeccionar|revisa|examina|mira)\s+(?:el|la|los|las)?\s*(.+)",
            normalized,
        )
        if not match:
            return None
        return match.group(1).strip(" .") or None

    def _contains_phrase(self, normalized: str, phrase: str) -> bool:
        pattern = rf"(^|\s){re.escape(phrase)}($|\s)"
        return re.search(pattern, normalized) is not None
