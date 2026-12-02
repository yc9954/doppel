"""Finding what is relevant to a question.

lexical   search the raw text units (the usual chunk-retrieval approach)
graph     find matching nodes, then walk their relationships
hybrid    both, merged by reciprocal rank
The comparison between these, and why hybrid is the default, is in research/.
"""
from __future__ import annotations
from .graph import Graph
from .ontology import MODALITY_WEIGHT, SELF_ID
from .store import Store


def lexical(store: Store, query: str, k: int = 8, author: str | None = "self") -> list[dict]:
    out = []
    for r in store.search(query, k, author):
        out.append({"id": "unit:" + r["id"], "kind": "unit", "units": [r["id"]], "score": -r["score"],
                    "text": f"[{r['kind']}, {r['ts'][:10] or 'undated'}] {r['text'][:900]}"})
    return out


def _node_line(n: dict) -> str:
    extra = []
    for k in ("statement", "situation", "choice", "alternatives", "rationale", "condition", "summary", "period", "date",
              "status", "verification", "text"):
        if n.get(k):
            v = n[k] if isinstance(n[k], str) else ", ".join(map(str, n[k]))
            extra.append(f"{k}: {v[:300]}")
    desc = n.get("description", "")
    head = f"{n['type']} “{n.get('name', '')}”" + (f" — {desc[:300]}" if desc else "")
    return head + (" | " + " | ".join(extra) if extra else "")


def _fact_line(e: dict, names: dict[str, str]) -> str:
    props = {k: v for k, v in e.items() if k in ("title", "role", "from", "to", "label") and v}
    p = (" " + str(props)) if props else ""
    q = f' — “{e["quote"][:240]}”' if e.get("quote") else ""
    return f"{names.get(e['src'], e['src'])} -[{e['rel']}{p}]-> {names.get(e['dst'], e['dst'])} ({e.get('modality', 'inferred')}){q}"


def graph_search(graph: Graph, query: str, k: int = 12, seeds: int = 6, types: list[str] | None = None) -> list[dict]:
    """Find nodes that match, then walk outward.

    Seeds come from three signals: the text match; a boost when the node's own name is written in the
    query; and hubs, nodes that several matches point at (ask about a project in other words and its
    decisions match first, so the project they share is pulled in and its other facts come with it).
    """
    ql = query.lower()
    hits = []
    for n, s in graph.search(query, seeds * 4):
        if not n or (types and n["type"] not in types):
            continue
        name = (n.get("name") or "").lower()
        hits.append((n, s * (2.0 if len(name) >= 3 and name in ql else 1.0)))
    hits.sort(key=lambda x: -x[1])
    if not hits:
        return []
    top = hits[0][1] or 1.0
    seed_score = {n["id"]: s / top for n, s in hits[:seeds]}
    seed_node = {n["id"]: n for n, _ in hits[:seeds]}
    if not types:
        votes: dict[str, float] = {}
        for e in graph.edges_of([n["id"] for n, _ in hits]):
            score = {n["id"]: s / top for n, s in hits}
            for a, c in ((e["src"], e["dst"]), (e["dst"], e["src"])):
                if a in score and c != SELF_ID and c not in seed_score:
                    votes[c] = votes.get(c, 0) + score[a]
        for hub, v in sorted(votes.items(), key=lambda x: -x[1])[:2]:
            if v >= 1.2:                      # more than one decent match points here
                n = graph.get(hub)
                if n:
                    seed_score[hub] = min(1.0, v / 3)
                    seed_node[hub] = n
    out, seen = [], set()
    direct = {n["id"] for n, _ in hits[:seeds]}
    for i, n in seed_node.items():            # direct matches first; hubs rank just below them, above loose facts
        out.append({"id": "node:" + i, "kind": "node", "units": [], "score": (1.0 + seed_score[i]) if i in direct else 1.0,
                    "text": _node_line(n)})
    edges = graph.edges_of(list(seed_score))
    names = {}
    for i in {x for e in edges for x in (e["src"], e["dst"])}:
        n = seed_node.get(i) or graph.get(i)
        names[i] = "me" if i == SELF_ID else (f"{n['type']} “{n.get('name', '')}”" if n else i)
    for e in edges:
        if e["id"] in seen:
            continue
        seen.add(e["id"])
        base = max(seed_score.get(e["src"], 0), seed_score.get(e["dst"], 0))
        score = base * MODALITY_WEIGHT.get(e.get("modality", "inferred"), 0.35) * (1.15 if e.get("evidence") else 1.0)
        out.append({"id": "fact:" + e["id"], "kind": "fact", "units": list(e.get("evidence", [])), "score": score,
                    "text": _fact_line(e, names)})
    out.sort(key=lambda x: -x["score"])
    return out[:k]


def hybrid(store: Store, graph: Graph, query: str, k: int = 12) -> list[dict]:
    """Graph first, raw text second.

    Graph results keep their order and take about two thirds of the room; the rest goes to text units
    that no retrieved fact already cites. Merging the two rankings as equals (rank fusion) was tried and
    was worse than the graph alone, because weak text matches pushed good facts out. See research/.
    """
    a, b = graph_search(graph, query, k), lexical(store, query, k)
    room = k - max(2, k // 3) if b else k
    out = a[:room]
    covered = {u for it in out for u in it["units"]}
    out += [it for it in b if it["units"][0] not in covered][: k - len(out)]
    if len(out) < k:
        out += a[room: room + k - len(out)]
    return out


def precedents(graph: Graph, situation: str, k: int = 6) -> list[dict]:
    """Past decisions that look like this situation, plus the principles the owner holds."""
    return graph_search(graph, situation, k, seeds=k, types=["Decision", "Principle", "Preference"])


def retrieve(store: Store, graph: Graph, query: str, mode: str = "hybrid", k: int = 12) -> list[dict]:
    if mode == "lexical":
        return lexical(store, query, k)
    if mode == "graph":
        return graph_search(graph, query, k)
    if mode == "none":
        return []
    return hybrid(store, graph, query, k)


def render(items: list[dict]) -> str:
    return "\n".join(f"[{i + 1}] {it['text']}" for i, it in enumerate(items)) or "(nothing found)"
