"""Remove secrets before anything is stored.

Runs on every unit of text at collection time, so keys and passwords never reach
the staging database, the graph, or a model prompt.
"""
from __future__ import annotations
import re

_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("private-key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S)),
    ("api-key", re.compile(r"\b(?:sk|pk|rk)-(?:ant-|proj-|live-|test-)?[A-Za-z0-9_\-]{20,}\b")),
    ("github-token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}\b|\bgithub_pat_[A-Za-z0-9_]{40,}\b")),
    ("hf-token", re.compile(r"\bhf_[A-Za-z0-9]{30,}\b")),
    ("slack-token", re.compile(r"\bxox[abprs]-[A-Za-z0-9\-]{10,}\b")),
    ("aws-key", re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")),
    ("google-key", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\b")),
    ("bearer", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]{20,}")),
    ("url-credentials", re.compile(r"(?<=://)[^\s:/@]+:[^\s:/@]+(?=@)")),
    ("assignment", re.compile(
        r"(?i)\b(pass(?:word|wd)?|secret|token|api[_\-]?key|access[_\-]?key|client[_\-]?secret|비밀번호|패스워드)\b(\s*[:=]\s*|\s+is\s+|\s*는\s*|\s*은\s*)(['\"]?)([^\s'\"]{6,})\3")),
    ("card-number", re.compile(r"\b(?:\d{4}[ \-]){3}\d{4}\b")),
    ("kr-resident-id", re.compile(r"\b\d{6}-[1-4]\d{6}\b")),
]

# Files that are never read at all.
SECRET_FILE_NAMES = re.compile(
    r"(?i)(^\.env(\..*)?$|^id_(rsa|dsa|ecdsa|ed25519)(\.pub)?$|\.pem$|\.p12$|\.pfx$|\.key$|\.keystore$|"
    r"^credentials(\.json)?$|^\.netrc$|^\.npmrc$|^\.pypirc$|secret|password|passwd|keychain|\.kdbx$|wallet)")


def redact(text: str) -> tuple[str, int]:
    """Return (clean text, number of replacements)."""
    n = 0
    for label, pat in _PATTERNS:
        if label == "assignment":
            def sub(m: re.Match) -> str:
                return f"{m.group(1)}{m.group(2)}[redacted:secret]"
            text, k = pat.subn(sub, text)
        else:
            text, k = pat.subn(f"[redacted:{label}]", text)
        n += k
    return text, n


def is_secret_file(name: str) -> bool:
    return bool(SECRET_FILE_NAMES.search(name))
