from __future__ import annotations

from typing import Protocol

from intent_parser import HighLevelCommand


class HardwareRuntime(Protocol):
    def execute(self, command: HighLevelCommand) -> dict[str, object]: ...

    def snapshot(self) -> dict[str, object]: ...
