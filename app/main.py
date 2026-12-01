import asyncio
import hashlib
import re
from urllib.parse import urlsplit
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

from .config import load_settings
from .errors import CATALOG, Failure
from .models import Input, JobView, MAX_QUESTION, MIN_QUESTION, Source
from .providers import make_provider
from .search import Knowledge
from .service import Workshop, logger
from .store import Store

STATIC = Path(__file__).parent / "static"
COOKIE = "workshop_session"


def make_app(settings=None, *, knowledge=None, provider=None):
    cfg = settings or load_settings()

    @asynccontextmanager
    async def lifespan(app):
        store = Store(cfg.database)
        store.recover()
        workshop = Workshop(cfg, store, knowledge or Knowledge(), provider or make_provider(cfg), logger(cfg.log_file))
        app.state.workshop = workshop
        app.state.tasks = {}
        try:
            yield
        finally:
            tasks = list(app.state.tasks.values())
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            for handler in workshop.log.handlers:
                handler.close()

    app = FastAPI(title="Майстерня · Довідник", version=cfg.version, lifespan=lifespan,
                  docs_url=None, redoc_url=None, openapi_url=None)

    def error(request, failure, fields=None):
        status, _, _ = CATALOG[failure.kind]
        headers = {}
        if failure.retry_after is not None:
            headers["Retry-After"] = str(failure.retry_after)
        if failure.kind == "auth" and cfg.mode == "protected":
            headers["WWW-Authenticate"] = 'Basic realm="Workshop", charset="UTF-8"'
        return JSONResponse(failure.view(request.state.id, fields).model_dump(), status, headers=headers)

    def valid_access(request):
        if cfg.mode == "local":
            return True
        import base64
        try:
            prefix, raw = request.headers.get("authorization", "").split()
            userpass = base64.b64decode(raw, validate=True)
        except ValueError:
            return False
        return prefix.lower() == "basic" and secrets.compare_digest(
            userpass, f"{cfg.access_user}:{cfg.access_secret}".encode())

    @app.middleware("http")
    async def transport(request, next_handler):
        request.state.id = uuid4().hex
        try:
            host = request.headers.get("host", "")
            hostname = urlsplit("//" + host).hostname or ""
            trusted = {item.strip().strip("[]").lower() for item in cfg.allowed_hosts.split(",")}
            origin = request.headers.get("origin")
            protected = request.url.path not in {"/api/health"}
            denied = (hostname.lower() not in trusted
                      or (request.method == "POST" and origin and origin != f"{request.url.scheme}://{host}")
                      or (protected and not valid_access(request)))
            response = error(request, Failure("auth")) if denied else await next_handler(request)
        except Exception:
            response = error(request, Failure("internal"))
        response.headers["X-Request-ID"] = request.state.id
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = "default-src 'self'; object-src 'none'; frame-ancestors 'none'"
        request.app.state.workshop.record(event="http", request_id=request.state.id, http_status=response.status_code)
        return response

    @app.exception_handler(Failure)
    async def failure_handler(request, exc):
        return error(request, exc)

    @app.exception_handler(RequestValidationError)
    async def validation_handler(request, exc):
        fields = {str(item["loc"][-1]): "Перевірте формат і довжину." for item in exc.errors() if item["loc"]}
        return error(request, Failure("validation"), fields)

    @app.exception_handler(HTTPException)
    async def http_error(request, exc):
        return error(request, Failure("not_found" if exc.status_code in {404, 405} else "internal"))

    def owner(request):
        token = request.cookies.get(COOKIE, "")
        if not re.fullmatch(r"[a-zA-Z0-9_-]{43}", token):
            raise Failure("auth")
        # A secret, unguessable owner token persists across restarts. Protected mode also requires Basic auth.
        return hashlib.sha256(token.encode()).hexdigest()

    @app.get("/")
    async def home(request: Request):
        response = FileResponse(STATIC / "index.html")
        if not re.fullmatch(r"[a-zA-Z0-9_-]{43}", request.cookies.get(COOKIE, "")):
            response.set_cookie(COOKIE, secrets.token_urlsafe(32), httponly=True,
                samesite="strict", secure=request.url.scheme == "https", max_age=604800)
        return response

    @app.get("/api/health")
    async def health(request: Request):
        workshop = request.app.state.workshop
        ready = workshop.store.ready() and bool(workshop.knowledge.sources)
        return JSONResponse({"status": "ready" if ready else "unavailable", "version": cfg.version,
            "commit": cfg.commit, "provider": cfg.provider, "model": cfg.model,
            "mode": cfg.mode, "storage": ready, "retrieval": workshop.knowledge.version, "circuit": workshop.circuit,
            "ai_enabled": cfg.ai_enabled, "prompt_version": workshop.prompt_version}, 200 if ready else 503)

    @app.get("/api/config")
    async def client_config():
        return {"min_question": MIN_QUESTION, "max_question": MAX_QUESTION}

    @app.get("/api/sources/{source_id}", response_model=Source)
    async def source(source_id: str, request: Request):
        return request.app.state.workshop.knowledge.get(source_id)

    @app.get("/api/jobs", response_model=list[JobView])
    async def recent(request: Request):
        return request.app.state.workshop.store.list(owner(request))

    @app.get("/api/jobs/{job_id}", response_model=JobView)
    async def job(job_id: str, request: Request):
        return request.app.state.workshop.store.get(owner(request), job_id)

    async def run(workshop, account, job_view, payload):
        def progress(stage):
            workshop.store.transition(job_view.id, "running", stage)
            workshop.record(event="job", request_id=job_view.request_id, stage=stage)

        try:
            result = await workshop.answer(account, payload.question, payload.fresh, job_view.request_id, progress)
            workshop.store.transition(job_view.id, "completed", "done", result=result)
            workshop.record(event="done", request_id=job_view.request_id, mode=result.mode, cached=result.cached)
        except asyncio.CancelledError:
            workshop.store.transition(job_view.id, "cancelled", "cancelled")
            workshop.record(event="cancel", request_id=job_view.request_id)
            raise
        except Exception as exc:
            failure = exc if isinstance(exc, Failure) else Failure("internal")
            workshop.store.transition(job_view.id, "failed", "error", error=failure.view(job_view.request_id))
            workshop.record(event="failed", request_id=job_view.request_id, kind=failure.kind)

    @app.post("/api/jobs", status_code=202, response_model=JobView)
    async def create(payload: Input, request: Request,
                     key: str = Header(alias="Idempotency-Key", min_length=12, max_length=80)):
        account = owner(request)
        digest = hashlib.sha256((account + payload.model_dump_json()).encode()).hexdigest()
        workshop = request.app.state.workshop
        view, new = workshop.store.create(account, key, digest, request.state.id, cfg.per_minute, cfg.concurrent)
        if new:
            task = asyncio.create_task(run(workshop, account, view, payload))
            tasks = request.app.state.tasks
            tasks[view.id] = task
            task.add_done_callback(lambda _: tasks.pop(view.id, None))
        return view

    @app.post("/api/jobs/{job_id}/cancel", response_model=JobView)
    async def cancel(job_id: str, request: Request):
        account = owner(request)
        store = request.app.state.workshop.store
        view = store.get(account, job_id)
        if view.state in {"queued", "running"}:
            store.transition(job_id, "cancelled", "cancelled")
            task = request.app.state.tasks.get(job_id)
            if task:
                task.cancel()
        return store.get(account, job_id)

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app
