"""The person graph, with three interchangeable homes.

RelateGraph  RelateDB, an embedded graph database: one file, no server. The default.
Neo4jGraph   a Neo4j server over its HTTP API, for people who already run one.
SQLiteGraph  a plain local file, when neither is available.

All hold the same thing: nodes of a core type, and relationships that each
carry how we know them (modality) and which units of text support them.
"""
from __future__ import annotations
import base64, json, re, sqlite3, urllib.error, urllib.request
from pathlib import Path
from . import config
from .ontology import NODE_TYPES, SELF_ID, normalize_relationship, normalize_type


def slug(text: str) -> str:
    s = re.sub(r"[^\w]+", "-", (text or "").strip().lower(), flags=re.UNICODE).strip("-")
    return s[:80] or "unnamed"


def node_id(type_: str, name: str) -> str:
    return f"{type_.lower()}:{slug(name)}"


def edge_id(src: str, rel: str, dst: str) -> str:
    return f"{src}|{rel}|{dst}"


def make_node(type_: str, name: str, description: str = "", id: str | None = None, **props) -> dict:
    core, sub = normalize_type(type_)
    n = {"id": id or node_id(core, name), "type": core, "name": name.strip(), "description": description.strip()}
    if sub:
        n["subtype"] = sub
    n.update({k: v for k, v in props.items() if v not in (None, "", [])})
    return n


def make_edge(src: str, rel: str, dst: str, modality: str = "inferred", evidence: list[str] | None = None,
              quote: str = "", ts: str = "", **props) -> dict:
    core, label = normalize_relationship(rel)
    e = {"id": edge_id(src, core if not label else f"{core}:{slug(label)}", dst), "src": src, "rel": core, "dst": dst,
         "modality": modality, "evidence": list(evidence or []), "quote": quote[:500], "ts": ts}
    if label:
        e["label"] = label
    e.update({k: v for k, v in props.items() if v not in (None, "", [])})
    return e


def _merge_node(old: dict | None, new: dict) -> dict:
    if not old:
        return new
    out = dict(old)
    for k, v in new.items():
        if k == "description":
            if len(str(v)) > len(str(old.get(k, ""))):
                out[k] = v
        elif k == "aliases":
            out[k] = sorted(set(old.get(k, [])) | set(v))
        elif v not in (None, "", []):
            out[k] = v if not old.get(k) else old[k]
    return out


_RANK = ["inferred", "hypothesized", "planned", "reported", "requested", "observed", "stated", "verified"]


def _merge_edge(old: dict | None, new: dict) -> dict:
    if not old:
        return new
    out = dict(old)
    out["evidence"] = sorted(set(old.get("evidence", [])) | set(new.get("evidence", [])))
    if _RANK.index(new.get("modality", "inferred")) > _RANK.index(old.get("modality", "inferred")):
        out["modality"] = new["modality"]
        if new.get("quote"):
            out["quote"] = new["quote"]
    if not out.get("quote") and new.get("quote"):
        out["quote"] = new["quote"]
    for k, v in new.items():
        if k not in out and v not in (None, "", []):
            out[k] = v
    return out


def _grams(text: str) -> list[str]:
    out = []
    for w in re.sub(r"\s+", " ", text.lower()).split(" "):
        if len(w) < 2:
            continue
        out.extend(w[i:i + 2] for i in range(len(w) - 1))
        out.extend(w[i:i + 3] for i in range(len(w) - 2))
    return out


class _Index:
    """In-memory BM25 over nodes. Rebuilt when the graph changes; fine up to a few hundred thousand nodes."""

    def __init__(self, graph: "Graph", k1: float = 1.2, b: float = 0.75):
        import math
        from collections import Counter, defaultdict
        self.nodes = [n for n in graph.nodes()]
        names = {n["id"]: n.get("name", "") for n in self.nodes}
        near = defaultdict(list)
        for e in graph.edges():
            for a, c in ((e["src"], e["dst"]), (e["dst"], e["src"])):
                if c != SELF_ID and a != SELF_ID and len(near[a]) < 12 and names.get(c):
                    near[a].append(names[c])
        tfs = [Counter(_grams(_node_text(n) + "\n" + " ".join(near.get(n["id"], [])))) for n in self.nodes]
        n_docs = max(1, len(tfs))
        avg = sum(sum(c.values()) for c in tfs) / n_docs or 1.0
        df = Counter(t for c in tfs for t in c)
        self.idf = {t: math.log(1 + (n_docs - d + 0.5) / (d + 0.5)) for t, d in df.items()}
        self.inv = defaultdict(list)
        for i, c in enumerate(tfs):
            length = sum(c.values())
            for t, f in c.items():
                self.inv[t].append((i, f * (k1 + 1) / (f + k1 * (1 - b + b * length / avg))))

    def search(self, query: str, k: int) -> list[tuple[dict, float]]:
        scores: dict[int, float] = {}
        for t in set(_grams(query)):
            w = self.idf.get(t)
            if w:
                for i, x in self.inv[t]:
                    scores[i] = scores.get(i, 0.0) + w * x
        top = sorted(scores, key=lambda i: -scores[i])[:k]
        return [(_strip(self.nodes[i]), scores[i]) for i in top if self.nodes[i]["id"] != SELF_ID]


class Graph:
    """What every backend provides."""
    def upsert_nodes(self, nodes: list[dict], overwrite: bool = False) -> None: raise NotImplementedError
    def upsert_edges(self, edges: list[dict]) -> None: raise NotImplementedError
    def get(self, id: str) -> dict | None: raise NotImplementedError
    def nodes(self, type_: str | None = None) -> list[dict]: raise NotImplementedError
    def edges(self) -> list[dict]: raise NotImplementedError
    def edges_of(self, ids: list[str]) -> list[dict]: raise NotImplementedError
    def clear(self) -> None: raise NotImplementedError

    _index = None

    def search(self, query: str, k: int = 10) -> list[tuple[dict, float]]:
        """Rank nodes against a query: BM25 over character 2- and 3-grams of each node's own text
        plus the names of its neighbours. See research/ for why (it more than doubled recall over
        word or trigram full-text search, and needs no tokenizer for any language)."""
        if self._index is None:
            self._index = _Index(self)
        return self._index.search(query, k)

    def load_evidence(self, store) -> dict:
        """Put the source text itself next to the graph. The SQLite home already holds both, so nothing to do there."""
        return {"sources": 0, "units": 0, "links": 0}

    def ensure_self(self, name: str = "", aliases: list[str] | None = None) -> None:
        if not self.get(SELF_ID):
            self.upsert_nodes([make_node("Person", name or "me", "The owner of this graph.", id=SELF_ID,
                                         aliases=aliases or [])])

    def counts(self) -> dict:
        ns, es = self.nodes(), self.edges()
        by_type: dict[str, int] = {}
        for n in ns:
            by_type[n["type"]] = by_type.get(n["type"], 0) + 1
        by_rel: dict[str, int] = {}
        for e in es:
            by_rel[e["rel"]] = by_rel.get(e["rel"], 0) + 1
        return {"nodes": len(ns), "edges": len(es), "by_type": by_type, "by_rel": by_rel}

    def resolve(self, type_: str, name: str) -> str:
        """Find an existing node this name refers to, or return the id a new one would get."""
        core, _ = normalize_type(type_)
        nid = node_id(core, name)
        if self.get(nid):
            return nid
        key = re.sub(r"\s+", "", name).lower()
        for n in self.nodes(core):
            names = [n.get("name", "")] + list(n.get("aliases", []))
            if any(re.sub(r"\s+", "", x).lower() == key for x in names):
                return n["id"]
        return nid


# ---------------------------------------------------------------- SQLite
class SQLiteGraph(Graph):
    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path else config.path("graph.sqlite")
        self.db = sqlite3.connect(self.path)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS nodes(id TEXT PRIMARY KEY, type TEXT, name TEXT, body TEXT);
            CREATE TABLE IF NOT EXISTS edges(id TEXT PRIMARY KEY, src TEXT, rel TEXT, dst TEXT, body TEXT);
            CREATE INDEX IF NOT EXISTS edges_src ON edges(src);
            CREATE INDEX IF NOT EXISTS edges_dst ON edges(dst);
            CREATE VIRTUAL TABLE IF NOT EXISTS nodes_fts USING fts5(id UNINDEXED, text, tokenize='trigram');
        """)
        try:
            self.path.chmod(0o600)
        except OSError:
            pass

    def get(self, id):
        r = self.db.execute("SELECT body FROM nodes WHERE id=?", (id,)).fetchone()
        return json.loads(r[0]) if r else None

    def upsert_nodes(self, nodes, overwrite=False):
        self._index = None
        for n in nodes:
            m = dict(n) if overwrite else _merge_node(self.get(n["id"]), n)
            self.db.execute("INSERT OR REPLACE INTO nodes VALUES(?,?,?,?)",
                            (m["id"], m["type"], m.get("name", ""), json.dumps(m, ensure_ascii=False)))
            self.db.execute("DELETE FROM nodes_fts WHERE id=?", (m["id"],))
            self.db.execute("INSERT INTO nodes_fts VALUES(?,?)", (m["id"], _node_text(m)))
        self.db.commit()

    def upsert_edges(self, edges):
        self._index = None
        for e in edges:
            r = self.db.execute("SELECT body FROM edges WHERE id=?", (e["id"],)).fetchone()
            m = _merge_edge(json.loads(r[0]) if r else None, e)
            self.db.execute("INSERT OR REPLACE INTO edges VALUES(?,?,?,?,?)",
                            (m["id"], m["src"], m["rel"], m["dst"], json.dumps(m, ensure_ascii=False)))
        self.db.commit()

    def nodes(self, type_=None):
        q, a = ("SELECT body FROM nodes WHERE type=?", (type_,)) if type_ else ("SELECT body FROM nodes", ())
        return [json.loads(r[0]) for r in self.db.execute(q, a)]

    def edges(self):
        return [json.loads(r[0]) for r in self.db.execute("SELECT body FROM edges")]

    def edges_of(self, ids):
        if not ids:
            return []
        marks = ",".join("?" * len(ids))
        rows = self.db.execute(f"SELECT body FROM edges WHERE src IN ({marks}) OR dst IN ({marks})", (*ids, *ids))
        return [json.loads(r[0]) for r in rows]

    def clear(self):
        self._index = None
        self.db.executescript("DELETE FROM nodes; DELETE FROM edges; DELETE FROM nodes_fts;")
        self.db.commit()


def _node_text(n: dict) -> str:
    parts = [n.get("name", ""), n.get("description", "")]
    parts += [str(n.get(k, "")) for k in ("statement", "situation", "choice", "rationale", "summary", "text", "condition")]
    parts += list(n.get("aliases", []))
    return "\n".join(p for p in parts if p)


# ---------------------------------------------------------------- Neo4j
class CypherGraph(Graph):
    """Shared by the two Cypher homes. Nodes carry the label :Doppel plus their type, source text is
    :DoppelUnit, so doppel's data never mixes with anything else in the same database."""

    def run(self, stmt: str, params: dict | None = None) -> list[list]:
        raise NotImplementedError

    def _setup(self) -> None:
        self.run("CREATE CONSTRAINT doppel_id IF NOT EXISTS FOR (n:Doppel) REQUIRE n.id IS UNIQUE")
        try:
            self.run("CREATE FULLTEXT INDEX doppel_text IF NOT EXISTS FOR (n:Doppel) ON EACH [n.name, n.search_text]")
        except Exception:
            pass          # only a convenience for people browsing the database; doppel ranks nodes itself

    @staticmethod
    def _flat(d: dict) -> dict:
        """Neo4j properties are scalars or lists of scalars; anything else is stored as JSON text."""
        out = {}
        for k, v in d.items():
            if isinstance(v, (str, int, float, bool)) or (isinstance(v, list) and all(isinstance(x, (str, int, float)) for x in v)):
                out[k] = v
            else:
                out[k] = json.dumps(v, ensure_ascii=False)
        return out

    def get(self, id):
        r = self.run("MATCH (n:Doppel {id:$id}) RETURN properties(n)", {"id": id})
        return _strip(r[0][0]) if r else None

    def upsert_nodes(self, nodes, overwrite=False):
        self._index = None
        by_type: dict[str, list[dict]] = {}
        for n in nodes:
            m = dict(n) if overwrite else _merge_node(self.get(n["id"]), n)
            m["search_text"] = _node_text(m)
            by_type.setdefault(m["type"], []).append(self._flat(m))
        for t, rows in by_type.items():
            if t not in NODE_TYPES:
                raise Neo4jError(f"unknown node type {t}")
            for i in range(0, len(rows), 500):
                self.run(f"UNWIND $rows AS r MERGE (n:Doppel {{id:r.id}}) SET n = r, n:`{t}`", {"rows": rows[i:i + 500]})

    def upsert_edges(self, edges):
        self._index = None
        by_rel: dict[str, list[dict]] = {}
        for e in edges:
            r = self.run("MATCH (:Doppel)-[r {id:$id}]->(:Doppel) RETURN properties(r)", {"id": e["id"]})
            m = _merge_edge(r[0][0] if r else None, e)
            by_rel.setdefault(m["rel"], []).append(self._flat(m))
        for rel, rows in by_rel.items():
            for i in range(0, len(rows), 500):
                self.run(f"UNWIND $rows AS r MATCH (a:Doppel {{id:r.src}}), (b:Doppel {{id:r.dst}}) "
                         f"MERGE (a)-[e:`{rel}` {{id:r.id}}]->(b) SET e = r", {"rows": rows[i:i + 500]})

    def nodes(self, type_=None):
        if type_:
            rows = self.run("MATCH (n:Doppel) WHERE n.type = $t RETURN properties(n)", {"t": type_})
        else:
            rows = self.run("MATCH (n:Doppel) RETURN properties(n)")
        return [_strip(r[0]) for r in rows]

    def edges(self):
        return [r[0] for r in self.run("MATCH (:Doppel)-[r]->(:Doppel) RETURN properties(r)")]

    def edges_of(self, ids):
        if not ids:
            return []
        rows = self.run("MATCH (a:Doppel)-[r]-(:Doppel) WHERE a.id IN $ids RETURN DISTINCT properties(r)", {"ids": list(ids)})
        return [r[0] for r in rows]

    def clear(self):
        self._index = None
        for label in ("Doppel", "DoppelUnit", "DoppelSource"):
            while self.run(f"MATCH (n:`{label}`) WITH n LIMIT 20000 DETACH DELETE n RETURN count(*)")[0][0]:
                pass

    def load_evidence(self, store) -> dict:
        """Every source file and every unit of text becomes a node, and each fact node points at the text behind it.

        (:DoppelSource)-[:CONTAINS]->(:DoppelUnit)   and   (:Doppel)-[:EVIDENCED_BY]->(:DoppelUnit)
        Text was already stripped of secrets when it was collected.
        """
        self.run("CREATE CONSTRAINT doppel_unit_id IF NOT EXISTS FOR (n:DoppelUnit) REQUIRE n.id IS UNIQUE")
        self.run("CREATE CONSTRAINT doppel_source_id IF NOT EXISTS FOR (n:DoppelSource) REQUIRE n.id IS UNIQUE")
        self.run("CREATE FULLTEXT INDEX doppel_unit_text IF NOT EXISTS FOR (n:DoppelUnit) ON EACH [n.text]")
        out = {"sources": 0, "units": 0, "links": 0}
        rows = [dict(r) for r in store.db.execute("SELECT id, path, kind, mtime, bytes FROM sources")]
        for i in range(0, len(rows), 2000):
            self.run("UNWIND $rows AS r MERGE (s:DoppelSource {id:r.id}) SET s = r", {"rows": rows[i:i + 2000]})
        out["sources"] = len(rows)
        batch, size = [], 0

        def flush():
            nonlocal batch, size
            if batch:
                self.run("UNWIND $rows AS r MERGE (u:DoppelUnit {id:r.id}) SET u = r WITH u, r "
                         "MATCH (s:DoppelSource {id:r.source_id}) MERGE (s)-[:CONTAINS]->(u)", {"rows": batch})
                out["units"] += len(batch)
            batch, size = [], 0
        for r in store.db.execute("SELECT id, source_id, kind, author, ts, locator, text FROM units"):
            batch.append(dict(r))
            size += len(r["text"])
            if len(batch) >= 1000 or size > 3_000_000:
                flush()
        flush()
        pairs = set()
        for e in self.edges():
            for u in e.get("evidence", []):
                pairs.add((e["dst"], u))
                if e["src"] != SELF_ID:
                    pairs.add((e["src"], u))
        pairs = [{"n": n, "u": u} for n, u in sorted(pairs)]
        for i in range(0, len(pairs), 5000):
            out["links"] += self.run("UNWIND $rows AS r MATCH (n:Doppel {id:r.n}) MATCH (u:DoppelUnit {id:r.u}) "
                                     "MERGE (n)-[x:EVIDENCED_BY]->(u) RETURN count(x)", {"rows": pairs[i:i + 5000]})[0][0]
        return out


class Neo4jError(RuntimeError):
    pass


class RelateGraph(CypherGraph):
    """RelateDB (https://relatedb.ai): an embedded graph database. One file, no server, same Cypher.
    The default home for the graph."""

    def __init__(self, path: str | Path | None = None):
        try:
            import relate
        except ImportError as e:
            raise Neo4jError("RelateDB is not installed. Run `pip install relate-db`, or use `--backend sqlite`.") from e
        self.path = Path(path) if path else config.path("graph.rl")
        self._relate = relate
        try:
            self.conn = relate.connect(str(self.path))
        except relate.Error as e:
            raise Neo4jError(f"Cannot open {self.path}: {e}. Only one process can write to a store at a time; "
                             f"stop `doppel serve` or another doppel command first.") from e
        try:
            self.path.chmod(0o600)
        except OSError:
            pass
        self._setup()

    def run(self, stmt, params=None):
        try:
            return [list(r.values()) for r in self.conn.execute(stmt, params or {})]
        except self._relate.Error as e:
            raise Neo4jError(str(e)) from e


class Neo4jGraph(CypherGraph):
    """A Neo4j server over its HTTP API (no driver to install). For people who already run one."""

    def __init__(self, cfg: dict | None = None):
        cfg = cfg or config.load()
        self.url = f"{cfg['neo4j_http'].rstrip('/')}/db/{cfg.get('neo4j_database', 'neo4j')}/tx/commit"
        token = base64.b64encode(f"{cfg.get('neo4j_user', 'neo4j')}:{config.neo4j_password()}".encode()).decode()
        self.headers = {"Authorization": "Basic " + token, "Content-Type": "application/json", "Accept": "application/json"}
        self._setup()

    def run(self, stmt: str, params: dict | None = None) -> list[list]:
        body = json.dumps({"statements": [{"statement": stmt, "parameters": params or {}}]}).encode()
        req = urllib.request.Request(self.url, data=body, headers=self.headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                out = json.loads(r.read())
        except urllib.error.HTTPError as e:
            raise Neo4jError(f"Neo4j answered {e.code}. Check the password in {config.path('neo4j-password')}.") from e
        except (urllib.error.URLError, OSError) as e:
            raise Neo4jError(f"Cannot reach Neo4j at {self.url}. Is it running? ({e})") from e
        if out.get("errors"):
            raise Neo4jError(out["errors"][0].get("message", "query failed"))
        return [row["row"] for res in out["results"] for row in res["data"]]


def _strip(n: dict) -> dict:
    n = dict(n)
    n.pop("search_text", None)
    return n


_OPEN: dict[str, "RelateGraph"] = {}


def open_graph(cfg: dict | None = None) -> Graph:
    cfg = cfg or config.load()
    backend = cfg.get("backend", "relate")
    if backend == "relate":
        key = str(config.path("graph.rl"))          # a store accepts one open handle, so share it within the process
        if key not in _OPEN:
            _OPEN[key] = RelateGraph()
        return _OPEN[key]
    return Neo4jGraph(cfg) if backend == "neo4j" else SQLiteGraph()
