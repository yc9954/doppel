"""Compare ways of finding the right record: chunk search, graph search, both.

Run against any built doppel home:
    DOPPEL_HOME=~/.doppel python research/scripts/retrieval_experiment.py [test-items.json]

Experiment A, single record. Each test item is a paraphrased question whose
answer is one known Decision node. A method scores a hit when that node, or a
unit of text that supports it, is among the top k results.

Experiment B, connected facts. For each project with several recorded tools,
problems and goals, ask about all of them at once and count how many of those
neighbours are named in what comes back, and how much text it took.

Only aggregate numbers are printed. No record content leaves the machine.
"""
from __future__ import annotations
import json, sys, time
from doppel import retrieve
from doppel.graph import open_graph
from doppel.ontology import SELF_ID
from doppel.store import Store

K = (5, 10)


def tfidf_index(store):
    """A character n-gram TF-IDF index over the same units: a second, fuzzier chunk baseline."""
    try:
        from sklearn.feature_extraction.text import TfidfVectorizer
    except ImportError:
        return None
    rows = store.db.execute("SELECT id, text FROM units WHERE author='self'").fetchall()
    vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 3), max_features=300000, sublinear_tf=True, dtype="float32")
    m = vec.fit_transform([r["text"][:2000] for r in rows])
    ids = [r["id"] for r in rows]

    def search(q, k):
        s = (m @ vec.transform([q]).T).toarray().ravel()
        top = s.argsort()[::-1][:k]
        return [{"id": "unit:" + ids[i], "kind": "unit", "units": [ids[i]], "score": float(s[i]),
                 "text": rows[i]["text"][:900]} for i in top if s[i] > 0]
    return search


def rank_of(items, node_id, units):
    for i, it in enumerate(items, 1):
        if node_id in it["id"] or (units & set(it["units"])):
            return i
    return None


def rrf(*lists, k=10):
    score, keep = {}, {}
    for lst in lists:
        for r, it in enumerate(lst):
            score[it["id"]] = score.get(it["id"], 0) + 1 / (60 + r)
            keep[it["id"]] = it
    return sorted(keep.values(), key=lambda it: -score[it["id"]])[:k]


def experiment_a(store, graph, items, tfidf):
    edges = {e["dst"]: e for e in graph.edges() if e["rel"] == "DECIDED"}
    methods = {
        "chunks, keyword (FTS)": lambda q, k: retrieve.lexical(store, q, k),
        "graph": lambda q, k: retrieve.graph_search(graph, q, k, seeds=k),
        "hybrid (graph + keyword)": lambda q, k: retrieve.hybrid(store, graph, q, k),
    }
    if tfidf:
        methods["chunks, TF-IDF n-grams"] = tfidf
        methods["hybrid (graph + TF-IDF)"] = lambda q, k: rrf(retrieve.graph_search(graph, q, k, seeds=k), tfidf(q, k), k=k)
    out = {}
    for name, fn in methods.items():
        hits = {k: 0 for k in K}; rr = 0.0; t0 = time.time()
        for it in items:
            res = fn(it["recall_question"], max(K))
            r = rank_of(res, it["id"], set(edges.get(it["id"], {}).get("evidence", [])))
            for k in K:
                hits[k] += bool(r and r <= k)
            rr += 1 / r if r else 0
        n = len(items)
        out[name] = {**{f"hit@{k}": round(hits[k] / n, 3) for k in K}, "MRR": round(rr / n, 3),
                     "ms/query": round(1000 * (time.time() - t0) / n, 1)}
    return out


def experiment_b(store, graph, tfidf, k=12):
    nodes = {n["id"]: n for n in graph.nodes()}
    by_proj = {}
    for e in graph.edges():
        if e["rel"] in ("USES", "FACES", "AIMS_FOR") and nodes.get(e["src"], {}).get("type") == "Project" and e["dst"] in nodes:
            by_proj.setdefault(e["src"], set()).add(nodes[e["dst"]]["name"])
    projects = [(p, names) for p, names in by_proj.items() if len(names) >= 4]
    methods = {"chunks, keyword (FTS)": lambda q: retrieve.lexical(store, q, k),
               "graph": lambda q: retrieve.graph_search(graph, q, k * 3, seeds=3),
               "hybrid (graph + keyword)": lambda q: retrieve.hybrid(store, graph, q, k * 2)}
    if tfidf:
        methods["chunks, TF-IDF n-grams"] = lambda q: tfidf(q, k)
    out = {}
    for name, fn in methods.items():
        cover = chars = 0.0
        for p, names in projects:
            q = f"{nodes[p]['name']}: which tools did it use, what problems came up, and what was it for?"
            text = retrieve.render(fn(q)).lower()
            cover += sum(1 for x in names if x.lower() in text) / len(names)
            chars += len(text)
        n = max(1, len(projects))
        out[name] = {"neighbours named": round(cover / n, 3), "context chars": int(chars / n),
                     "named per 1k chars": round((cover / n) / max(1, chars / n) * 1000, 3)}
    return {"projects": len(projects), "results": out}


def main():
    store, graph = Store(), open_graph()
    tfidf = tfidf_index(store)
    report = {"units": store.stats()["units"], "graph": {k: v for k, v in graph.counts().items() if k in ("nodes", "edges")}}
    if len(sys.argv) > 1:
        items = [x for x in json.load(open(sys.argv[1], encoding="utf-8")) if x.get("recall_question")]
        report["A_single_record"] = {"questions": len(items), "results": experiment_a(store, graph, items, tfidf)}
    report["B_connected_facts"] = experiment_b(store, graph, tfidf)
    print(json.dumps(report, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
