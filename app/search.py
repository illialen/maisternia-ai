import hashlib
import json
import re
import unicodedata
from pathlib import Path

from .errors import Failure
from .models import Source


def normalize(text):
    text = unicodedata.normalize("NFKC", text).casefold().replace("’", "'")
    return " ".join(re.findall(r"[\w']+", text))


class Knowledge:
    def __init__(self, path=None):
        path = path or Path(__file__).with_name("knowledge.json")
        raw = path.read_bytes()
        self.version = hashlib.sha256(raw).hexdigest()[:16]
        self.documents = json.loads(raw)
        self.sources = {row["id"]: Source(id=row["id"], title=row["title"], excerpt=row["excerpt"],
                        content=row["content"], url="/api/sources/" + row["id"])
                        for row in self.documents}
        if len(self.sources) != len(self.documents) or not self.sources:
            raise ValueError("Некоректний каталог правил.")
        if any(source.excerpt not in source.content for source in self.sources.values()):
            raise ValueError("Витяг має дослівно міститися у правилі.")

    def get(self, source_id):
        if source_id not in self.sources:
            raise Failure("not_found")
        return self.sources[source_id]

    def find(self, question):
        text = normalize(question)
        scored = []
        for doc in self.documents:
            terms = [normalize(term) for term in doc["terms"]]
            weights = [3 if " " in term else 1 for term in terms
                       if term and re.search(r"(?<!\w)" + re.escape(term), text)]
            if weights:
                scored.append((sum(weights), doc["id"]))
        scored.sort(key=lambda row: (-row[0], row[1]))
        return [self.get(doc_id) for _, doc_id in scored[:3]]

    def context(self, sources):
        remaining = 1200
        data = []
        for source in sources:
            excerpt = source.excerpt[:min(350, remaining)]
            if not excerpt:
                break
            data.append({"id": source.id, "title": source.title, "excerpt": excerpt})
            remaining -= len(excerpt)
        return data
