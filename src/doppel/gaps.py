"""Where the picture of the person is thin, turned into questions to ask them.

A graph built from files knows what happened to be written down. This module
looks for what a complete picture would need and is missing, ranks the holes,
and asks. Answers go back in as evidence in the owner's own words.
"""
from __future__ import annotations
import math, time
from . import config
from .graph import Graph, make_edge
from .ontology import LIFE_DOMAINS, NODE_TYPES, SELF_ID
from .store import Store

SLOT_QUESTIONS = {
    ("Decision", "rationale"): ("You chose “{choice}”. Why? What else did you consider, and what tipped it?", 3.0),
    ("Decision", "situation"): ("What was the situation when you decided “{name}”?", 1.5),
    ("Claim", "verification"): ("“{name}”: how could someone else check this? (a link, a document, a person)", 2.5),
    ("Principle", "condition"): ("When does “{name}” apply, and when would you break it?", 2.0),
    ("Project", "period"): ("When did you work on {name}? (rough start and end)", 1.5),
    ("Project", "description"): ("In one or two sentences, what is {name}?", 2.0),
    ("Organization", "description"): ("What is {name}, in one sentence?", 1.0),
    ("Event", "date"): ("When was {name}?", 1.0),
    ("Goal", "status"): ("Where does “{name}” stand now: still wanted, reached, or dropped?", 1.5),
    ("Problem", "status"): ("Is “{name}” still open? If it was solved, how?", 1.5),
    ("Person", "description"): ("Who is {name} to you?", 2.0),
    ("Episode", "summary"): ("Tell the story of “{name}” in a few sentences: what happened, and what changed.", 1.5),
    ("Preference", "domain"): None, ("StyleSample", "register"): None, ("Episode", "period"): None,
}


# Asking for something or planning it leaves "did it happen?" open. A choice or a stated rule does not.
OUTCOME_RELS = {"WORKED_ON", "CREATED", "PARTICIPATED_IN", "USES", "RESULTED_IN", "LEARNED", "RELATES_TO"}


def find(graph: Graph, store: Store | None = None) -> list[dict]:
    nodes = {n["id"]: n for n in graph.nodes()}
    edges = graph.edges()
    out_e: dict[str, list[dict]] = {}
    in_e: dict[str, list[dict]] = {}
    for e in edges:
        out_e.setdefault(e["src"], []).append(e)
        in_e.setdefault(e["dst"], []).append(e)
    deg = lambda i: len(out_e.get(i, [])) + len(in_e.get(i, []))
    gaps: list[dict] = []

    def add(kind, target, question, weight, why, slot=None, rel=None):
        gaps.append({"kind": kind, "target": target, "question": question, "priority": round(weight, 2),
                     "why": why, "slot": slot, "rel": rel})

    # 1. whole areas of life with little or nothing
    for domain, types, seeds in LIFE_DOMAINS:
        n = sum(1 for x in nodes.values() if x["type"] in types and x["id"] != SELF_ID)
        if domain == "identity":
            d = nodes.get(SELF_ID, {}).get("description", "")
            n = 3 if d and d != "The owner of this graph." else 0
        if n == 0:
            for q in seeds:
                add("empty area", domain, q, 30, f"nothing recorded under {domain}")
        elif n < 3:
            add("thin area", domain, seeds[0], 20, f"only {n} item(s) under {domain}")

    for n in nodes.values():
        if n["id"] == SELF_ID:
            continue
        spec = NODE_TYPES.get(n["type"], {})
        importance = 1 + math.log1p(deg(n["id"]))
        fmt = {"name": n.get("name", ""), "choice": n.get("choice") or n.get("name", "")}
        # 2. relationships a node of this type should have
        for direction, rel, other, question, w in spec.get("expects", []):
            es = out_e.get(n["id"], []) if direction == "out" else in_e.get(n["id"], [])
            ok = any(e["rel"] == rel and (other is None or nodes.get(e["dst"] if direction == "out" else e["src"], {}).get("type") == other)
                     for e in es)
            if rel == "WORKED_ON" and n["type"] == "Project":   # the owner alone does not answer "who else"
                ok = any(e["rel"] == rel and e["src"] != SELF_ID for e in es)
            if not ok:
                add("missing link", n["id"], question.format(**fmt), w * importance, f"{n['type']} without {rel}", rel=rel)
        # 3. properties a node of this type should have
        for slot in spec.get("slots", []):
            if n.get(slot) or slot == "name":
                continue
            if (n["type"], slot) in SLOT_QUESTIONS:
                q = SLOT_QUESTIONS[(n["type"], slot)]
                if q is None:
                    continue
                add("missing detail", n["id"], q[0].format(**fmt), q[1] * importance, f"{n['type']} without {slot}", slot=slot)
            elif slot in ("statement", "choice", "text"):
                continue
            else:
                add("missing detail", n["id"], f"What is the {slot} of {n['type'].lower()} “{fmt['name']}”?", importance,
                    f"{n['type']} without {slot}", slot=slot)

    # 4. things asked for or planned, with no record of how they ended
    for e in out_e.get(SELF_ID, []):
        if e.get("modality") in ("requested", "planned") and e["dst"] in nodes and e["rel"] in OUTCOME_RELS:
            t = nodes[e["dst"]]
            add("outcome unknown", t["id"], f"You {'asked for' if e['modality'] == 'requested' else 'planned'} "
                f"“{t.get('name', '')}”. Did it happen? How did it turn out?", 2.5, f"{e['rel']} is only {e['modality']}", rel=e["rel"])
    # 5. records that disagree
    for e in edges:
        if e["rel"] == "CONTRADICTS" and e["src"] in nodes and e["dst"] in nodes:
            add("conflict", e["src"], f"Two records disagree: “{nodes[e['src']].get('name', '')}” and "
                f"“{nodes[e['dst']].get('name', '')}”. Which is true now, and what changed?", 8, "contradiction")
    # 6. claims resting on inference alone
    for e in out_e.get(SELF_ID, []):
        if e.get("modality") == "inferred" and not e.get("evidence") and e["dst"] in nodes:
            t = nodes[e["dst"]]
            add("unsupported", t["id"], f"Is this right: {e['rel'].replace('_', ' ').lower()} “{t.get('name', '')}”?", 1.5,
                "inferred with no evidence", rel=e["rel"])
    # 7. years with almost no text
    if store is not None:
        years: dict[str, int] = {}
        for ts, c in store.db.execute("SELECT substr(ts,1,4), count(*) FROM units WHERE author='self' AND ts GLOB '[12][0-9][0-9][0-9]*' GROUP BY 1"):
            years[ts] = c
        if years:
            top = max(years.values())
            lo, hi = int(min(years)), int(max(years))
            for y in range(lo, hi + 1):
                if years.get(str(y), 0) < top * 0.02:
                    add("quiet period", str(y), f"Almost nothing is on record from {y}. Where were you, what were you working on, "
                        f"and what mattered to you that year?", 5, f"{years.get(str(y), 0)} units in {y}")
    seen, uniq = set(), []
    for g in sorted(gaps, key=lambda g: -g["priority"]):
        key = (g["target"], g["question"])
        if key not in seen:
            seen.add(key)
            uniq.append(g)
    return uniq


def summary(gaps: list[dict]) -> dict:
    out: dict[str, int] = {}
    for g in gaps:
        out[g["kind"]] = out.get(g["kind"], 0) + 1
    return out


def plan(gaps: list[dict], limit: int = 20, per_target: int = 3) -> list[dict]:
    """Choose what to ask in one sitting.

    A raw ranking asks the same two questions about every project. Instead:
    questions about one thing are asked together, and each time a kind of
    question is picked, the next one of that kind counts for less.
    """
    bundles: dict[str, list[dict]] = {}
    for g in gaps:
        bundles.setdefault(str(g["target"]), [])
        if len(bundles[str(g["target"])]) < per_target:
            bundles[str(g["target"])].append(g)
    used: dict[str, int] = {}
    chosen = []
    pool = list(bundles.values())
    while pool and len(chosen) < limit:
        def worth(b):
            return max(g["priority"] / (1 + 1.5 * used.get(g["why"].split(" ")[0] + g["why"][-12:], 0)) for g in b)
        best = max(pool, key=worth)
        pool.remove(best)
        for g in best:
            k = g["why"].split(" ")[0] + g["why"][-12:]
            used[k] = used.get(k, 0) + 1
        chosen.append({"target": best[0]["target"], "kind": best[0]["kind"], "priority": max(g["priority"] for g in best),
                       "questions": [g["question"] for g in best], "gaps": best})
    return chosen


def to_markdown(gaps: list[dict], limit: int = 20) -> str:
    chosen = plan(gaps, limit)
    lines = ["# Questions that would complete the picture", "",
             f"{len(gaps)} gaps found: " + ", ".join(f"{v} {k}" for k, v in summary(gaps).items()) + ".",
             f"Asking about {len(chosen)} things first:", ""]
    for i, b in enumerate(chosen, 1):
        if len(b["questions"]) == 1:
            lines.append(f"{i}. {b['questions'][0]}")
        else:
            lines.append(f"{i}. " + b["questions"][0])
            lines += [f"   - {q}" for q in b["questions"][1:]]
    return "\n".join(lines)


def record_answer(store: Store, graph: Graph, gap: dict, answer: str, cfg: dict | None = None) -> str | None:
    """Keep the answer as evidence in the owner's words, and fill the slot it was asked for."""
    from . import extract
    from .redact import redact
    answer, _ = redact(answer.strip())
    if not answer:
        return None
    now = time.strftime("%Y-%m-%dT%H:%M:%S")
    store.add_source("interview", "interview", "interview", 0, 0, int(time.time()))
    uid = store.add_unit("interview", "interview", "self", now, gap["question"][:120], f"Q: {gap['question']}\nA: {answer}")
    node = graph.get(gap["target"]) if ":" in str(gap["target"]) else None
    if gap.get("target") == "identity":
        node, gap = graph.get(SELF_ID), dict(gap, slot="description")
    if node and gap.get("slot"):
        node[gap["slot"]] = answer
        graph.upsert_nodes([node], overwrite=True)
        graph.upsert_edges([make_edge(SELF_ID, "RELATES_TO", node["id"], "stated", [uid] if uid else [], answer, now, label="answered about")])
    store.commit()
    extract.structure(store, graph, cfg)
    return uid
