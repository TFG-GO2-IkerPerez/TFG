"""Pure coordinator for multi-request hardware confirmation and authorization."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import secrets
from typing import Mapping, Protocol

from .hardware_confirmation import (
    ChallengeStatus,
    HardwareConfirmationLedger,
    HardwareConfirmationState,
)


class AuthorizationSigner(Protocol):
    def sign(
        self,
        *,
        challenge_id: str,
        command_id: str,
        action: str,
        target: str,
        parameters: Mapping[str, object] | None,
        target_profile: str,
        confirmation_count: int,
    ) -> dict[str, object]: ...


@dataclass(frozen=True)
class HardwareConfirmationResult:
    state: HardwareConfirmationState
    authorization: dict[str, object] | None = None

    @property
    def authorized(self) -> bool:
        return self.authorization is not None

    def public_payload(self) -> dict[str, object]:
        payload = asdict(self.state)
        payload["status"] = self.state.status.value
        payload["authorized"] = self.authorized
        return payload


class HardwareConfirmationCoordinator:
    """Keep identity and counters on the server; callers submit only one click."""

    def __init__(
        self,
        *,
        ledger: HardwareConfirmationLedger | None = None,
        signer: AuthorizationSigner | None = None,
        session_token: str | None = None,
        operator_token: str | None = None,
    ) -> None:
        self.ledger = ledger or HardwareConfirmationLedger()
        self.signer = signer
        self._session_token = session_token or secrets.token_urlsafe(32)
        self._operator_token = operator_token or secrets.token_urlsafe(32)

    def advance(
        self,
        *,
        challenge_id: str | None,
        confirm: bool,
        command_id: str,
        action: str,
        target: str,
        parameters: Mapping[str, object] | None,
        target_profile: str,
    ) -> HardwareConfirmationResult:
        command_key = f"{action}:{target}"
        if challenge_id is None:
            state = self.ledger.create_challenge(
                session_token=self._session_token,
                operator_token=self._operator_token,
                command=command_key,
                parameters=parameters,
                hardware_profile=target_profile,
            )
            return HardwareConfirmationResult(state)
        if not confirm:
            return HardwareConfirmationResult(self.ledger.state(challenge_id))
        state = self.ledger.confirm(
            challenge_id=challenge_id,
            session_token=self._session_token,
            operator_token=self._operator_token,
            command=command_key,
            parameters=parameters,
            hardware_profile=target_profile,
        )
        if state.status is not ChallengeStatus.APPROVED:
            return HardwareConfirmationResult(state)
        if self.signer is None:
            raise RuntimeError(
                "Hardware confirmation requires configured operator authority."
            )
        authorization = self.signer.sign(
            challenge_id=challenge_id,
            command_id=command_id,
            action=action,
            target=target,
            parameters=parameters,
            target_profile=target_profile,
            confirmation_count=2,
        )
        consumed = self.ledger.consume(
            challenge_id=challenge_id,
            session_token=self._session_token,
            operator_token=self._operator_token,
            command=command_key,
            parameters=parameters,
            hardware_profile=target_profile,
        )
        if not consumed.authorized:
            return HardwareConfirmationResult(consumed.state)
        return HardwareConfirmationResult(consumed.state, authorization)

    def reset(self) -> int:
        return self.ledger.reset(
            session_token=self._session_token,
            operator_token=self._operator_token,
        )
