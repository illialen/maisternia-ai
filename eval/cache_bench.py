import asyncio
import json
import statistics
import tempfile
import time
from pathlib import Path

from app.config import Settings
from app.providers import Mock
from app.search import Knowledge
from app.service import Workshop, logger
from app.store import Store


async def run():
    report = {}
    questions = ["Як записатися на майстер-клас?", "Який графік роботи майстерні?"] * 4
    with tempfile.TemporaryDirectory() as work:
        for name, ttl in (("disabled", 0), ("enabled", 600)):
            home = Path(work)/name
            cfg = Settings(database=str(home/"db.sqlite3"), log_file=str(home/"app.log"),
                           cache_ttl=ttl, mock_delay=.08)
            log = logger(cfg.log_file)
            workshop = Workshop(cfg, Store(cfg.database), Knowledge(), Mock(cfg), log)
            hits = 0
            elapsed = []
            try:
                for n, question in enumerate(questions):
                    start = time.monotonic()
                    result = await workshop.answer("owner",question,False,f"bench-{n}")
                    elapsed.append((time.monotonic()-start)*1000)
                    assert result.source and result.status == "answered"
                    hits += result.cached
                lines = [json.loads(row) for row in Path(cfg.log_file).read_text(encoding="utf-8").splitlines()]
                report[name] = {"calls":sum(row["event"]=="provider" for row in lines),
                                "hits":hits,"p50_ms":round(statistics.median(elapsed),1)}
            finally:
                for handler in log.handlers:
                    handler.close()
    assert report["disabled"]["calls"] == 8 and report["enabled"]["calls"] == 2
    Path("eval/runs/cache.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    print(report)


if __name__ == "__main__":
    asyncio.run(run())
