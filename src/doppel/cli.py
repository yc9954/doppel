"""doppel: build a clone of yourself from your own files.

  doppel init        say who you are and where your files are
  doppel build       scan -> collect -> structure -> persona card, in one go
  doppel ask "..."   ask the clone
"""
from __future__ import annotations
import argparse, json, secrets, shutil, subprocess, sys
from pathlib import Path
from . import __version__, config


def _say(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def _open():
    from .graph import open_graph
    from .store import Store
    return Store(), open_graph()


def cmd_init(a):
    cfg = config.load()
    ask = (lambda q, d: (input(f"{q} [{d}]: ").strip() or d)) if sys.stdin.isatty() and not a.yes else (lambda q, d: d)
    cfg["owner_name"] = a.name or ask("Your name", cfg["owner_name"] or "")
    al = a.alias or [x.strip() for x in ask("Other names, handles, e-mails that mean you (comma separated)",
                                             ",".join(cfg["owner_aliases"])).split(",") if x.strip()]
    cfg["owner_aliases"] = al
    roots = a.root or [x.strip() for x in ask("Folders to read (comma separated)", ",".join(cfg["roots"])).split(",") if x.strip()]
    cfg["roots"] = roots
    cfg["backend"] = a.backend or ask("Where to keep the graph: relate (a local file, recommended), neo4j (your server) or sqlite", cfg["backend"])
    config.save(cfg)
    print(f"Saved {config.path('config.json')}")
    if cfg["backend"] == "neo4j":
        cmd_neo4j(argparse.Namespace(docker=False, password=None))
    print("Next: doppel build")


def cmd_neo4j(a):
    """Check the Neo4j connection, or start a local one in Docker."""
    cfg = config.load()
    pw = config.path("neo4j-password")
    if a.password:
        pw.write_text(a.password, encoding="utf-8")
        pw.chmod(0o600)
    if a.docker:
        if not shutil.which("docker"):
            sys.exit("Docker is not installed. Install Neo4j another way (e.g. `brew install neo4j`) or use `--backend sqlite`.")
        if not pw.exists():
            pw.write_text(secrets.token_urlsafe(18), encoding="utf-8")
            pw.chmod(0o600)
        data = config.path("neo4j-data")
        data.mkdir(exist_ok=True)
        cmd = ["docker", "run", "-d", "--name", "doppel-neo4j", "--restart", "unless-stopped",
               "-p", "127.0.0.1:7474:7474", "-p", "127.0.0.1:7687:7687", "-v", f"{data}:/data",
               "-e", f"NEO4J_AUTH=neo4j/{pw.read_text().strip()}", "neo4j:5"]
        r = subprocess.run(cmd, capture_output=True, text=True)
        print("Started Neo4j in Docker (localhost only)." if r.returncode == 0 else f"Docker said: {r.stderr.strip()[:300]}")
        print("Give it about 20 seconds, then run `doppel neo4j` to check.")
        return
    try:
        from .graph import Neo4jGraph
        g = Neo4jGraph(cfg)
        print(f"Neo4j is reachable at {cfg['neo4j_http']}. Doppel nodes: {g.run('MATCH (n:Doppel) RETURN count(n)')[0][0]}")
    except Exception as e:
        print(f"Neo4j is not ready: {e}\n"
              f"  Start one:        doppel neo4j --docker\n"
              f"  Or use your own:  doppel neo4j --password <its password>\n"
              f"  Or skip Neo4j:    doppel init --backend relate --yes   (a local RelateDB file, no server)")


def cmd_serve(a):
    """Open the graph file to other tools: MCP for agents, Bolt and HTTP for graph browsers and drivers."""
    import os
    if config.load().get("backend") != "relate":
        sys.exit("`doppel serve` is for the RelateDB backend. A Neo4j server is already reachable by its own address.")
    if not shutil.which("relate"):
        sys.exit("The `relate` command is not installed. See https://relatedb.ai (curl -sSfL https://relatedb.ai/install.sh | bash).")
    cmd = ["relate", "serve", "--database", str(config.path("graph.rl")), "--mcp", str(a.mcp), "--bolt", str(a.bolt), "--http", str(a.http)]
    if a.read_only:
        cmd.append("--read-only")
    print(" ".join(cmd) + "\n(While this runs, other doppel commands cannot write to the graph. "
          f"Credential: {config.path('graph.rl')}.auth-token, as user:token.)")
    os.execvp(cmd[0], cmd)


def cmd_mcp(a):
    """Speak MCP over stdio: the clone's records as tools for any agent. No model call, no extra install."""
    from . import mcp
    mcp.serve()


def cmd_scan(a):
    from . import scan
    m = scan.scan(roots=a.root or None)
    print(json.dumps(m["summary"], indent=1))
    print(f"{len(m['files'])} files, {len(m['git_repos'])} git repositories. List: {config.path('manifest.json')}")


def cmd_collect(a):
    from . import collect
    from .store import Store
    c = collect.collect(progress=_say)
    print(json.dumps(c, indent=1))
    print(json.dumps(Store().stats(), indent=1, ensure_ascii=False))


def cmd_structure(a):
    from . import extract, persona
    store, graph = _open()
    out = extract.structure(store, graph, limit=a.limit, progress=_say)
    persona.save(graph)
    out["evidence_in_graph_db"] = graph.load_evidence(store)
    print(json.dumps(out, indent=1))
    print(json.dumps(graph.counts(), indent=1))


def cmd_load(a):
    store, graph = _open()
    print(json.dumps(graph.load_evidence(store), indent=1))


def cmd_build(a):
    cmd_scan(argparse.Namespace(root=a.root))
    cmd_collect(a)
    cmd_structure(argparse.Namespace(limit=a.limit))
    print("\nBuilt. Try: doppel ask \"what are you working on?\"   and   doppel gaps")


def _clone(task):
    def f(a):
        from . import clone
        store, graph = _open()
        text = " ".join(a.text) if a.text else sys.stdin.read()
        out = clone.run(task, text, store, graph, mode=a.mode)
        print(out["answer"])
        if a.records:
            from . import retrieve
            print("\n--- records ---\n" + retrieve.render(out["records"]))
    return f


def cmd_context(a):
    """Persona card plus the records for a question, with no model call. For agents that do the talking themselves."""
    from . import persona, retrieve
    store, graph = _open()
    q = " ".join(a.text)
    items = retrieve.precedents(graph, q, 6) + retrieve.retrieve(store, graph, q, a.mode, a.k) if a.decision \
        else retrieve.retrieve(store, graph, q, a.mode, a.k)
    if not a.no_card:
        print(persona.load(graph) + "\n")
    print("## Records\n" + retrieve.render(items))


def cmd_units(a):
    """Print units not yet turned into facts, for an agent that does the structuring itself."""
    from .store import Store
    for u in Store().pending_units("self", a.limit):
        print(f"[{u['id']}] ({u['kind']}, {u['ts'] or 'undated'})\n{u['text'][:3000]}\n")


def cmd_apply(a):
    """Read {"nodes": [...], "edges": [...]} from stdin (see `doppel schema`) and write it into the graph."""
    from . import extract, persona
    store, graph = _open()
    cfg = config.load()
    graph.ensure_self(cfg.get("owner_name", ""), cfg.get("owner_aliases", []))
    data = json.loads(sys.stdin.read())
    n, e = extract.apply(graph, data)
    done = sorted({x.get("unit") for x in data.get("edges", []) if x.get("unit")} | set(data.get("done_units", [])))
    store.mark_extracted(done); store.commit()
    persona.save(graph)
    print(json.dumps({"nodes": n, "edges": e, "units_marked_done": len(done)}))


def cmd_schema(a):
    from . import extract, ontology
    print(extract.SYSTEM.format(schema=ontology.describe()))


def cmd_persona(a):
    from . import persona
    _, graph = _open()
    print(persona.save(graph))


def cmd_gaps(a):
    from . import gaps
    store, graph = _open()
    g = gaps.find(graph, store)
    if a.json:
        print(json.dumps(g[: a.limit], ensure_ascii=False, indent=1))
    else:
        print(gaps.to_markdown(g, a.limit))


def cmd_interview(a):
    from . import gaps, persona
    store, graph = _open()
    g = [x for b in gaps.plan(gaps.find(graph, store), a.limit) for x in b["gaps"]]
    print(f"{len(g)} questions. Enter to skip one, 'q' to stop.\n")
    n = 0
    for i, gap in enumerate(g, 1):
        try:
            ans = input(f"[{i}/{len(g)}] {gap['question']}\n> ").strip()
        except EOFError:
            break
        if ans.lower() == "q":
            break
        if ans:
            gaps.record_answer(store, graph, gap, ans)
            n += 1
    persona.save(graph)
    print(f"\nRecorded {n} answers. {len(gaps.find(graph, store))} gaps remain.")


def cmd_answer(a):
    """Record one answer without the interactive loop (used by agents)."""
    from . import gaps, persona
    store, graph = _open()
    gap = {"question": a.question, "target": a.target or "", "slot": a.slot}
    gaps.record_answer(store, graph, gap, a.answer)
    persona.save(graph)
    print("recorded")


def cmd_eval(a):
    from . import evals
    store, graph = _open()
    r = evals.run(store, graph, n=a.n, conditions=a.conditions.split(",") if a.conditions else None,
                  judge=not a.retrieval_only, progress=_say)
    print(evals.to_markdown(r))
    print(f"\nDetails: {config.path('eval-report.json')}")


def cmd_status(a):
    from . import llm
    cfg = config.load()
    print(f"doppel {__version__}  home: {config.home()}")
    print(f"owner: {cfg['owner_name'] or '(not set: run doppel init)'}  backend: {cfg['backend']}  model access: {llm.backend(cfg)}")
    try:
        store, graph = _open()
        print("evidence:", json.dumps(store.stats(), ensure_ascii=False))
        print("graph:", json.dumps(graph.counts(), ensure_ascii=False))
    except Exception as e:
        print(f"not built yet or graph unreachable: {e}")


def cmd_forget(a):
    """Delete everything doppel has stored about you."""
    if not a.yes and input(f"Delete the graph and everything under {config.home()}? [y/N] ").lower() != "y":
        return
    try:
        from .graph import open_graph
        open_graph().clear()
    except Exception as e:
        _say(f"graph not cleared: {e}")
    for name in ("graph.rl", "evidence.sqlite", "graph.sqlite", "manifest.json", "persona.md", "eval-report.json"):
        p = config.path(name)
        if p.exists():
            p.unlink()
    print("Forgotten.")


def main(argv=None):
    p = argparse.ArgumentParser(prog="doppel", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("init", help="say who you are and where your files are")
    s.add_argument("--name"); s.add_argument("--alias", action="append"); s.add_argument("--root", action="append")
    s.add_argument("--backend", choices=["relate", "neo4j", "sqlite"]); s.add_argument("--yes", action="store_true")
    s.set_defaults(f=cmd_init)
    s = sub.add_parser("neo4j", help="check Neo4j, or start one in Docker")
    s.add_argument("--docker", action="store_true"); s.add_argument("--password"); s.set_defaults(f=cmd_neo4j)
    s = sub.add_parser("serve", help="serve the graph over MCP, Bolt and HTTP (needs the relate CLI)")
    s.add_argument("--mcp", type=int, default=7475); s.add_argument("--bolt", type=int, default=7688)
    s.add_argument("--http", type=int, default=7476); s.add_argument("--read-only", action="store_true"); s.set_defaults(f=cmd_serve)
    s = sub.add_parser("mcp", help="MCP server over stdio: records, persona and gaps as tools for agents"); s.set_defaults(f=cmd_mcp)
    s = sub.add_parser("scan", help="list the files worth reading"); s.add_argument("--root", action="append"); s.set_defaults(f=cmd_scan)
    s = sub.add_parser("collect", help="read the files into units of text, secrets removed"); s.set_defaults(f=cmd_collect)
    s = sub.add_parser("structure", help="turn text into the person graph"); s.add_argument("--limit", type=int, default=100000)
    s.set_defaults(f=cmd_structure)
    s = sub.add_parser("load", help="(re)load source text and evidence links into the graph database")
    s.set_defaults(f=cmd_load)
    s = sub.add_parser("build", help="scan, collect and structure in one go")
    s.add_argument("--root", action="append"); s.add_argument("--limit", type=int, default=100000); s.set_defaults(f=cmd_build)
    for name, help_ in (("ask", "ask the clone a question"), ("decide", "predict what you would choose"),
                        ("draft", "write something in your voice"), ("critique", "review something the way you would")):
        s = sub.add_parser(name, help=help_)
        s.add_argument("text", nargs="*"); s.add_argument("--mode", default="hybrid", choices=["hybrid", "graph", "lexical", "none"])
        s.add_argument("--records", action="store_true", help="also print the records used"); s.set_defaults(f=_clone(name))
    s = sub.add_parser("context", help="print persona card and records for a question (no model call)")
    s.add_argument("text", nargs="+"); s.add_argument("--mode", default="hybrid"); s.add_argument("-k", type=int, default=12)
    s.add_argument("--decision", action="store_true"); s.add_argument("--no-card", action="store_true"); s.set_defaults(f=cmd_context)
    s = sub.add_parser("persona", help="rebuild and print the persona card"); s.set_defaults(f=cmd_persona)
    s = sub.add_parser("units", help="print text not yet structured (for agents)"); s.add_argument("--limit", type=int, default=30)
    s.set_defaults(f=cmd_units)
    s = sub.add_parser("apply", help="write facts given as JSON on stdin into the graph (for agents)"); s.set_defaults(f=cmd_apply)
    s = sub.add_parser("schema", help="print the ontology and the extraction rules"); s.set_defaults(f=cmd_schema)
    s = sub.add_parser("gaps", help="what is missing, as questions for you")
    s.add_argument("--limit", type=int, default=20); s.add_argument("--json", action="store_true"); s.set_defaults(f=cmd_gaps)
    s = sub.add_parser("interview", help="answer the questions; answers go back into the graph")
    s.add_argument("--limit", type=int, default=15); s.set_defaults(f=cmd_interview)
    s = sub.add_parser("answer", help="record one answer"); s.add_argument("--question", required=True)
    s.add_argument("--answer", required=True); s.add_argument("--target"); s.add_argument("--slot"); s.set_defaults(f=cmd_answer)
    s = sub.add_parser("eval", help="measure how well the clone matches you")
    s.add_argument("-n", type=int, default=40); s.add_argument("--conditions"); s.add_argument("--retrieval-only", action="store_true")
    s.set_defaults(f=cmd_eval)
    s = sub.add_parser("status", help="what has been built"); s.set_defaults(f=cmd_status)
    s = sub.add_parser("forget", help="delete everything doppel stored"); s.add_argument("--yes", action="store_true"); s.set_defaults(f=cmd_forget)
    a = p.parse_args(argv)
    a.f(a)


if __name__ == "__main__":
    main()
