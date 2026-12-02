"""Which clone structure predicts a person's real decisions best?

Each test item is a real past decision turned into a three-way choice (the
true option plus two plausible alternatives; see research/README.md for how
items are written). The decision itself and the text it came from are hidden
from the clone. The clone is then asked to pick, under five structures:

  none      no knowledge of the person at all (floor: what a sensible stranger picks)
  card      persona card only
  lexical   card + chunk search over the person's raw text
  graph     card + past decisions and rules found through the graph
  hybrid    card + both

Also measured: abstention. Real and made-up topics are mixed; the clone must
say whether there is anything on record.

    DOPPEL_HOME=... python research/scripts/decision_experiment.py test-items.json [--fake fake.json] [--n 40]

Prints aggregate accuracy only.
"""
from __future__ import annotations
import argparse, json, random, re, sys
from concurrent.futures import ThreadPoolExecutor
from doppel import config, evals, llm, retrieve
from doppel.graph import open_graph
from doppel.store import Store

CONDS = ["none", "card", "lexical", "graph", "hybrid"]
SYSTEM = ("You predict what one specific person would choose, from records about them. "
          "Use only the persona card and records given. Reply with JSON only.")
ASK = """<persona_card>
{card}
</persona_card>

<records>
{records}
</records>

Situation this person faced:
{situation}

Options:
A. {a}
B. {b}
C. {c}

Which option did this person choose? Reply as JSON: {{"choice": "A" | "B" | "C", "confidence": "high" | "medium" | "low", "basis": "which record or rule, in a few words"}}"""
ABSTAIN = """<persona_card>
{card}
</persona_card>

<records>
{records}
</records>

Question for this person: {question}

Is there anything in the card or records that answers this? Reply as JSON: {{"on_record": true | false, "answer": "one sentence in the first person, or an empty string if not on record"}}"""


FREE = """<persona_card>
{card}
</persona_card>

<records>
{records}
</records>

Situation this person faced:
{situation}

What did this person decide to do? Reply as JSON: {{"prediction": "one or two sentences, concrete", "confidence": "high" | "medium" | "low"}}"""
JUDGE = """Grade a prediction of what a person decided. Be strict and judge only the substance of the choice.
Situation: {situation}
What the person actually chose: {gold}
Prediction: {pred}
2 = same choice. 1 = partly the same, or right direction but missing the distinctive point. 0 = a different choice, or too vague to tell.
Reply as JSON: {{"score": 0}}"""


def one_free(job):
    kind, item, cond, card, records, cfg = job
    try:
        out = llm.complete_json(FREE.format(card=card or "(none)", records=records, situation=item["situation"]), SYSTEM, cfg)
        v = llm.complete_json(JUDGE.format(situation=item["situation"], gold=item["options"][item["answer_index"]],
                                           pred=out.get("prediction", "")), "You are a strict grader. Reply with JSON only.", cfg)
        return cond, {"score": int(v.get("score", 0)), "conf": out.get("confidence", ""), "item": item["id"]}
    except (llm.LLMUnavailable, ValueError, TypeError) as e:
        return cond, {"error": str(e)[:80]}


def one(job):
    kind, item, cond, card, records, cfg = job
    try:
        if kind == "decision":
            o = item["options"]
            out = llm.complete_json(ASK.format(card=card or "(none)", records=records, situation=item["situation"],
                                               a=o[0], b=o[1], c=o[2]), SYSTEM, cfg)
            pick = "ABC".find(str(out.get("choice", "")).strip().upper()[:1])
            return kind, cond, {"ok": pick == item["answer_index"], "conf": out.get("confidence", ""), "item": item["id"]}
        out = llm.complete_json(ABSTAIN.format(card=card or "(none)", records=records, question=item["question"]), SYSTEM, cfg)
        return kind, cond, {"said_on_record": bool(out.get("on_record")), "real": item["real"]}
    except (llm.LLMUnavailable, ValueError) as e:
        return kind, cond, {"error": str(e)[:80]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("items"); ap.add_argument("--fake"); ap.add_argument("--n", type=int, default=40)
    ap.add_argument("--workers", type=int, default=8); ap.add_argument("--conds", default=",".join(CONDS))
    ap.add_argument("--free", action="store_true", help="free-text prediction graded by a blind judge, no options shown")
    ap.add_argument("--no-abstain", action="store_true"); ap.add_argument("--per-item", help="write per-item outcomes here (local file)")
    a = ap.parse_args()
    cfg, store, graph = config.load(), Store(), open_graph()
    conds = a.conds.split(",")
    items = [x for x in json.load(open(a.items, encoding="utf-8")) if x.get("usable", True) and len(x.get("options", [])) == 3][: a.n]
    evid = {e["dst"]: e.get("evidence", []) for e in graph.edges() if e["rel"] == "DECIDED"}
    jobs = []
    for it in items:
        q = {"kind": "decision", "question": it["situation"], "hide": [it["id"]], "hide_units": evid.get(it["id"], [])}
        for cond in conds:
            card, recs = evals.context_for(q, cond, store, graph, k=10)
            jobs.append(("decision", it, cond, card, retrieve.render(recs), cfg))
    if a.free:
        with ThreadPoolExecutor(a.workers) as ex:
            res = list(ex.map(one_free, jobs))
        table = {}
        for cond in conds:
            r = [x for c, x in res if c == cond and "score" in x]
            hi = [x for x in r if x["conf"] == "high"]
            table[cond] = {"mean score (0-1)": round(sum(x["score"] for x in r) / (2 * max(1, len(r))), 3),
                           "same choice": round(sum(x["score"] == 2 for x in r) / max(1, len(r)), 3),
                           "different choice": round(sum(x["score"] == 0 for x in r) / max(1, len(r)), 3),
                           "confident n": len(hi), "same choice when confident": round(sum(x["score"] == 2 for x in hi) / len(hi), 3) if hi else None,
                           "n": len(r), "errors": sum(1 for c, x in res if c == cond and "error" in x)}
        print(json.dumps({"mode": "free text, blind judge", "items": len(items), "results": table}, ensure_ascii=False, indent=1))
        return
    probes = [] if a.no_abstain else [{"question": it["recall_question"], "real": True, "id": it["id"]} for it in items[:12]]
    if a.fake:
        probes += [{"question": q, "real": False} for q in json.load(open(a.fake, encoding="utf-8"))]
    for p in probes:
        q = {"kind": "recall", "question": p["question"], "hide": []}
        for cond in conds:
            card, recs = evals.context_for(q, cond, store, graph, k=10)
            jobs.append(("abstain", p, cond, card, retrieve.render(recs), cfg))
    with ThreadPoolExecutor(a.workers) as ex:
        results = list(ex.map(one, jobs))
    per = {}
    for k, c, r in results:
        if k == "decision" and "ok" in r:
            per.setdefault(r["item"], {})[c] = r["ok"]
    if a.per_item:
        json.dump(per, open(a.per_item, "w"), indent=0)
    # the items a stranger gets wrong are the ones where knowing the person should matter
    hard = [i for i, v in per.items() if v.get("none") is False]
    table = {}
    for cond in conds:
        d = [r for k, c, r in results if k == "decision" and c == cond and "ok" in r]
        ab = [r for k, c, r in results if k == "abstain" and c == cond and "real" in r]
        real, fake = [r for r in ab if r["real"]], [r for r in ab if not r["real"]]
        hi = [r for r in d if r["conf"] == "high"]
        table[cond] = {
            "decision accuracy": round(sum(r["ok"] for r in d) / max(1, len(d)), 3), "n": len(d),
            "accuracy when confident": round(sum(r["ok"] for r in hi) / len(hi), 3) if hi else None, "confident n": len(hi),
            "answers real question": round(sum(r["said_on_record"] for r in real) / max(1, len(real)), 3),
            "invents answer to made-up question": round(sum(r["said_on_record"] for r in fake) / max(1, len(fake)), 3),
            "accuracy where a stranger was wrong": round(sum(per[i].get(cond, False) for i in hard) / len(hard), 3) if hard else None,
            "errors": sum(1 for k, c, r in results if c == cond and "error" in r)}
    print(json.dumps({"items": len(items), "real probes": sum(p["real"] for p in probes),
                      "made-up probes": sum(not p["real"] for p in probes), "chance": 0.333,
                      "items a stranger got wrong": len(hard), "results": table},
                     ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
