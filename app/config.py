from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    judge_mode: Literal["auto", "rules", "nli", "llm", "hybrid"] = "auto"
    top_k: int = Field(default=3, ge=2, le=3)
    embedding_model: str = ""
    reranker_model: str = ""
    nli_model: str = "MoritzLaurer/mDeBERTa-v3-base-mnli-xnli"
    nli_threshold: float = Field(default=0.8, ge=0.5, le=1)
    openai_base_url: str = "https://api.openai.com/v1"
    openai_api_key: SecretStr = SecretStr("")
    llm_model: str = "gpt-4o-mini"
    llm_timeout: float = Field(default=25, gt=0, le=120)
