"""The persona card: a short standing description of the owner, built from the graph.

It is what the clone always knows, before any retrieval. Kept short on
purpose: stable traits and rules go here; facts are looked up when needed.
"""
from __future__ import annotations
from . import config
from .graph import Graph
from .ontology import LIFE_DOMAINS, MODALITY_WEIGHT, SELF_ID

SOLID = {"verified", "stated", "observed"}


def build(graph: Graph, max_chars: int = 7000, exclude: set[str] | None = None) -> str:
    me = graph.get(SELF_ID) or {"name": "the owner"}
    nodes = {n["id"]: n for n in graph.nodes() if not exclude or n["id"] not in exclude}
    edges = graph.edges()
    degree: dict[str, int] = {}
    for e in edges:
        degree[e["src"]] = degree.get(e["src"], 0) + 1
        degree[e["dst"]] = degree.get(e["dst"], 0) + 1
    mine = [e for e in edges if e["src"] == SELF_ID]

    def linked(rel: str, solid_only: bool = False):
        es = [e for e in mine if e["rel"] == rel and e["dst"] in nodes and (not solid_only or e.get("modality") in SOLID)]
        es.sort(key=lambda e: (-MODALITY_WEIGHT.get(e.get("modality", "inferred"), 0), -len(e.get("evidence", [])), -degree.get(e["dst"], 0)))
        return [(e, nodes[e["dst"]]) for e in es]

    out = [f"# Persona card: {me.get('name', 'the owner')}", ""]
    if me.get("description") and me["description"] != "The owner of this graph.":
        out += [me["description"], ""]

    def section(title: str, lines: list[str], cap: int):
        lines = [l for l in lines if l][:cap]
        if lines:
            out.extend([f"## {title}"] + [f"- {l}" for l in lines] + [""])

    section("Roles", [f"{e.get('title', 'member')} at {n['name']}" + (f" ({e.get('from', '')}–{e.get('to', '')})" if e.get("from") else "")
                      for e, n in linked("HAS_ROLE") + linked("MEMBER_OF")], 8)
    section("Projects", [f"{n['name']}: {n.get('description', '')[:160]}" + (f" (role: {e['role']})" if e.get("role") else "")
                         for e, n in linked("WORKED_ON")], 10)
    section("Goals", [f"{n.get('statement') or n['name']} [{e.get('modality')}]" for e, n in linked("AIMS_FOR")], 6)
    section("Rules of judgement", [(n.get("statement") or n["name"]) + (f" (when: {n['condition']})" if n.get("condition") else "")
                                   for e, n in linked("HOLDS")], 12)
    section("Preferences", [n.get("statement") or n["name"] for e, n in linked("PREFERS")], 12)
    dec = sorted(linked("DECIDED"), key=lambda x: str(x[1].get("date", "")), reverse=True)
    section("How past decisions went", [
        f"{(n.get('situation') or n['name'])[:140]} → chose: {(n.get('choice') or n['name'])[:120]}"
        + (f" (because: {n['rationale'][:140]})" if n.get("rationale") else " (reason not recorded)") for e, n in dec], 10)
    section("Works with", [n["name"] for e, n in linked("USES")], 20)
    voice = [n for e, n in linked("WROTE") if n.get("text")]
    if voice:
        out.append("## Voice (verbatim samples)")
        for n in voice[:4]:
            out.append(f"> {n['text'][:420].strip()}")
            out.append("")
    covered = {n["type"] for n in nodes.values() if n["id"] != SELF_ID}
    empty = [d for d, types, _ in LIFE_DOMAINS if d not in ("identity", "people") and not (set(types) & covered)]
    if sum(1 for n in nodes.values() if n["type"] == "Person") < 2:
        empty.insert(0, "people")
    if empty:
        out += ["## Not on record", "Nothing is recorded yet about: " + ", ".join(empty) + ". Say so rather than guess.", ""]
    return "\n".join(out)[:max_chars]


def save(graph: Graph) -> str:
    card = build(graph)
    p = config.path("persona.md")
    p.write_text(card, encoding="utf-8")
    p.chmod(0o600)
    return card


def load(graph: Graph | None = None) -> str:
    p = config.path("persona.md")
    if p.exists():
        return p.read_text(encoding="utf-8")
    return save(graph) if graph else ""
