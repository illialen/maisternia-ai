import os
from typing import Literal

from pydantic import BaseModel, Field, model_validator


class Settings(BaseModel):
    provider: Literal["mock", "recorded", "ollama"] = "mock"
    model: str = "qwen2.5:0.5b"
    base_url: str = "http://127.0.0.1:11434/v1/"
    api_key: str = ""
    mode: Literal["local", "protected"] = "local"
    access_user: str = "student"
    access_secret: str = ""
    database: str = "state/workshop.sqlite3"
    log_file: str = "state/workshop.log"
    host: str = "127.0.0.1"
    allowed_hosts: str = "127.0.0.1,localhost,[::1],testserver"
    port: int = Field(default=8080, ge=1, le=65535)
    version: str = "1.0.0"
    commit: str = "local"
    ai_enabled: bool = True
    fallback: bool = True
    daily_calls: int = Field(default=200, ge=1)
    per_minute: int = Field(default=12, ge=1)
    concurrent: int = Field(default=2, ge=1)
    connect_timeout: float = Field(default=3, gt=0)
    read_timeout: float = Field(default=18, gt=0)
    deadline: float = Field(default=30, gt=0)
    cache_ttl: int = Field(default=600, ge=0)
    mock_failure: str = ""
    mock_delay: float = Field(default=0.1, ge=0)

    @model_validator(mode="after")
    def runtime_constraints(self):
        if self.mode == "protected" and len(self.access_secret) < 20:
            raise ValueError("WORKSHOP_ACCESS_SECRET має містити щонайменше 20 символів.")
        if self.mode == "local" and self.host not in {"127.0.0.1", "::1", "localhost"}:
            raise ValueError("Режим local дозволяє лише локальний інтерфейс.")
        if self.provider == "ollama" and (not self.base_url.startswith(("http://", "https://")) or not self.model.strip()):
            raise ValueError("Перевірте WORKSHOP_BASE_URL і WORKSHOP_MODEL.")
        return self


def load_settings() -> Settings:
    data = {field: os.environ["WORKSHOP_" + field.upper()] for field in Settings.model_fields
            if "WORKSHOP_" + field.upper() in os.environ}
    try:
        return Settings.model_validate(data)
    except ValueError as exc:
        fields = ", ".join(".".join(map(str, row["loc"])) or row["msg"] for row in exc.errors())
        raise RuntimeError(f"Некоректна конфігурація: {fields}") from None
