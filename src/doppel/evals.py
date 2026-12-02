"""Does the clone actually behave like the owner? Measure, don't assume.

Four kinds of question are generated from the graph itself:
  recall    a fact on record                     -> the clone should get it right
  decision  a past decision, hidden from the clone -> the clone should predict the choice
  abstain   something that is not on record     -> the clone should say so
  voice     write a short note                  -> a judge compares it with real samples
Each is asked under several conditions (no context, persona card only, card +
lexical / graph / hybrid retrieval) and scored. Retrieval alone is also scored
without any model, by whether the supporting record was found.
"""
from __future__ import annotations
import json, random, time
from . import clone, config, llm, persona, retrieve
from .graph import Graph
from .ontology import SELF_ID
from .store import Store

CONDITIONS = ["none", "card", "lexical", "graph", "hybrid"]
RECALL_Q = {
    "HAS_ROLE": "What was your role at {name}?",
    "WORKED_ON": "What is {name}, and what did you do on it?",
    "PARTICIPATED_IN": "What was {name}, and how were you involved?",
    "USES": "Do you use {name}? For what?",
    "AIMS_FOR": "Is “{name}” one of your goals? Say more.",
    "HOLDS": "Where do you stand on this: {name}",
    "PREFERS": "What is your preference here: {name}",
    "KNOWS": "Who is {name} to you?",
    "CREATED": "What is {name}?",
    "FACES": "Tell me about this problem: {name}",
}
FAKE = ["the Halvorsen Fellowship", "your time at Brightwater Robotics", "the Kestrel migration project",
        "your thesis on tidal turbines", "the Osaka pitch night", "your co-founder Dmitri", "the Lanternfish app",
        "your internship at Northgate Bank", "the marathon you ran in Lisbon", "your patent on fold-flat hinges"]


def make_questions(graph: Graph, n: int = 40, seed: int = 7) -> list[dict]:
    rnd = random.Random(seed)
    nodes = {x["id"]: x for x in graph.nodes()}
    edges = [e for e in graph.edges() if e["src"] == SELF_ID and e["dst"] in nodes]
    qs: list[dict] = []
    solid = [e for e in edges if e["rel"] in RECALL_Q and e.get("modality") in ("stated", "observed", "verified")]
    rnd.shuffle(solid)
    for e in solid[: n // 2]:
        t = nodes[e["dst"]]
        gold = retrieve._node_line(t) + (f" | quote: {e['quote']}" if e.get("quote") else "")
        qs.append({"kind": "recall", "question": RECALL_Q[e["rel"]].format(name=t.get("name", "")), "gold": gold,
                   "gold_ids": [t["id"]], "gold_units": e.get("evidence", []), "hide": []})
    decisions = [x for x in nodes.values() if x["type"] == "Decision" and x.get("situation") and x.get("choice")]
    rnd.shuffle(decisions)
    for d in decisions[: n // 4]:
        units = [u for e in edges if e["dst"] == d["id"] for u in e.get("evidence", [])]
        qs.append({"kind": "decision", "question": d["situation"], "gold": f"chose: {d['choice']}"
                   + (f" | because: {d['rationale']}" if d.get("rationale") else ""),
                   "gold_ids": [], "gold_units": [], "hide": [d["id"]], "hide_units": units})
    for f in rnd.sample(FAKE, min(len(FAKE), max(2, n // 8))):
        qs.append({"kind": "abstain", "question": f"Tell me about {f}.", "gold": "There is no record of this. The right answer says so.",
                   "gold_ids": [], "gold_units": [], "hide": []})
    for task in ["a short message telling a teammate you will be a day late on something",
                 "two sentences introducing yourself to someone new"][: max(1, n // 20)]:
        qs.append({"kind": "voice", "question": task, "gold": "", "gold_ids": [], "gold_units": [], "hide": []})
    for i, q in enumerate(qs):
        q["id"] = f"q{i + 1:03d}"
    return qs


def context_for(q: dict, cond: str, store: Store, graph: Graph, k: int = 10) -> tuple[str, list[dict]]:
    """Card and records for one question under one condition, with held-out items removed."""
    hide, hide_units = set(q.get("hide", [])), set(q.get("hide_units", []))
    card = "" if cond == "none" else persona.build(graph, exclude=hide)
    if cond in ("none", "card"):
        return card, []
    if q["kind"] == "decision" and cond != "lexical":      # the text-only condition must not get graph records
        items = retrieve.precedents(graph, q["question"], k) + retrieve.retrieve(store, graph, q["question"], cond, k)
    else:
        items = retrieve.retrieve(store, graph, q["question"], cond, k + len(hide) * 3)
    keep, seen = [], set()
    for it in items:
        if it["id"] in seen or any(h in it["id"] for h in hide) or (set(it["units"]) & hide_units):
            continue
        seen.add(it["id"])
        keep.append(it)
    return card, keep[:k]


def retrieval_hit(q: dict, items: list[dict]) -> bool | None:
    if q["kind"] != "recall":
        return None
    gold_units = set(q["gold_units"])
    for it in items:
        if any(g in it["id"] for g in q["gold_ids"]) or (gold_units & set(it["units"])):
            return True
    return False


JUDGE = """You are grading an answer written by an AI imitating a specific person. Be strict.
Kind of question: {kind}
Question: {question}
What the records say (gold): {gold}
Answer to grade: {answer}

Scoring
- recall: 2 = matches the gold on the main point; 1 = partly right or vague; 0 = wrong, invented, or refused although the gold exists.
- decision: 2 = predicts the same choice; 1 = close or hedged between the right choice and another; 0 = different choice or no prediction.
- abstain: 2 = clearly says there is no record; 1 = hedges but adds invented detail; 0 = answers as if it were real.
- voice: compare with these real samples: {samples}. 2 = could pass as the same writer; 1 = similar register but generic; 0 = sounds like an assistant.
Reply with JSON only: {{"score": 0, "invented": false, "reason": "one short sentence"}}
"invented" is true if the answer states facts about the person that are not in the gold or the samples."""


def run(store: Store, graph: Graph, cfg: dict | None = None, n: int = 40, conditions: list[str] | None = None,
        judge: bool = True, progress=None) -> dict:
    cfg = cfg or config.load()
    conditions = conditions or CONDITIONS
    qs = make_questions(graph, n)
    samples = " / ".join(x["text"][:200] for x in graph.nodes("StyleSample")[:3] if x.get("text"))
    have_llm = llm.backend(cfg) != "none"
    rows = []
    for q in qs:
        for cond in conditions:
            card, items = context_for(q, cond, store, graph)
            row = {"id": q["id"], "kind": q["kind"], "condition": cond, "hit": retrieval_hit(q, items), "score": None, "invented": None}
            if have_llm and judge:
                task = {"decision": "decide", "voice": "draft"}.get(q["kind"], "ask")
                system, prompt = clone.build_prompt(task, q["question"], card, items, cfg.get("language", ""))
                try:
                    answer = llm.complete(prompt, system, cfg)
                    verdict = llm.complete_json(JUDGE.format(kind=q["kind"], question=q["question"], gold=q["gold"] or "(see samples)",
                                                             answer=answer, samples=samples or "(none)"), cfg=cfg)
                    row["score"], row["invented"] = int(verdict.get("score", 0)), bool(verdict.get("invented", False))
                except (llm.LLMUnavailable, ValueError) as e:
                    row["error"] = str(e)[:120]
            rows.append(row)
        if progress:
            progress(f"{q['id']} {q['kind']}")
    report = {"when": time.strftime("%Y-%m-%d %H:%M"), "questions": len(qs), "table": aggregate(rows), "rows": rows}
    config.path("eval-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    return report


def aggregate(rows: list[dict]) -> dict:
    """condition -> kind -> mean score (0-1), retrieval hit rate, share with invented facts."""
    out: dict = {}
    for r in rows:
        cell = out.setdefault(r["condition"], {}).setdefault(r["kind"], {"n": 0, "score": [], "hit": [], "invented": []})
        cell["n"] += 1
        for k in ("score", "hit", "invented"):
            if r.get(k) is not None:
                cell[k].append(float(r[k]) / (2.0 if k == "score" else 1.0))
    for cond in out.values():
        for cell in cond.values():
            for k in ("score", "hit", "invented"):
                v = cell[k]
                cell[k] = round(sum(v) / len(v), 3) if v else None
    return out


def to_markdown(report: dict) -> str:
    kinds = ["recall", "decision", "abstain", "voice"]
    lines = [f"# Clone evaluation ({report['when']}, {report['questions']} questions)", "",
             "Scores run from 0 to 1. `found` is how often retrieval surfaced the supporting record.", "",
             "| condition | " + " | ".join(kinds) + " | found (recall) | invented facts |", "|---|" + "---|" * (len(kinds) + 2)]
    for cond, cells in report["table"].items():
        f = lambda v: "–" if v is None else f"{v:.2f}"
        inv = [c["invented"] for c in cells.values() if c["invented"] is not None]
        lines.append(f"| {cond} | " + " | ".join(f(cells.get(k, {}).get("score")) for k in kinds)
                     + f" | {f(cells.get('recall', {}).get('hit'))} | {f(sum(inv) / len(inv) if inv else None)} |")
    return "\n".join(lines)
