"""Where things live. Everything personal stays under one home directory on this machine."""
from __future__ import annotations
import json, os
from pathlib import Path

DEFAULTS = {
    "owner_name": "",
    "owner_aliases": [],            # names, handles and e-mail addresses that mean "me"
    "roots": ["~/Documents", "~/Desktop", "~/Notes", "~/Projects", "~/code", "~/dev"],
    "app_sources": True,            # AI chat logs and exports found in well-known places
    "exclude": [],                  # extra glob patterns to skip
    "max_file_mb": 20,
    "backend": "relate",            # "relate" (RelateDB file, default), "neo4j" (server) or "sqlite"
    "neo4j_http": "http://localhost:7474",
    "neo4j_user": "neo4j",
    "neo4j_database": "neo4j",
    "llm": "auto",                  # "auto", "claude-cli", "anthropic", "none"
    "model": "claude-opus-5-5",
    "language": "auto",
    "workers": 4,                   # model calls in flight during `doppel structure`
}


def home() -> Path:
    p = Path(os.environ.get("DOPPEL_HOME", "~/.doppel")).expanduser()
    p.mkdir(parents=True, exist_ok=True)
    try:
        p.chmod(0o700)
    except OSError:
        pass
    return p


def path(name: str) -> Path:
    return home() / name


def load() -> dict:
    cfg = dict(DEFAULTS)
    f = path("config.json")
    if f.exists():
        cfg.update(json.loads(f.read_text(encoding="utf-8")))
    for k in ("backend", "llm", "model", "neo4j_http"):
        v = os.environ.get("DOPPEL_" + k.upper())
        if v:
            cfg[k] = v
    return cfg


def save(cfg: dict) -> None:
    f = path("config.json")
    f.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    f.chmod(0o600)


def neo4j_password() -> str:
    """Read from the environment or a 0600 file. Never stored in config.json."""
    v = os.environ.get("DOPPEL_NEO4J_PASSWORD")
    if v:
        return v
    f = path("neo4j-password")
    return f.read_text(encoding="utf-8").strip() if f.exists() else ""
