"""Turn units of text into graph facts.

With a language model: the model reads a batch of the owner's own words and
returns nodes and relationships in the core ontology, each with a quote.
Without one: a set of sentence patterns finds decisions, preferences,
principles, goals and voice samples. Coarser, but the pipeline still runs.
"""
from __future__ import annotations
import re
from . import config, llm, ontology
from .graph import Graph, make_edge, make_node
from .ontology import SELF_ID
from .store import Store

SYSTEM = """You build a knowledge graph about ONE person, "the owner", from text they wrote. \
The graph will be used to answer as that person, so precision matters more than coverage.

{schema}

Rules
- Record only what the text supports. Every relationship needs a short verbatim quote and the id of the unit it came from.
- The owner is the node with key "self". Do not create another node for them.
- modality says how we know: "stated" when the owner says it outright; "requested" when they only ask for something \
(asking is not doing); "planned" for intentions; "hypothesized" for guesses; "inferred" when you derive it. \
Never mark a request, plan or target as a finished result.
- Decisions are the most valuable thing to capture, and in chat with an assistant they rarely look like "I decided". \
They look like instructions and corrections: "no, do X instead of Y", picking one of several options, rejecting a proposal, \
setting a limit, changing direction. Each of these is a Decision the owner made. Record it: `situation` (what was being worked on \
and what was at issue), `choice` (what they picked, in plain words), `alternatives` (what they rejected, if visible), \
`rationale` (only if the owner gives the reason; otherwise leave it empty). The DECIDED relationship is "stated": they did choose. \
Whether the thing was then built is a separate fact. Link each Decision to what it concerns with ABOUT.
- When a correction reveals a standing rule ("always...", "never...", "I keep telling you..."), also record the Principle or Preference.
- A line marked "context" is what the assistant had just said. Use it to understand the situation; never as evidence about the owner.
- Principle and Preference nodes: put the rule in `statement`, in the owner's words where possible, with the `condition` under which it applies.
- Keep 1-3 passages that show how the owner writes as StyleSample nodes (verbatim `text`, plus `register`: casual, work or public).
- Skip only true noise: pasted logs, shell output, greetings, "continue", "ok".
- Names: use the fullest name seen. Do not invent descriptions.

Reply with JSON only:
{{"nodes":[{{"key":"n1","type":"Project","name":"...","description":"...","props":{{}}}}],
 "edges":[{{"src":"self","rel":"WORKED_ON","dst":"n1","modality":"stated","quote":"...","unit":"<unit id>","props":{{}}}}]}}"""


def _batches(units, size: int = 9000):
    batch, n = [], 0
    for u in units:
        t = u["text"][:3000]
        if batch and n + len(t) > size:
            yield batch
            batch, n = [], 0
        batch.append(u)
        n += len(t)
    if batch:
        yield batch


def apply(graph: Graph, data: dict, valid_units: set[str] | None = None) -> tuple[int, int]:
    """Write one model reply into the graph. Returns (nodes, relationships) written."""
    keys: dict[str, str] = {"self": SELF_ID}
    nodes = []
    for n in data.get("nodes", []):
        name = str(n.get("name") or n.get("props", {}).get("statement") or n.get("props", {}).get("choice") or "").strip()
        if not name or not n.get("key"):
            continue
        core, _ = ontology.normalize_type(n.get("type", "Topic"))
        nid = graph.resolve(core, name)
        keys[n["key"]] = nid
        props = {k: v for k, v in (n.get("props") or {}).items() if k not in ("id", "type", "name")}
        nodes.append(make_node(n.get("type", "Topic"), name[:200], str(n.get("description") or ""), id=nid, **props))
    graph.upsert_nodes(nodes)
    edges = []
    for e in data.get("edges", []):
        s, d = keys.get(e.get("src")), keys.get(e.get("dst"))
        if not s or not d or s == d:
            continue
        unit = e.get("unit")
        ev = [unit] if unit and (valid_units is None or unit in valid_units) else []
        mod = e.get("modality") if e.get("modality") in ontology.MODALITIES else "inferred"
        edges.append(make_edge(s, e.get("rel", "RELATES_TO"), d, mod, ev, str(e.get("quote") or ""),
                               **{k: v for k, v in (e.get("props") or {}).items() if k not in ("id", "src", "dst", "rel")}))
    graph.upsert_edges(edges)
    return len(nodes), len(edges)


def extract_llm(store: Store, graph: Graph, cfg: dict, limit: int, progress=None) -> dict:
    """Model calls run several at a time; writing to the graph stays on this thread, in order."""
    from concurrent.futures import ThreadPoolExecutor
    system = SYSTEM.format(schema=ontology.describe())
    units = store.pending_units("self", limit)
    out = {"units": 0, "nodes": 0, "edges": 0, "failed_batches": 0}

    def call(batch):
        parts = []
        for u in batch:
            before = store.context_before(u)
            ctx = f"context (assistant, just before): {before}\n" if before else ""
            parts.append(f"[{u['id']}] ({u['kind']}, {u['ts'] or 'undated'})\n{ctx}{u['text'][:3000]}")
        body = "\n\n".join(parts)
        try:
            return batch, llm.complete_json("Units written by the owner:\n\n" + body, system, cfg), None
        except (llm.LLMUnavailable, ValueError) as err:
            return batch, None, err

    with ThreadPoolExecutor(max(1, int(cfg.get("workers", 4)))) as pool:
        for batch, data, err in pool.map(call, _batches(units)):
            if err is not None:
                out["failed_batches"] += 1
                if progress:
                    progress(f"batch failed: {err}")
                continue
            n, e = apply(graph, data, {u["id"] for u in batch})
            store.mark_extracted([u["id"] for u in batch])
            store.commit()
            out["units"] += len(batch); out["nodes"] += n; out["edges"] += e
            if progress:
                progress(f"{out['units']}/{len(units)} units -> {out['nodes']} nodes, {out['edges']} relationships")
    return out


# ------------------------------------------------------------ without a model
_SENT = re.compile(r"(?<=[.!?。])\s+|\n+")
PATTERNS = [
    ("Decision", "DECIDED", "stated", re.compile(
        r"\b(I|we)('ve| have)? (decided|chose|went with|picked|switched to|settled on|opted for)\b|하기로 (했|결정)|(으)?로 (하자|가자|정했)|선택했", re.I)),
    ("Preference", "PREFERS", "stated", re.compile(
        r"\bI (really |much |strongly )?(prefer|like|love|enjoy|hate|dislike|can't stand|would rather)\b|선호|좋아(해|하|함)|싫어|별로야", re.I)),
    ("Principle", "HOLDS", "stated", re.compile(
        r"\bI (always|never)\b|\b(rule of thumb|as a rule|my rule|on principle)\b|(항상|절대|무조건) .{0,30}(해야|하지|한다|안 )|원칙", re.I)),
    ("Goal", "AIMS_FOR", "planned", re.compile(
        r"\bI (want to|plan to|hope to|aim to|intend to|'d like to|am going to|'m going to)\b|my goal is|하고 싶|되고 싶|목표(는|가|로)", re.I)),
    ("Problem", "FACES", "stated", re.compile(
        r"\bI('m| am) (stuck|blocked|struggling)\b|\b(the|my) (problem|issue|hard part) is\b|문제는|막혔|막혀|고민(이|은|중)", re.I)),
]
TOOLS = ["Python", "TypeScript", "JavaScript", "Rust", "Go", "Java", "Kotlin", "Swift", "C++", "SQL", "React", "Next.js", "Vue",
         "Svelte", "Node.js", "FastAPI", "Django", "Flask", "PostgreSQL", "MySQL", "SQLite", "Neo4j", "MongoDB", "Redis", "Docker",
         "Kubernetes", "AWS", "GCP", "Azure", "Terraform", "PyTorch", "TensorFlow", "LangChain", "LangGraph", "Blender", "Figma",
         "Notion", "Slack", "Excel", "Photoshop", "Unity", "Three.js", "Git", "Linux", "Claude Code", "Codex", "Cursor", "MCP"]
_TOOL_RE = re.compile(r"(?<![\w.+#-])(" + "|".join(re.escape(t) for t in TOOLS) + r")(?![\w+#-])", re.I)
_TOOL_CANON = {t.lower(): t for t in TOOLS}


def extract_heuristic(store: Store, graph: Graph, cfg: dict, limit: int, progress=None) -> dict:
    units = store.pending_units("self", limit)
    nodes, edges, done = [], [], []
    tool_hits: dict[str, list[str]] = {}
    samples = []
    for u in units:
        text, uid = u["text"], u["id"]
        if u["kind"] == "interview" and "\nA: " in text:      # the question is ours, only the answer is theirs
            text = text.split("\nA: ", 1)[1]
        done.append(uid)
        if u["kind"] == "commit":
            m = re.match(r"\[(.+?)\] (.+)", text)
            if m:
                p = make_node("Project", m.group(1), "", id=graph.resolve("Project", m.group(1)))
                nodes.append(p)
                edges.append(make_edge(SELF_ID, "WORKED_ON", p["id"], "observed", [uid], m.group(2), u["ts"]))
            continue
        for sent in _SENT.split(text):
            sent = sent.strip()
            if not 12 <= len(sent) <= 400:
                continue
            for type_, rel, mod, pat in PATTERNS:
                if pat.search(sent):
                    key = "choice" if type_ == "Decision" else "statement"
                    n = make_node(type_, sent[:120], "", **{key: sent}, date=u["ts"][:10])
                    nodes.append(n)
                    edges.append(make_edge(SELF_ID, rel, n["id"], mod, [uid], sent, u["ts"]))
                    break
        for m in _TOOL_RE.finditer(text):
            tool_hits.setdefault(_TOOL_CANON[m.group(1).lower()], []).append(uid)
        if u["kind"] in ("chat", "message", "note", "interview") and 120 <= len(text) <= 700 and "```" not in text:
            samples.append(u)
    for tool, uids in tool_hits.items():
        if len(set(uids)) >= 2:  # one passing mention is not use
            n = make_node("Tool", tool)
            nodes.append(n)
            edges.append(make_edge(SELF_ID, "USES", n["id"], "observed", sorted(set(uids))[:20]))
    step = max(1, len(samples) // 24)
    for u in samples[::step][:24]:
        n = make_node("StyleSample", u["text"][:60], "", id=f"stylesample:{u['id']}", text=u["text"],
                      register="work" if u["kind"] == "chat" else "casual")
        nodes.append(n)
        edges.append(make_edge(SELF_ID, "WROTE", n["id"], "observed", [u["id"]], ts=u["ts"]))
    graph.upsert_nodes(nodes)
    graph.upsert_edges(edges)
    store.mark_extracted(done)
    store.commit()
    return {"units": len(done), "nodes": len(nodes), "edges": len(edges), "failed_batches": 0}


def structure(store: Store, graph: Graph, cfg: dict | None = None, limit: int = 100000, progress=None) -> dict:
    cfg = cfg or config.load()
    graph.ensure_self(cfg.get("owner_name", ""), cfg.get("owner_aliases", []))
    mode = llm.backend(cfg)
    if mode == "none":
        out = extract_heuristic(store, graph, cfg, limit, progress)
    else:
        out = extract_llm(store, graph, cfg, limit, progress)
    out["extractor"] = "patterns" if mode == "none" else mode
    return out
