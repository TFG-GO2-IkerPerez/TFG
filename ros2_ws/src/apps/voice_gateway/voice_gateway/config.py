from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class GatewaySettings:
    transcriber_backend: str
    language: str
    openai_api_key: str
    openai_base_url: str
    openai_transcribe_model: str
    faster_whisper_model: str
    faster_whisper_device: str
    faster_whisper_compute_type: str
    faster_whisper_initial_prompt: str
    faster_whisper_vad_filter: bool
    faster_whisper_beam_size: int
    vosk_model_path: str
    vosk_sample_rate_hz: int
    use_ros_orchestrator: bool
    ros_service_name: str
    static_dir: Path
    command_log_path: Path
    activity_root: Path
    diagnostics_root: Path
    activity_recent_limit: int


def get_settings() -> GatewaySettings:
    package_dir = Path(__file__).resolve().parent
    repo_root = package_dir.parents[4]
    faster_whisper_vad_filter = os.getenv(
        "VOICE_GATEWAY_FASTER_WHISPER_VAD_FILTER", "1"
    ).lower() in {"1", "true", "yes"}
    return GatewaySettings(
        transcriber_backend=os.getenv("VOICE_GATEWAY_TRANSCRIBER", "mock"),
        language=os.getenv("VOICE_GATEWAY_LANGUAGE", "es"),
        openai_api_key=os.getenv("OPENAI_API_KEY", ""),
        openai_base_url=os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1"),
        openai_transcribe_model=os.getenv(
            "VOICE_GATEWAY_OPENAI_TRANSCRIBE_MODEL", "gpt-4o-mini-transcribe"
        ),
        faster_whisper_model=os.getenv("VOICE_GATEWAY_FASTER_WHISPER_MODEL", "small"),
        faster_whisper_device=os.getenv("VOICE_GATEWAY_FASTER_WHISPER_DEVICE", "auto"),
        faster_whisper_compute_type=os.getenv(
            "VOICE_GATEWAY_FASTER_WHISPER_COMPUTE_TYPE", "int8"
        ),
        faster_whisper_initial_prompt=os.getenv(
            "VOICE_GATEWAY_FASTER_WHISPER_INITIAL_PROMPT",
            "Comandos breves en espanol para un robot movil: estado, avanza, retrocede, gira izquierda, gira derecha, navega a x uno y dos, vuelve al origen, acercate al marcador aruco, para.",
        ),
        faster_whisper_vad_filter=faster_whisper_vad_filter,
        faster_whisper_beam_size=int(
            os.getenv("VOICE_GATEWAY_FASTER_WHISPER_BEAM_SIZE", "5")
        ),
        vosk_model_path=os.getenv("VOICE_GATEWAY_VOSK_MODEL_PATH", ""),
        vosk_sample_rate_hz=int(
            os.getenv("VOICE_GATEWAY_VOSK_SAMPLE_RATE_HZ", "16000")
        ),
        use_ros_orchestrator=os.getenv(
            "VOICE_GATEWAY_USE_ROS_ORCHESTRATOR", "0"
        ).lower()
        in {"1", "true", "yes"},
        ros_service_name=os.getenv(
            "VOICE_GATEWAY_ROS_SERVICE_NAME", "/hri/submit_high_level_command"
        ),
        static_dir=package_dir / "static",
        command_log_path=repo_root / "var" / "mock_hw" / "command_log.jsonl",
        activity_root=Path(
            os.getenv(
                "VOICE_GATEWAY_ACTIVITY_ROOT",
                str(repo_root / "var" / "voice_gateway_activity"),
            )
        ).expanduser(),
        diagnostics_root=Path(
            os.getenv(
                "VOICE_GATEWAY_DIAGNOSTICS_ROOT",
                str(repo_root / "var" / "diagnostics"),
            )
        ).expanduser(),
        activity_recent_limit=int(
            os.getenv("VOICE_GATEWAY_ACTIVITY_RECENT_LIMIT", "12")
        ),
    )
