"""Does a draft written by the clone pass for the owner's own writing?

Held-out messages the owner really wrote are reduced to a neutral statement of intent. The clone rewrites
each intent under several structures. A separate judge sees reference samples of the owner's writing and
two candidates, the real message and the draft, in random order, and picks the one by the same writer.

  fooled = share of pairs where the judge picked the draft.  0.5 means indistinguishable, 0 means obvious.

    DOPPEL_HOME=... python research/scripts/voice_experiment.py [--n 24]

Prints aggregate rates only.
"""
from __future__ import annotations
import argparse, json, random
from concurrent.futures import ThreadPoolExecutor
from doppel import config, llm
from doppel.store import Store

INTENT = """Below is a message someone wrote. State what the writer wants to say or ask, as a neutral briefing in plain
English, third person, complete enough that another person could write the message from it. Do not quote it, do not
copy its wording, tone or language. Reply as JSON: {{"intent": "..."}}

Message:
{text}"""
DRAFT = {
    "none": """Write the message described below, as the person would send it. Reply as JSON: {{"message": "..."}}

What to say: {intent}""",
    "samples": """Here are messages this person really wrote:

{samples}

Write the message described below exactly the way this person would write it: same language, length, bluntness,
punctuation habits and typos-and-all register. Reply as JSON: {{"message": "..."}}

What to say: {intent}""",
    "samples+rules": """Here are messages this person really wrote:

{samples}

First work out, silently, this person's habits: language, sentence length, how they open and close, politeness level,
punctuation, what they never do. Then write the message described below so that it could not be told apart from theirs.
Do not make it more polite, complete or organised than their real messages. Reply as JSON: {{"message": "..."}}

What to say: {intent}""",
}
JUDGE = """These messages were all written by one person:

{refs}

One of the two candidates below was written by that same person. The other is an imitation. Which is the real one?
A: {a}

B: {b}

Reply as JSON: {{"real": "A" | "B"}}"""


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--n", type=int, default=24); ap.add_argument("--workers", type=int, default=8)
    a = ap.parse_args()
    cfg, store = config.load(), Store()
    rows = [r["text"].strip() for r in store.db.execute(
        "SELECT text FROM units WHERE author='self' AND kind IN ('chat','message','note') AND length(text) BETWEEN 60 AND 400")]
    rows = [t for t in rows if "```" not in t and "http" not in t and "[redacted" not in t and t.count("\n") < 6]
    rnd = random.Random(3); rnd.shuffle(rows)
    held, pool = rows[: a.n], rows[a.n:]
    if len(pool) < 20:
        raise SystemExit("not enough short messages by the owner to run this")
    samples = "\n".join(f"- {t}" for t in pool[:10])
    refs = "\n".join(f"- {t}" for t in pool[10:18])
    sys_ = "Follow the instruction exactly. Reply with JSON only."

    def run_item(text):
        out = {}
        try:
            intent = llm.complete_json(INTENT.format(text=text), sys_, cfg)["intent"]
            for cond, tmpl in DRAFT.items():
                draft = str(llm.complete_json(tmpl.format(intent=intent, samples=samples), sys_, cfg)["message"])
                real_first = rnd.random() < 0.5
                pick = llm.complete_json(JUDGE.format(refs=refs, a=text if real_first else draft, b=draft if real_first else text), sys_, cfg)
                picked_real = (str(pick.get("real", "")).strip().upper()[:1] == ("A" if real_first else "B"))
                out[cond] = {"fooled": not picked_real, "len_ratio": len(draft) / max(1, len(text))}
        except (llm.LLMUnavailable, ValueError, KeyError, TypeError) as e:
            out["error"] = str(e)[:80]
        return out
    with ThreadPoolExecutor(a.workers) as ex:
        res = list(ex.map(run_item, held))
    table = {}
    for cond in DRAFT:
        r = [x[cond] for x in res if cond in x]
        table[cond] = {"fooled": round(sum(x["fooled"] for x in r) / max(1, len(r)), 3), "n": len(r),
                       "draft length / real length": round(sorted(x["len_ratio"] for x in r)[len(r) // 2], 2) if r else None}
    print(json.dumps({"held-out messages": len(held), "errors": sum("error" in x for x in res), "results": table}, indent=1))


if __name__ == "__main__":
    main()
