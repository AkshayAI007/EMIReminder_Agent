"""Settings, read from environment variables prefixed LUMEN_ (or a .env file)."""

from __future__ import annotations

from datetime import datetime
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

from pydantic_settings import BaseSettings, SettingsConfigDict

IST = ZoneInfo("Asia/Kolkata")
ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="LUMEN_", env_file=".env", extra="ignore")

    # Freezes the clock, e.g. LUMEN_NOW=2026-12-09T10:30:00+05:30. Evals always set it so that
    # "call me after six" and "next Friday" resolve the same way on every run.
    now: datetime | None = None

    # Models, all through LiveKit Inference (docs/decisions.md, D1). The agent LLM is a starting
    # default until the T0.4 latency spike picks one. Voice IDs come from the T0.5 TTS A/B.
    agent_llm: str = "google/gemini-3.5-flash"
    simulator_llm: str = "openai/gpt-5.4"
    judge_llm: str = "openai/gpt-5.5"
    stt_model: str = "deepgram/nova-3"
    stt_language: str = "multi"
    tts_model: str = "cartesia/sonic-3"
    tts_voice_en: str = ""
    tts_voice_hi: str = ""

    data_dir: Path = ROOT / "data"
    runtime_dir: Path = ROOT / "runtime"

    # Mock backend. Live demo defaults: realistic latency, no random failures.
    mock_latency_ms_min: int = 1500
    mock_latency_ms_max: int = 3000
    mock_link_fail_rate: float = 0.0
    mock_seed: int | None = None

    # Policy
    calling_hours_start: int = 9  # 09:00 IST
    calling_hours_end: int = 19  # 19:00 IST
    max_ptp_days: int = 30  # promises further out are still recorded, and escalated
    max_verification_attempts: int = 2

    # Sentence-level output filter in tts_node (plan 7.1, L3). Turn it off only to measure what
    # the sentence buffering costs in latency; the lexicon and canary checks go with it.
    guardrail_output_filter: bool = True


@lru_cache
def get_settings() -> Settings:
    return Settings()


def now() -> datetime:
    """Current time in IST, or the frozen LUMEN_NOW."""
    frozen = get_settings().now
    if frozen is None:
        return datetime.now(IST)
    return frozen.replace(tzinfo=IST) if frozen.tzinfo is None else frozen.astimezone(IST)
