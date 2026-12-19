"""Runtime configuration. Every value comes from the environment (see .env.example)."""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    env: str = Field("development", alias="VIVA_ENV")
    database_url: str = Field(
        "postgresql+asyncpg://viva:viva@localhost:54329/viva", alias="DATABASE_URL"
    )

    # LiveKit
    livekit_url: str = Field("", alias="LIVEKIT_URL")
    livekit_api_key: str = Field("", alias="LIVEKIT_API_KEY")
    livekit_api_secret: str = Field("", alias="LIVEKIT_API_SECRET")
    agent_name: str = Field("viva-interviewer", alias="VIVA_AGENT_NAME")

    # Gnani
    gnani_api_key: str = Field("", alias="GNANI_API_KEY")
    gnani_stt_model: str = Field("prisma-v3.0", alias="GNANI_STT_MODEL")
    gnani_tts_model: str = Field("timbre-v3.0", alias="GNANI_TTS_MODEL")
    gnani_tts_voice: str = Field("Avinash", alias="GNANI_TTS_VOICE")
    gnani_language: str = Field("en-IN", alias="GNANI_LANGUAGE")
    gnani_connects_per_sec: float = Field(1.0, alias="GNANI_CONNECTS_PER_SEC")

    # LLM (OpenAI-compatible; default Groq)
    llm_base_url: str = Field("https://api.groq.com/openai/v1", alias="LLM_BASE_URL")
    llm_api_key: str = Field("", alias="GROQ_API_KEY")
    llm_model: str = Field("openai/gpt-oss-120b", alias="LLM_MODEL")
    eval_llm_base_url: str = Field("", alias="EVAL_LLM_BASE_URL")
    eval_llm_api_key: str = Field("", alias="EVAL_LLM_API_KEY")
    eval_llm_model: str = Field("", alias="EVAL_LLM_MODEL")
    eval_llm_second_model: str = Field("", alias="EVAL_LLM_SECOND_MODEL")

    # Product
    company_name: str = Field("Gnani.ai", alias="VIVA_COMPANY_NAME")
    admission_capacity: int = Field(8, alias="VIVA_ADMISSION_CAPACITY")
    reconnect_grace_s: int = Field(120, alias="VIVA_RECONNECT_GRACE_S")
    agent_lease_ttl_s: int = Field(10, alias="VIVA_AGENT_LEASE_TTL_S")
    retention_days: int = Field(90, alias="VIVA_RETENTION_DAYS")
    enable_chaos: bool = Field(False, alias="ENABLE_CHAOS")
    session_secret: str = Field("dev-only-change-me", alias="VIVA_SESSION_SECRET")
    internal_token: str = Field("dev-internal-token", alias="VIVA_INTERNAL_TOKEN")
    public_web_url: str = Field("http://localhost:3000", alias="PUBLIC_WEB_URL")

    demo_recruiter_email: str = Field("recruiter@viva.demo", alias="DEMO_RECRUITER_EMAIL")
    demo_recruiter_password: str = Field("", alias="DEMO_RECRUITER_PASSWORD")

    @field_validator("database_url", mode="before")
    @classmethod
    def _db_default(cls, v: str | None) -> str:
        return v or "postgresql+asyncpg://viva:viva@localhost:54329/viva"

    @field_validator("demo_recruiter_email", mode="before")
    @classmethod
    def _email_default(cls, v: str | None) -> str:
        return v or "recruiter@viva.demo"

    @property
    def eval_base_url(self) -> str:
        return self.eval_llm_base_url or self.llm_base_url

    @property
    def eval_api_key(self) -> str:
        return self.eval_llm_api_key or self.llm_api_key

    @property
    def eval_model(self) -> str:
        return self.eval_llm_model or self.llm_model

    @property
    def is_prod(self) -> bool:
        return self.env == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
