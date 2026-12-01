import asyncio
import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.config import Settings
from app.errors import CATALOG, Failure
from app.main import make_app
from app.models import ProviderOutput, Selection
from app.providers import SelectionRequest
from app.search import Knowledge
from app.service import Workshop, logger
from app.store import Store


@pytest.fixture
def settings(tmp_path):
    return Settings(database=str(tmp_path/"db.sqlite3"), log_file=str(tmp_path/"audit.log"), mock_delay=.02)


def submit(client, question="Як записатися на майстер-клас?", key="example-key-1234", **payload):
    return client.post("/api/jobs", json={"question": question, **payload},
                       headers={"Idempotency-Key": key})


def done(client, job_id):
    for _ in range(200):
        response = client.get(f"/api/jobs/{job_id}")
        response.raise_for_status()
        row = response.json()
        if row["state"] not in {"queued", "running"}:
            return row
        time.sleep(.01)
    pytest.fail("Job did not reach a terminal state")


def test_contract_and_grounded_result(settings):
    app = make_app(settings)
    snapshot = Path("tests/openapi.json")
    assert app.openapi() == json.loads(snapshot.read_text(encoding="utf-8"))
    with TestClient(app) as c:
        assert c.get("/api/health").json()["status"] == "ready"
        assert c.get("/api/config").json()["max_question"] == 320
        assert c.get("/api/jobs").status_code == 401
        assert c.get("/").status_code == 200
        assert c.get("/static/main.js").status_code == 200
        assert c.get("/api/sources/unknown").status_code == 404
        assert c.get("/api/sources/booking").json()["id"] == "booking"
        assert submit(c, "x").status_code == 422
        response = submit(c)
        assert response.status_code == 202
        job_id = response.json()["id"]
        assert submit(c).json()["id"] == job_id
        assert submit(c, "Зовсім інше запитання").status_code == 409
        result = done(c,job_id)["result"]
        assert result["source"]["id"] == "booking"
        assert result["answer"] in result["source"]["content"]
        assert c.get("/api/jobs").json()[0]["id"] == job_id
        assert submit(c, key="cached-check-123").status_code == 202
        assert done(c,c.get("/api/jobs").json()[0]["id"])["result"]["cached"]


def test_isolation_and_cancel(settings):
    app = make_app(settings.model_copy(update={"mock_delay": .2}))
    with TestClient(app) as c:
        c.get("/")
        own = dict(c.cookies)
        job_id = submit(c).json()["id"]
        c.cookies.clear()
        c.get("/")
        assert c.get(f"/api/jobs/{job_id}").status_code == 404
        assert c.post(f"/api/jobs/{job_id}/cancel").status_code == 404
        c.cookies.clear()
        c.cookies.update(own)
        assert c.post(f"/api/jobs/{job_id}/cancel").json()["state"] == "cancelled"
        assert c.post(f"/api/jobs/{job_id}/cancel").json()["state"] == "cancelled"


def test_invalid_result_and_logs(settings):
    app = make_app(settings.model_copy(update={"mock_failure":"invalid_output", "api_key":"SECRET-MARKER"}))
    with TestClient(app) as c:
        c.get("/")
        assert "SECRET-MARKER" not in c.get("/api/health").text
        job_id = submit(c,"Як записатися PARAPHRASE-MARKER?").json()["id"]
        row = done(c,job_id)
        assert row["error"]["kind"] == "invalid_output"
        assert row["request_id"] == row["error"]["request_id"]
        log = Path(settings.log_file).read_text(encoding="utf-8")
        assert "SECRET-MARKER" not in log and "PARAPHRASE-MARKER" not in log
        assert sum(json.loads(line).get("kind")=="invalid_output" and
                   json.loads(line).get("event")=="provider" for line in log.splitlines()) == 2


@pytest.mark.parametrize("data", ['{"source_id":42}','{"tool":"write"}','{"source_id":"hours","debug":true}'])
def test_bad_structure(data):
    with pytest.raises(ValidationError):
        Selection.model_validate_json(data)


@pytest.mark.parametrize("kind", CATALOG)
def test_error_catalog(kind):
    view = Failure(kind).view("request")
    assert view.kind == kind and view.request_id == "request"
    assert isinstance(view.retryable,bool)


def test_application_and_controlled_fallback(settings):
    class Service:
        async def select(self, request):
            assert isinstance(request, SelectionRequest)
            raise Failure("unavailable")
    log = logger(settings.log_file)
    service = Workshop(settings,Store(settings.database),Knowledge(),Service(),log)
    r = asyncio.run(service.answer("user","Як записатися на майстер-клас?",True,"demo"))
    assert r.mode == "retrieval" and r.reason == "unavailable"
    for h in log.handlers:
        h.close()


def test_no_provider_for_invalid_input_or_disabled(settings):
    class Never:
        async def select(self, request):
            pytest.fail("unexpected provider call")
    with TestClient(make_app(settings.model_copy(update={"ai_enabled":False}),provider=Never())) as c:
        c.get("/")
        assert submit(c,"  ").status_code == 422
        result = done(c,submit(c).json()["id"])["result"]
        assert result["mode"] == "retrieval"


def test_restart_rate_and_daily_budget(settings):
    store = Store(settings.database)
    job, _ = store.create("owner","static","digest","trace",1,1)
    store.reserve(1)
    store = Store(settings.database)
    store.recover()
    assert store.get("owner",job.id).stage == "restart"
    with pytest.raises(Failure,match="rate_limit"):
        store.create("owner","other","digest","trace",1,1)
    with pytest.raises(Failure,match="budget"):
        store.reserve(1)


def test_component_failure_and_unsupported_action(settings):
    class Broken(Knowledge):
        def find(self, question):
            raise OSError("private")
    with TestClient(make_app(settings, knowledge=Broken())) as c:
        c.get("/")
        row = done(c,submit(c).json()["id"])
        assert row["error"]["kind"] == "component" and "private" not in str(row)
        row = done(c,submit(c,"Скасуй бронювання іншого.",key="unsupported-1234").json()["id"])
        assert row["result"]["status"] == "insufficient"


def test_recorded_and_protected_access(settings):
    protected = settings.model_copy(update={"mode": "protected", "access_secret": "local-demo-long-secret-1",
                                            "provider": "recorded"})
    with TestClient(make_app(protected)) as c:
        assert c.get("/api/health").status_code == 200
        assert c.get("/").status_code == 401
        c.auth = ("student", "local-demo-long-secret-1")
        c.get("/").raise_for_status()
        assert c.get("/api/jobs", headers={"Host": "invalid.test"}).status_code == 401
        assert c.post("/api/jobs", headers={"Origin": "https://invalid.test"}).status_code == 401
        result = done(c, submit(c).json()["id"])["result"]
        assert result["mode"] == "recorded" and result["source"]["id"] == "booking"
