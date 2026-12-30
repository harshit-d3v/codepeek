"""Explicit loopback-only provider, never called by index or MCP."""

import heapq
import http.client
import json
import math

from adapter import core, rank
from retrieval import live


class Ollama:
    def request(self, path, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request(
                "GET" if body is None else "POST",
                "/api/" + path,
                None if body is None else json.dumps(body),
                {"Content-Type": "application/json"},
            )
            res = conn.getresponse()
            if res.status != 200:
                raise ValueError("provider unavailable")
            return json.loads(res.read(2000000))
        finally:
            conn.close()

    def __init__(self, model, port=11434, dimensions=None):
        self.port = port
        self.dimensions = dimensions
        for item in self.request("tags")["models"]:
            if item["name"] == model and not item.get("remote_host") and "cloud" not in model.lower():
                self.model = model
                self.version = model + "@" + item["digest"]
                return
        raise ValueError("local model not installed")

    def vector(self, text):
        values = self.request("embed", dict(model=self.model, input=text))["embeddings"][0]
        validate(values, self.dimensions)
        self.dimensions = len(values)
        return values


def validate(values, dimensions):
    if (
        not isinstance(values, list)
        or not 1 <= len(values) <= 8192
        or (dimensions is not None and len(values) != dimensions)
        or not all(type(x) in (int, float) and math.isfinite(x) for x in values)
    ):
        raise ValueError("invalid embedding")


def embed(db, root, provider):
    db.execute("""create table if not exists embeddings(path text references files on delete cascade,
        version text, symbol integer, vector text,primary key(version,symbol))""")
    n = 0
    last = None
    for r in db.execute(
        """select s.*,f.fingerprint from symbols s join files f using(path)
        where not exists(select 1 from embeddings e where e.version=? and e.symbol=s.id)
        order by path,line""",
        (provider.version,),
    ):
        if last != r["path"]:
            lines = live(root, r["path"], r["fingerprint"])
            last = r["path"]
        text = "\n".join(lines[max(0, r["line"] - 3) : r["end"]])[:6000]
        vector = provider.vector(text)
        with db:
            db.execute(
                "insert or ignore into embeddings values(?,?,?,?)",
                (last, provider.version, r["id"], json.dumps(vector)),
            )
        n += 1
    return dict(embedded=n, version=provider.version)


def search(db, q, provider, limit, offset):
    vector = provider.vector(q)
    rows = db.execute(
        """select s.*,e.vector from embeddings e join symbols s on s.id=e.symbol
        where version=? order by s.id""",
        (provider.version,),
    )

    def scores():
        while group := rows.fetchmany(32):
            items = {r["id"]: dict(r) for r in group}
            batch = [
                dict(id=i, vector=json.loads(r.pop("vector")), lexical=rank(r["name"], q) / 100)
                for i, r in items.items()
            ]
            for candidate in batch:
                validate(candidate["vector"], len(vector))
            values = json.loads(
                core("hybrid", json.dumps(dict(vector=vector, candidates=batch)).encode())
            )
            for entry in values:
                yield {**items[entry["id"]], **entry}

    top = heapq.nlargest(limit + offset, scores(), key=lambda r: r["score"])
    if not top:
        raise ValueError("empty embedding cache")
    return top[offset:]
