import asyncio
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Protocol

import httpx

from .errors import Failure
from .models import ProviderOutput, Selection

HERE = Path(__file__).parent


@dataclass(frozen=True)
class SelectionRequest:
    prompt: str
    question: str
    candidates: list[dict]

    def messages(self):
        # JSON encoding keeps the tagged blocks structurally independent of user input.
        return [
            {"role": "system", "content": self.prompt},
            {"role": "user", "content": json.dumps({"QUESTION": self.question[:320],
                  "CANDIDATES": self.candidates[:3]}, ensure_ascii=False)},
        ]


class Provider(Protocol):
    async def select(self, request: SelectionRequest) -> ProviderOutput: ...


class Mock:
    def __init__(self, settings):
        self.settings = settings

    async def select(self, request):
        await asyncio.sleep(self.settings.mock_delay)
        failure = self.settings.mock_failure
        if failure in ("timeout", "unavailable", "provider_rate"):
            raise Failure(failure, 1 if failure == "provider_rate" else None)
        source = request.candidates[0]["id"] if request.candidates else None
        raw = json.dumps({"source_id": source})
        if failure == "invalid_output":
            raw = '{"source_id":"foreign","internal":true}'
        return ProviderOutput(raw=raw, model="mock-1")


class Recorded:
    def __init__(self):
        self.records = json.loads((HERE / "records.json").read_text(encoding="utf-8"))

    async def select(self, request):
        key = request.candidates[0]["id"] if request.candidates else "none"
        if key not in self.records:
            raise Failure("unavailable")
        return ProviderOutput.model_validate(self.records[key])


def retry_seconds(value):
    if not value:
        return None
    try:
        return max(0, int(value))
    except ValueError:
        try:
            return max(0, int((parsedate_to_datetime(value)-datetime.now(timezone.utc)).total_seconds()))
        except (ValueError, TypeError, OverflowError):
            return None


class Ollama:
    def __init__(self, settings):
        self.settings = settings

    async def select(self, request):
        cfg = self.settings
        url = cfg.base_url.rstrip("/") + "/chat/completions"
        timeout = httpx.Timeout(cfg.read_timeout, connect=cfg.connect_timeout, write=cfg.read_timeout, pool=1)
        payload = {"model": cfg.model, "messages": request.messages(), "temperature": 0, "max_tokens": 128,
                   "response_format": {"type": "json_schema", "json_schema": {
                       "name": "selection", "strict": True, "schema": Selection.model_json_schema()}}}
        try:
            async with httpx.AsyncClient(timeout=timeout, trust_env=False) as client:
                response = await client.post(url, json=payload,
                    headers={"Authorization": f"Bearer {cfg.api_key or 'ollama'}"})
        except httpx.TimeoutException as exc:
            raise Failure("timeout") from exc
        except httpx.RequestError as exc:
            raise Failure("unavailable") from exc
        if response.status_code == 429:
            raise Failure("provider_rate", retry_seconds(response.headers.get("retry-after")))
        if response.status_code >= 500:
            raise Failure("unavailable")
        if response.is_error:
            raise Failure("internal")
        try:
            body = response.json()
            choice = body["choices"][0]
            text = choice["message"]["content"]
            if choice.get("finish_reason") == "length" or not isinstance(text, str):
                raise ValueError("incomplete")
            usage = body.get("usage") or {}
            return ProviderOutput(raw=text, model=body.get("model") or cfg.model,
                                  input_tokens=usage.get("prompt_tokens") or 0,
                                  output_tokens=usage.get("completion_tokens") or 0)
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise Failure("invalid_output") from exc


def make_provider(cfg):
    if cfg.provider == "ollama":
        return Ollama(cfg)
    if cfg.provider == "recorded":
        return Recorded()
    return Mock(cfg)
