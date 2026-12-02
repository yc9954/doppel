"""Read the files the scan found and turn them into units of text.

Each parser decides who wrote what. Only text written by the owner ("self")
is used to learn how the owner thinks; other people's and assistants' words
are kept as context.
"""
from __future__ import annotations
import csv, json, re, subprocess, time
from pathlib import Path
from . import config
from .redact import redact
from .scan import file_id
from .store import Store

MAX_UNIT = 4000


def _chunks(text: str, size: int = 700):
    """Split prose on headings and blank lines into passages of roughly `size` characters."""
    parts = re.split(r"\n(?=#{1,6} )|\n\s*\n", text)
    buf = ""
    for p in parts:
        p = p.strip()
        if not p:
            continue
        if len(buf) + len(p) + 2 <= size:
            buf = f"{buf}\n\n{p}" if buf else p
        else:
            if buf:
                yield buf
            while len(p) > size * 2:
                yield p[:size]
                p = p[size:]
            buf = p
    if buf:
        yield buf


def _text_of(content) -> str:
    """Flatten the message content shapes used by chat logs."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        out = []
        for b in content:
            if isinstance(b, str):
                out.append(b)
            elif isinstance(b, dict) and b.get("type") in ("text", "input_text", "output_text"):
                out.append(b.get("text", ""))
        return "\n".join(out)
    if isinstance(content, dict):
        if "parts" in content:
            return "\n".join(p for p in content["parts"] if isinstance(p, str))
        return content.get("text", "")
    return ""


_WRAPPER = re.compile(r"<(system-reminder|command-name|command-message|local-command-stdout|task-notification)[\s\S]*?</\1>")


def _clean_user(text: str) -> str:
    """Drop harness wrappers so that only what the person typed remains."""
    return _WRAPPER.sub("", text).strip()


def parse_note(path: Path):
    text = path.read_text(encoding="utf-8", errors="replace")
    for i, c in enumerate(_chunks(text)):
        yield {"kind": "note", "author": "self", "ts": "", "locator": f"passage {i + 1}", "text": c}


def parse_readme(path: Path):
    text = path.read_text(encoding="utf-8", errors="replace")
    for i, c in enumerate(_chunks(text)):
        yield {"kind": "readme", "author": "unknown", "ts": "", "locator": f"passage {i + 1}", "text": c}


def parse_agent_jsonl(path: Path):
    """Claude Code and Codex session logs: one JSON object per line."""
    with path.open(encoding="utf-8", errors="replace") as f:
        for n, line in enumerate(f, 1):
            try:
                o = json.loads(line)
            except ValueError:
                continue
            msg = o.get("message") if isinstance(o.get("message"), dict) else o.get("payload", o)
            if not isinstance(msg, dict):
                continue
            role = msg.get("role") or o.get("type")
            if role not in ("user", "assistant"):
                continue
            if o.get("isMeta") or o.get("isSidechain"):
                continue
            text = _text_of(msg.get("content"))
            if role == "user":
                text = _clean_user(text)
                if not text or text.startswith(("[Request interrupted", "Caveat:")):
                    continue
            if not text.strip():
                continue
            yield {"kind": "chat", "author": "self" if role == "user" else "assistant",
                   "ts": str(o.get("timestamp") or ""), "locator": f"line {n}", "text": text[:MAX_UNIT]}


def parse_chatgpt_export(path: Path):
    data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    for conv in data if isinstance(data, list) else []:
        title = conv.get("title") or ""
        for node in (conv.get("mapping") or {}).values():
            m = node.get("message") or {}
            role = (m.get("author") or {}).get("role")
            if role not in ("user", "assistant"):
                continue
            text = _text_of(m.get("content"))
            if not text.strip():
                continue
            ts = m.get("create_time")
            yield {"kind": "chat", "author": "self" if role == "user" else "assistant",
                   "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(ts)) if ts else "",
                   "locator": f"{title} / {m.get('id', '')}", "text": text[:MAX_UNIT]}


def parse_chat_csv(path: Path, owner_names: set[str]):
    """Messenger exports with date, sender and message columns (KakaoTalk and similar)."""
    with path.open(encoding="utf-8-sig", errors="replace", newline="") as f:
        rows = csv.reader(f)
        header = next(rows, None)
        if not header:
            return
        cols = [h.strip().lower() for h in header]
        def col(*names):
            for nm in names:
                if nm in cols:
                    return cols.index(nm)
            return None
        ci_d, ci_u, ci_m = col("date", "날짜", "time"), col("user", "sender", "name", "사용자"), col("message", "text", "메시지")
        if ci_m is None:
            ci_d, ci_u, ci_m = 0, 1, 2
        for n, row in enumerate(rows, 2):
            if len(row) <= ci_m:
                continue
            sender = row[ci_u].strip() if ci_u is not None and len(row) > ci_u else ""
            author = "self" if sender in owner_names else "other"
            yield {"kind": "message", "author": author, "ts": row[ci_d] if ci_d is not None else "",
                   "locator": f"row {n} / {sender}", "text": row[ci_m][:MAX_UNIT]}


def parse_document(path: Path):
    """PDF and DOCX, when the optional readers are installed."""
    text = ""
    if path.suffix.lower() == ".pdf":
        try:
            from pypdf import PdfReader
        except ImportError:
            return
        try:
            text = "\n\n".join((pg.extract_text() or "") for pg in PdfReader(str(path)).pages[:200])
        except Exception:
            return
    elif path.suffix.lower() == ".docx":
        try:
            import docx
        except ImportError:
            return
        try:
            text = "\n\n".join(p.text for p in docx.Document(str(path)).paragraphs)
        except Exception:
            return
    for i, c in enumerate(_chunks(text)):
        yield {"kind": "document", "author": "unknown", "ts": "", "locator": f"passage {i + 1}", "text": c}


def parse_git_repo(repo: str, owner_names: set[str]):
    """Commit subjects written by the owner: a dated record of what they actually did."""
    try:
        out = subprocess.run(["git", "-C", repo, "log", "--no-merges", "-n", "2000", "--date=short",
                              "--pretty=format:%H%x1f%an%x1f%ae%x1f%ad%x1f%s"], capture_output=True, text=True, timeout=60).stdout
    except (OSError, subprocess.SubprocessError):
        return
    name = Path(repo).name
    for line in out.splitlines():
        parts = line.split("\x1f")
        if len(parts) != 5:
            continue
        sha, an, ae, ad, subject = parts
        if owner_names and an not in owner_names and ae not in owner_names:
            continue
        yield {"kind": "commit", "author": "self", "ts": ad, "locator": f"{name}@{sha[:10]}", "text": f"[{name}] {subject}"}


def collect(cfg: dict | None = None, store: Store | None = None, manifest: dict | None = None, progress=None) -> dict:
    cfg = cfg or config.load()
    store = store or Store()
    if manifest is None:
        manifest = json.loads(config.path("manifest.json").read_text(encoding="utf-8"))
    owner = {cfg.get("owner_name", "")} | set(cfg.get("owner_aliases", []))
    owner.discard("")
    now = int(time.time())
    counts = {"files": 0, "skipped_unchanged": 0, "units": 0, "redactions": 0, "failed": 0}

    def ingest(sid: str, path: str, kind: str, mtime: int, size: int, items) -> None:
        store.drop_source_units(sid)
        store.add_source(sid, path, kind, mtime, size, now)
        for it in items:
            text, n = redact(it["text"])
            counts["redactions"] += n
            if store.add_unit(sid, it["kind"], it["author"], it["ts"], it["locator"], text):
                counts["units"] += 1
        counts["files"] += 1

    for f in manifest["files"]:
        sid, p = file_id(f["path"]), Path(f["path"])
        if store.source_is_current(sid, f["mtime"]):
            counts["skipped_unchanged"] += 1
            continue
        try:
            kind = f["kind"]
            if kind in ("claude-code", "codex"):
                items = parse_agent_jsonl(p)
            elif kind == "chatgpt-export":
                items = parse_chatgpt_export(p)
            elif kind == "kakaotalk-export":
                items = parse_chat_csv(p, owner)
            elif kind == "readme":
                items = parse_readme(p)
            elif kind == "document":
                items = parse_document(p)
            else:
                items = parse_note(p)
            ingest(sid, f["path"], kind, f["mtime"], f["bytes"], items)
        except Exception as e:  # one unreadable file must not stop the run
            counts["failed"] += 1
            if progress:
                progress(f"skip {f['path']}: {type(e).__name__}")
        if progress and counts["files"] % 200 == 0 and counts["files"]:
            progress(f"{counts['files']} files, {counts['units']} units")
            store.commit()
    for repo in manifest.get("git_repos", []):
        sid = file_id("git:" + repo)
        ingest(sid, repo, "git", 0, 0, parse_git_repo(repo, owner))
    store.commit()
    return counts
