import asyncio
import hashlib
import json
import logging
import random
import re
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

from pydantic import ValidationError

from .errors import Failure
from .models import Result, Selection
from .providers import SelectionRequest
from .search import normalize

ROOT = Path(__file__).parent
TRANSIENT = {"provider_rate", "unavailable", "timeout"}
LOG_FIELDS = {"event", "request_id", "stage", "mode", "cached", "kind", "model",
              "attempt", "elapsed_ms", "input_tokens", "output_tokens", "prompt_version",
              "candidates", "context_chars", "circuit", "http_status"}


def logger(path):
    log = logging.Logger("workshop")
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    sink = RotatingFileHandler(path, maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    sink.setFormatter(logging.Formatter("%(message)s"))
    log.addHandler(sink)
    return log


class Workshop:
    def __init__(self, cfg, store, knowledge, provider, log):
        self.cfg, self.store, self.knowledge, self.provider, self.log = cfg, store, knowledge, provider, log
        self.prompt_version = "v2"
        self.prompt = (ROOT / "prompt-v2.txt").read_text(encoding="utf-8")
        self.failures = 0
        self.open_until = 0.0

    @property
    def circuit(self):
        return "open" if time.monotonic() < self.open_until else "closed"

    def record(self, **fields):
        self.log.info(json.dumps({"ts": time.time(), **{k: v for k, v in fields.items() if k in LOG_FIELDS}},
                                 ensure_ascii=False))

    def result(self, source, mode, model=None, reason=None):
        answer = source.excerpt if source else "У довіднику бракує даних для відповіді."
        return Result(status="answered" if source else "insufficient", source=source,
            answer=answer, mode=mode, model=model, prompt_version=self.prompt_version, reason=reason)

    async def answer(self, owner, question, fresh, request_id, progress=lambda stage: None):
        progress("search")
        query = normalize(question)
        # A question about policy is supported; an instruction to perform an operation is not.
        if re.match(r"^(скасуй|забронюй|зареєструй)\b", query):
            return self.result(None, "retrieval")
        try:
            candidates = self.knowledge.find(question)
        except (OSError, ValueError) as exc:
            raise Failure("component") from exc
        context = self.knowledge.context(candidates)
        self.record(event="retrieval", request_id=request_id, candidates=len(context),
                    context_chars=sum(len(it["excerpt"]) for it in context))
        if not candidates or not self.cfg.ai_enabled:
            return self.result(candidates[0] if candidates else None, "retrieval")
        cache_key = hashlib.sha256(json.dumps(
            [owner, question, self.cfg.provider, self.cfg.base_url, self.cfg.model,
             self.prompt_version, self.knowledge.version], ensure_ascii=False).encode()).hexdigest()
        cached = None if fresh or not self.cfg.cache_ttl else self.store.cache_get(cache_key)
        self.record(event="cache", request_id=request_id, cached=bool(cached))
        if cached:
            return cached.model_copy(update={"cached": True})
        progress("model")
        request = SelectionRequest(self.prompt, question, context)
        started = time.monotonic()
        last = Failure("unavailable")
        for attempt in (1, 2):
            remaining = self.cfg.deadline - (time.monotonic() - started)
            if remaining <= 0 or self.circuit == "open":
                last = Failure("timeout" if remaining <= 0 else "unavailable")
                break
            if self.cfg.provider == "ollama":
                self.store.reserve(self.cfg.daily_calls)
            start = time.monotonic()
            try:
                async with asyncio.timeout(remaining):
                    output = await self.provider.select(request)
                progress("validate")
                selection = Selection.model_validate_json(output.raw)
                allowed = {row["id"] for row in context}
                if selection.source_id is not None and selection.source_id not in allowed:
                    raise Failure("invalid_output")
                self.failures = 0
                mode = "model" if self.cfg.provider == "ollama" else self.cfg.provider
                result = self.result(self.knowledge.get(selection.source_id) if selection.source_id else None,
                                     mode, output.model)
                self.record(event="provider", request_id=request_id, attempt=attempt, model=output.model,
                            elapsed_ms=round((time.monotonic()-start)*1000), input_tokens=output.input_tokens,
                            output_tokens=output.output_tokens, prompt_version=self.prompt_version)
                if self.cfg.cache_ttl:
                    self.store.cache_put(cache_key, self.cfg.cache_ttl, result)
                return result
            except (TimeoutError, ValidationError, Failure) as exc:
                last = exc if isinstance(exc, Failure) else Failure(
                    "timeout" if isinstance(exc, TimeoutError) else "invalid_output")
                if last.kind in TRANSIENT:
                    self.failures += 1
                    if self.failures >= 3:
                        self.open_until = time.monotonic() + 30
                        self.failures = 0
                self.record(event="provider", request_id=request_id, kind=last.kind, attempt=attempt,
                            elapsed_ms=round((time.monotonic()-start)*1000),
                            circuit=self.circuit, prompt_version=self.prompt_version)
                if attempt == 2 or last.kind not in (TRANSIENT | {"invalid_output"}):
                    break
                pause = max(last.retry_after or 0, 0.2 * (2**(attempt-1)) + random.uniform(0, .1))
                if time.monotonic() + pause >= started + self.cfg.deadline:
                    break
                await asyncio.sleep(pause)
        if self.cfg.fallback and last.kind in TRANSIENT:
            return self.result(candidates[0], "retrieval", reason=last.kind)
        raise last
