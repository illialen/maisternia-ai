from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

MIN_QUESTION = 3
MAX_QUESTION = 320
Kind = Literal["validation", "auth", "not_found", "conflict", "rate_limit", "busy",
               "budget", "provider_rate", "unavailable", "timeout", "invalid_output",
               "component", "internal"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    question: str = Field(min_length=MIN_QUESTION, max_length=MAX_QUESTION)
    fresh: bool = False


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    source_id: str | None


class Source(BaseModel):
    id: str
    title: str
    excerpt: str
    content: str
    url: str


class ProviderOutput(BaseModel):
    raw: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0


class Result(BaseModel):
    status: Literal["answered", "insufficient"]
    source: Source | None
    answer: str
    mode: Literal["model", "mock", "recorded", "retrieval"]
    cached: bool = False
    model: str | None = None
    prompt_version: str
    reason: Kind | None = None


class ErrorView(BaseModel):
    kind: Kind
    message: str
    request_id: str
    retryable: bool
    fields: dict[str, str] = Field(default_factory=dict)


class JobView(BaseModel):
    id: str
    request_id: str
    state: Literal["queued", "running", "completed", "failed", "cancelled"]
    stage: str
    created_at: float
    result: Result | None = None
    error: ErrorView | None = None
