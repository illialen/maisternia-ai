import argparse
import json
import time
from pathlib import Path
from uuid import uuid4

import httpx


def smoke(base_url, n):
    results = []
    with httpx.Client(base_url=base_url, timeout=5, trust_env=False) as client:
        health = client.get("/api/health")
        health.raise_for_status()
        assert health.json()["status"] == "ready"
        assert client.get("/api/jobs").status_code == 401
        page = client.get("/")
        assert page.is_success and "workshop_session" in page.cookies and "aria-live" in page.text
        assert client.get("/static/main.js").is_success
        assert client.post("/api/jobs", json={"question":""},
                          headers={"Idempotency-Key":uuid4().hex}).status_code == 422
        questions = [(item["input"]["question"],item["checks"]["source"])
                     for item in json.loads(Path("eval/cases.json").read_text(encoding="utf-8"))]
        for question, source in questions[:n]:
            key = uuid4().hex
            payload = {"question":question}
            response = client.post("/api/jobs", json=payload, headers={"Idempotency-Key":key})
            if response.status_code == 429 and response.json()["kind"] == "rate_limit":
                time.sleep(float(response.headers["Retry-After"]))
                response = client.post("/api/jobs", json=payload, headers={"Idempotency-Key":key})
            response.raise_for_status()
            job_id = response.json()["id"]
            start = time.monotonic()
            while time.monotonic() - start < 35:
                item = client.get(f"/api/jobs/{job_id}").json()
                if item["state"] not in {"queued", "running"}:
                    break
                time.sleep(.15)
            assert item["state"] == "completed", (job_id,item["state"])
            result = item["result"]
            got = result["source"]["id"] if result["source"] else None
            assert got == source,(source,got)
            results.append({"expected":source,"source":got,"mode":result["mode"],"cached":result["cached"]})
    return {"health":health.json(), "checked":results, "access":401, "bad_input":422}


if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--url",default="http://127.0.0.1:8080")
    parser.add_argument("--cases",type=int,default=3)
    parser.add_argument("--out",type=Path)
    args=parser.parse_args()
    data=smoke(args.url,args.cases)
    text=json.dumps(data,ensure_ascii=False,indent=2)+"\n"
    if args.out:
        args.out.write_text(text,encoding="utf-8")
    print(text)
