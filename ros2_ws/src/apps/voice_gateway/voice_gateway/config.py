from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class GatewaySettings:
    transcriber_backend: str
    asr_timeout_seconds: float
    language: str
    openai_api_key: str
    openai_base_url: str
    openai_transcribe_model: str
    faster_whisper_model: str
    faster_whisper_device: str
    faster_whisper_compute_type: str
    faster_whisper_cpu_fallback: bool
    faster_whisper_allow_model_download: bool
    faster_whisper_initial_prompt: str
    faster_whisper_vad_filter: bool
    faster_whisper_vad_min_silence_ms: int
    faster_whisper_vad_speech_pad_ms: int
    faster_whisper_beam_size: int
    vosk_model_path: str
    vosk_sample_rate_hz: int
    semantic_interpreter_backend: str
    semantic_interpreter_timeout_seconds: float
    semantic_interpreter_gemini_api_key: str
    semantic_interpreter_gemini_model: str
    semantic_interpreter_gemini_models: tuple[str, ...]
    semantic_interpreter_gemini_endpoint: str
    semantic_interpreter_cloud_min_interval_seconds: float
    semantic_interpreter_local_endpoint: str
    semantic_interpreter_local_model: str
    semantic_interpreter_local_format: str
    semantic_interpreter_local_keep_alive: str
    semantic_interpreter_local_first_before_cloud: bool
    semantic_interpreter_release_tier: str
    semantic_interpreter_strict_promotion: bool
    semantic_interpreter_attach_dialogue: bool
    semantic_interpreter_recover_unknown_text: bool
    semantic_interpreter_recovery_min_confidence: float
    simulation_auto_execute_dialogue: bool
    simulation_advisory_scan_gate: bool
    use_ros_orchestrator: bool
    monitor_ros_perception: bool
    ros_service_name: str
    static_dir: Path
    command_log_path: Path
    activity_root: Path
    diagnostics_root: Path
    activity_recent_limit: int
    tts_backend: str
    tts_output_root: Path
    tts_max_chars: int
    piper_command: str
    piper_model_path: Path
    piper_config_path: Path
    piper_speaker: int | None
    piper_length_scale: float
    piper_noise_scale: float
    piper_noise_w: float
    piper_timeout_seconds: float
    allowed_origins: tuple[str, ...] = (
        "http://127.0.0.1:8000",
        "http://localhost:8000",
        "http://127.0.0.1:8010",
        "http://localhost:8010",
    )


def _parse_allowed_origins(raw: str) -> tuple[str, ...]:
    origins = tuple(origin.strip() for origin in raw.split(",") if origin.strip())
    return origins or GatewaySettings.allowed_origins


def _parse_csv(raw: str) -> tuple[str, ...]:
    return tuple(item.strip() for item in raw.split(",") if item.strip())


def _bounded_float(
    raw: str, *, default: float, minimum: float, maximum: float
) -> float:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        value = default
    return max(minimum, min(maximum, value))


def get_settings() -> GatewaySettings:
    package_dir = Path(__file__).resolve().parent
    repo_root = package_dir.parents[4]
    faster_whisper_vad_filter = os.getenv(
        "VOICE_GATEWAY_FASTER_WHISPER_VAD_FILTER", "1"
    ).lower() in {"1", "true", "yes"}
    use_ros_orchestrator = os.getenv(
        "VOICE_GATEWAY_USE_ROS_ORCHESTRATOR", "0"
    ).lower() in {"1", "true", "yes"}
    monitor_ros_perception = os.getenv(
        "VOICE_GATEWAY_MONITOR_ROS_PERCEPTION",
        "1" if use_ros_orchestrator else "0",
    ).lower() in {"1", "true", "yes"}
    return GatewaySettings(
        transcriber_backend=os.getenv("VOICE_GATEWAY_TRANSCRIBER", "mock"),
        asr_timeout_seconds=_bounded_float(
            os.getenv("VOICE_GATEWAY_ASR_TIMEOUT_SECONDS", "30"),
            default=30.0,
            minimum=0.25,
            maximum=300.0,
        ),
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
        faster_whisper_cpu_fallback=os.getenv(
            "VOICE_GATEWAY_FASTER_WHISPER_CPU_FALLBACK", "1"
        ).lower()
        in {"1", "true", "yes"},
        faster_whisper_allow_model_download=os.getenv(
            "VOICE_GATEWAY_FASTER_WHISPER_ALLOW_MODEL_DOWNLOAD", "0"
        ).lower()
        in {"1", "true", "yes"},
        faster_whisper_initial_prompt=os.getenv(
            "VOICE_GATEWAY_FASTER_WHISPER_INITIAL_PROMPT",
            (
                "Comandos breves en espanol para un robot movil: estado, avanza, "
                "retrocede, gira izquierda, gira derecha, navega a x uno y dos, "
                "vuelve al origen, acercate al marcador aruco, para."
            ),
        ),
        faster_whisper_vad_filter=faster_whisper_vad_filter,
        faster_whisper_vad_min_silence_ms=int(
            os.getenv("VOICE_GATEWAY_FASTER_WHISPER_VAD_MIN_SILENCE_MS", "350")
        ),
        faster_whisper_vad_speech_pad_ms=int(
            os.getenv("VOICE_GATEWAY_FASTER_WHISPER_VAD_SPEECH_PAD_MS", "280")
        ),
        faster_whisper_beam_size=int(
            os.getenv("VOICE_GATEWAY_FASTER_WHISPER_BEAM_SIZE", "5")
        ),
        vosk_model_path=os.getenv("VOICE_GATEWAY_VOSK_MODEL_PATH", ""),
        vosk_sample_rate_hz=int(
            os.getenv("VOICE_GATEWAY_VOSK_SAMPLE_RATE_HZ", "16000")
        ),
        semantic_interpreter_backend=os.getenv(
            "TFG_SEMANTIC_BACKEND",
            os.getenv("VOICE_GATEWAY_SEMANTIC_INTERPRETER_BACKEND", "rules"),
        )
        .strip()
        .lower(),
        semantic_interpreter_timeout_seconds=float(
            os.getenv("VOICE_GATEWAY_SEMANTIC_INTERPRETER_TIMEOUT_SECONDS", "3.0")
        ),
        semantic_interpreter_gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        semantic_interpreter_gemini_model=os.getenv(
            "VOICE_GATEWAY_SEMANTIC_INTERPRETER_GEMINI_MODEL",
            "gemini-3.1-flash-lite",
        ).strip(),
        semantic_interpreter_gemini_models=_parse_csv(
            os.getenv(
                "VOICE_GATEWAY_SEMANTIC_INTERPRETER_GEMINI_MODELS",
                "gemini-3.1-flash-lite,gemini-3.5-flash,"
                "gemini-2.5-flash-lite,gemini-2.5-flash",
            )
        ),
        semantic_interpreter_gemini_endpoint=os.getenv(
            "VOICE_GATEWAY_SEMANTIC_INTERPRETER_GEMINI_ENDPOINT",
            "",
        ).strip(),
        semantic_interpreter_cloud_min_interval_seconds=_bounded_float(
            os.getenv(
                "VOICE_GATEWAY_SEMANTIC_INTERPRETER_CLOUD_MIN_INTERVAL_SECONDS",
                "12.0",
            ),
            default=12.0,
            minimum=0.0,
            maximum=120.0,
        ),
        semantic_interpreter_local_endpoint=os.getenv(
            "VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_ENDPOINT",
            "",
        ).strip(),
        semantic_interpreter_local_model=os.getenv(
            "VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_MODEL",
            "semantic-local",
        ).strip(),
        semantic_interpreter_local_format=os.getenv(
            "VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_FORMAT",
            "openai_chat",
        ).strip(),
        semantic_interpreter_local_keep_alive=os.getenv(
            "VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_KEEP_ALIVE", ""
        ).strip(),
        semantic_interpreter_local_first_before_cloud=os.getenv(
            "VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_FIRST_BEFORE_CLOUD", "1"
        ).lower()
        in {"1", "true", "yes"},
        semantic_interpreter_release_tier=os.getenv(
            "TFG_SEMANTIC_RELEASE_TIER", "unpromoted"
        ).strip()
        or "unpromoted",
        semantic_interpreter_strict_promotion=os.getenv(
            "TFG_SEMANTIC_STRICT_PROMOTION", "0"
        ).lower()
        in {"1", "true", "yes"},
        semantic_interpreter_attach_dialogue=os.getenv(
            "VOICE_GATEWAY_SEMANTIC_INTERPRETER_ATTACH_DIALOGUE", "1"
        ).lower()
        in {"1", "true", "yes"},
        semantic_interpreter_recover_unknown_text=os.getenv(
            "VOICE_GATEWAY_SEMANTIC_INTERPRETER_RECOVER_UNKNOWN_TEXT", "1"
        ).lower()
        in {"1", "true", "yes"},
        semantic_interpreter_recovery_min_confidence=_bounded_float(
            os.getenv(
                "VOICE_GATEWAY_SEMANTIC_INTERPRETER_RECOVERY_MIN_CONFIDENCE",
                "0.80",
            ),
            default=0.80,
            minimum=0.0,
            maximum=1.0,
        ),
        simulation_auto_execute_dialogue=os.getenv(
            "VOICE_GATEWAY_SIMULATION_AUTO_EXECUTE_DIALOGUE", "0"
        ).lower()
        in {"1", "true", "yes"},
        simulation_advisory_scan_gate=os.getenv(
            "VOICE_GATEWAY_SIMULATION_ADVISORY_SCAN_GATE", "0"
        ).lower()
        in {"1", "true", "yes"},
        use_ros_orchestrator=use_ros_orchestrator,
        monitor_ros_perception=monitor_ros_perception,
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
        tts_backend=os.getenv("VOICE_GATEWAY_TTS_BACKEND", "piper").strip().lower(),
        tts_output_root=Path(
            os.getenv(
                "VOICE_GATEWAY_TTS_OUTPUT_ROOT",
                str(repo_root / "var" / "tts" / "audio"),
            )
        ).expanduser(),
        tts_max_chars=int(os.getenv("VOICE_GATEWAY_TTS_MAX_CHARS", "600")),
        piper_command=os.getenv(
            "VOICE_GATEWAY_PIPER_COMMAND",
            str(repo_root / ".venv" / "bin" / "piper"),
        ),
        piper_model_path=Path(
            os.getenv(
                "VOICE_GATEWAY_PIPER_MODEL",
                str(
                    repo_root
                    / ".deps"
                    / "piper"
                    / "voices"
                    / "es_ES-davefx-medium.onnx"
                ),
            )
        ).expanduser(),
        piper_config_path=Path(
            os.getenv("VOICE_GATEWAY_PIPER_CONFIG", "")
        ).expanduser(),
        piper_speaker=(
            int(os.getenv("VOICE_GATEWAY_PIPER_SPEAKER"))
            if os.getenv("VOICE_GATEWAY_PIPER_SPEAKER")
            else None
        ),
        piper_length_scale=float(os.getenv("VOICE_GATEWAY_PIPER_LENGTH_SCALE", "1.0")),
        piper_noise_scale=float(os.getenv("VOICE_GATEWAY_PIPER_NOISE_SCALE", "0.667")),
        piper_noise_w=float(os.getenv("VOICE_GATEWAY_PIPER_NOISE_W", "0.8")),
        piper_timeout_seconds=_bounded_float(
            os.getenv("VOICE_GATEWAY_PIPER_TIMEOUT_SECONDS", "12"),
            default=12.0,
            minimum=0.25,
            maximum=120.0,
        ),
        allowed_origins=_parse_allowed_origins(
            os.getenv(
                "VOICE_GATEWAY_ALLOWED_ORIGINS",
                ",".join(GatewaySettings.allowed_origins),
            )
        ),
    )
