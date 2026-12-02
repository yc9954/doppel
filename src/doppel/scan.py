"""Find what is worth reading on this computer.

Scanning only lists files and classifies them. Nothing is read into the store
until `doppel collect` runs, so the owner can look at the plan first.
"""
from __future__ import annotations
import fnmatch, hashlib, json, os, time
from pathlib import Path
from . import config
from .redact import is_secret_file

SKIP_DIRS = {
    "node_modules", ".git", ".hg", ".svn", "__pycache__", ".venv", "venv", "env", ".tox", "dist", "build",
    "target", ".next", ".nuxt", ".cache", "Caches", "DerivedData", "Pods", ".gradle", ".idea", ".vscode",
    "Library", "Applications", ".Trash", "site-packages", "vendor", ".terraform", ".doppel",
}
TEXT_EXT = {".md", ".markdown", ".txt", ".org", ".rst", ".tex"}
DOC_EXT = {".pdf", ".docx"}
CHAT_EXT = {".jsonl", ".json", ".csv"}

# Well-known places where a person's own words pile up.
APP_SOURCES = [
    ("claude-code", "~/.claude/projects", "*.jsonl"),
    ("codex", "~/.codex/sessions", "*.jsonl"),
    ("chatgpt-export", "~/Downloads", "conversations.json"),
    ("chatgpt-export", "~/Documents", "conversations.json"),
    ("kakaotalk-export", "~/Downloads", "KakaoTalk*.csv"),
    ("kakaotalk-export", "~/Documents", "KakaoTalk*.csv"),
]


def classify(p: Path) -> str | None:
    name, ext = p.name, p.suffix.lower()
    if is_secret_file(name):
        return None
    if name == "conversations.json":
        return "chatgpt-export"
    if ext == ".jsonl" and (".claude" in p.parts or ".codex" in p.parts):
        return "claude-code" if ".claude" in p.parts else "codex"
    if ext == ".jsonl":
        return "claude-code" if _looks_like_chat_log(p) else None
    if ext == ".csv" and name.lower().startswith("kakaotalk"):
        return "kakaotalk-export"
    if name.lower() in ("readme.md", "readme.txt", "readme"):
        return "readme"
    if ext in TEXT_EXT:
        return "note"
    if ext in DOC_EXT:
        return "document"
    return None


def _looks_like_chat_log(p: Path) -> bool:
    """A JSONL file whose first lines carry chat messages with a role."""
    try:
        with p.open("rb") as f:
            head = f.read(4096)
    except OSError:
        return False
    return b'"role"' in head and (b'"message"' in head or b'"content"' in head)


def _walk(root: Path, excludes: list[str], max_bytes: int):
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not (d.startswith(".") and d not in (".claude", ".codex"))]
        for fn in filenames:
            p = Path(dirpath) / fn
            if any(fnmatch.fnmatch(str(p), pat) for pat in excludes):
                continue
            kind = classify(p)
            if not kind:
                continue
            try:
                st = p.stat()
            except OSError:
                continue
            if st.st_size == 0 or st.st_size > max_bytes:
                continue
            yield {"path": str(p), "kind": kind, "bytes": st.st_size, "mtime": int(st.st_mtime)}


def git_repos(roots: list[Path]) -> list[str]:
    found = []
    for root in roots:
        if not root.exists():
            continue
        for dirpath, dirnames, _ in os.walk(root, followlinks=False):
            if ".git" in dirnames:
                found.append(dirpath)
                dirnames[:] = []
                continue
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
            if dirpath.count(os.sep) - str(root).count(os.sep) >= 4:
                dirnames[:] = []
    return found


def scan(cfg: dict | None = None, roots: list[str] | None = None) -> dict:
    cfg = cfg or config.load()
    max_bytes = int(cfg["max_file_mb"]) * 1024 * 1024
    root_paths = [Path(r).expanduser() for r in (roots or cfg["roots"])]
    seen: dict[str, dict] = {}
    for root in root_paths:
        if root.exists():
            for item in _walk(root, cfg["exclude"], max_bytes):
                seen[item["path"]] = item
    if cfg.get("app_sources", True) and roots is None:
        for kind, base, pattern in APP_SOURCES:
            b = Path(base).expanduser()
            if not b.exists():
                continue
            for p in b.rglob(pattern):
                if any(part in SKIP_DIRS for part in p.parts[len(b.parts):]) or is_secret_file(p.name):
                    continue
                try:
                    st = p.stat()
                except OSError:
                    continue
                if 0 < st.st_size <= max(max_bytes, 500 * 1024 * 1024 if kind == "chatgpt-export" else max_bytes):
                    k = classify(p) or kind
                    seen[str(p)] = {"path": str(p), "kind": k, "bytes": st.st_size, "mtime": int(st.st_mtime)}
    repos = git_repos(root_paths)
    files = sorted(seen.values(), key=lambda x: x["path"])
    by_kind: dict[str, dict] = {}
    for f in files:
        d = by_kind.setdefault(f["kind"], {"files": 0, "bytes": 0})
        d["files"] += 1
        d["bytes"] += f["bytes"]
    manifest = {"scanned_at": int(time.time()), "roots": [str(r) for r in root_paths], "summary": by_kind,
                "git_repos": repos, "files": files}
    out = config.path("manifest.json")
    out.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    out.chmod(0o600)
    return manifest


def file_id(path: str) -> str:
    return hashlib.sha1(path.encode("utf-8")).hexdigest()[:16]
