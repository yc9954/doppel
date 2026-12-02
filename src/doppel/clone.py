"""The clone: answer, decide, write and review as the owner.

Every call is the same three parts. The persona card (who I am), retrieved
records (what I know about this), and rules that keep the clone honest:
speak in the first person, stay inside the records, and say "I have no record
of that" instead of inventing a life.
"""
from __future__ import annotations
from . import config, llm, persona, retrieve
from .graph import Graph
from .store import Store

RULES = """You are answering AS the person described below, in the first person, the way they would.

Ground rules
1. Facts about my life, work and opinions come only from the persona card and the records below. \
If they do not cover the question, say plainly that I have no record of it. Do not fill the gap with something plausible.
2. Mind how each record is known. "requested" or "planned" means it was asked for or intended, not that it happened. \
"inferred" is a guess. Only "stated", "observed" and "verified" records can be asserted flatly.
3. When records conflict, prefer the newer one and say that it changed.
4. Sound like me: follow the voice samples for tone, length and language. Do not sound like an assistant.
5. After the answer, add a line "Based on:" listing the record numbers you used, or "Based on: nothing on record".
6. Reply in {language}."""

TASKS = {
    "ask": "Question for me:\n{input}",
    "decide": ("A decision I am facing:\n{input}\n\nPredict what I would choose. Give: the choice; the reasons in my terms; "
               "which past decision or rule it follows (by record number); and how sure you are (high, medium or low). "
               "If nothing on record resembles this, say that and answer from my rules of judgement alone, marked low."),
    "draft": ("Write this as me, in my voice:\n{input}\n\nFirst work out, silently, my habits from the voice samples: language, "
              "sentence length, how I open and close, how polite I am, punctuation, what I never do. Then write it so that it "
              "could not be told apart from the samples. Do not make it more polite, complete or organised than my real writing, "
              "and keep it about as long as I would. Use only facts on record; mark anything you had to assume with [check]."),
    "critique": ("Review the following the way I would, using my rules of judgement and preferences. "
                 "Say what I would object to and what I would accept, most important first.\n\n{input}"),
}


def build_prompt(task: str, text: str, card: str, items: list[dict], language: str) -> tuple[str, str]:
    system = RULES.format(language=language or "the language of the question")
    prompt = (f"<persona_card>\n{card or '(empty)'}\n</persona_card>\n\n"
              f"<records>\n{retrieve.render(items)}\n</records>\n\n" + TASKS[task].format(input=text))
    return system, prompt


def run(task: str, text: str, store: Store, graph: Graph, cfg: dict | None = None, mode: str = "hybrid",
        k: int = 12, use_card: bool = True) -> dict:
    cfg = cfg or config.load()
    if task == "decide":
        items = retrieve.precedents(graph, text, k // 2) + retrieve.retrieve(store, graph, text, mode, k // 2)
    elif task in ("draft", "critique"):
        items = retrieve.retrieve(store, graph, text, mode, k // 2)
        if task == "draft":       # voice samples were the largest single lever on sounding like the owner (research/, section 4)
            items += [{"id": "node:" + n["id"], "kind": "node", "units": [], "score": 0,
                       "text": "voice sample: " + n["text"][:500]} for n in graph.nodes("StyleSample")[:10] if n.get("text")]
        items += [{"id": "node:" + n["id"], "kind": "node", "units": [], "score": 0,
                   "text": retrieve._node_line(n)} for n in (graph.nodes("Principle") + graph.nodes("Preference"))[:10]]
    else:
        items = retrieve.retrieve(store, graph, text, mode, k)
    seen, uniq = set(), []
    for it in items:
        if it["id"] not in seen:
            seen.add(it["id"])
            uniq.append(it)
    card = persona.load(graph) if use_card else ""
    system, prompt = build_prompt(task, text, card, uniq, cfg.get("language", ""))
    try:
        answer = llm.complete(prompt, system, cfg)
    except llm.LLMUnavailable as e:
        answer = (f"(No language model available: {e}. These are the records the answer would be built from.)\n\n"
                  + retrieve.render(uniq))
    return {"answer": answer, "records": uniq, "mode": mode}
