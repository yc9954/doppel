"""One small door to a language model.

Backends, chosen by `llm` in the config:
  anthropic   the Anthropic SDK (needs ANTHROPIC_API_KEY and `pip install doppel[anthropic]`)
  claude-cli  the `claude` command in print mode (uses your Claude Code login)
  none        no model: extraction falls back to patterns, the clone returns evidence only
  auto        the first of the above that is available
"""
from __future__ import annotations
import json, os, re, shutil, subprocess
from . import config


class LLMUnavailable(RuntimeError):
    pass


def backend(cfg: dict | None = None) -> str:
    cfg = cfg or config.load()
    want = os.environ.get("DOPPEL_LLM") or cfg.get("llm", "auto")
    if want != "auto":
        return want
    if os.environ.get("ANTHROPIC_API_KEY"):
        try:
            import anthropic  # noqa: F401
            return "anthropic"
        except ImportError:
            pass
    if shutil.which("claude"):
        return "claude-cli"
    return "none"


def complete(prompt: str, system: str = "", cfg: dict | None = None, max_tokens: int = 16000) -> str:
    cfg = cfg or config.load()
    b = backend(cfg)
    if b == "none":
        raise LLMUnavailable("no language model configured (set ANTHROPIC_API_KEY or install the claude CLI)")
    if b == "anthropic":
        return _anthropic(prompt, system, cfg, max_tokens)
    if b == "claude-cli":
        return _claude_cli(prompt, system, cfg)
    raise LLMUnavailable(f"unknown llm backend: {b}")


def _anthropic(prompt: str, system: str, cfg: dict, max_tokens: int) -> str:
    import anthropic
    client = anthropic.Anthropic()
    kwargs = dict(model=cfg.get("model", "claude-opus-5-5"), max_tokens=max_tokens,
                  messages=[{"role": "user", "content": prompt}],
                  betas=["server-side-fallback-2026-07-01"], fallbacks="default")
    if system:
        kwargs["system"] = system
    try:
        with client.beta.messages.stream(**kwargs) as stream:
            msg = stream.get_final_message()
    except anthropic.RateLimitError as e:
        raise LLMUnavailable(f"rate limited: {e}") from e
    except anthropic.APIStatusError as e:
        raise LLMUnavailable(f"API error {e.status_code}: {e.message}") from e
    except anthropic.APIConnectionError as e:
        raise LLMUnavailable(f"connection error: {e}") from e
    if msg.stop_reason == "refusal":
        raise LLMUnavailable("the model declined this request")
    return "".join(b.text for b in msg.content if b.type == "text")


def _claude_cli(prompt: str, system: str, cfg: dict) -> str:
    """Print mode with no tools, no project settings and an empty working directory,
    so the reply depends only on the prompt we built."""
    import tempfile
    cmd = ["claude", "-p", "--output-format", "text", "--tools", "", "--no-session-persistence",
           "--strict-mcp-config", "--setting-sources", ""]
    model = os.environ.get("DOPPEL_CLI_MODEL") or cfg.get("cli_model")
    if model:
        cmd += ["--model", model]
    cmd += ["--system-prompt", system or "Follow the instructions in the message exactly."]
    try:
        with tempfile.TemporaryDirectory() as empty:
            r = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=600, cwd=empty)
    except (OSError, subprocess.SubprocessError) as e:
        raise LLMUnavailable(f"claude CLI failed: {e}") from e
    if r.returncode != 0:
        raise LLMUnavailable(f"claude CLI exited {r.returncode}: {(r.stderr or r.stdout).strip()[:300]}")
    return r.stdout.strip()


def parse_json(text: str):
    """Pull the first JSON object or array out of a model reply."""
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.M)
    for opener, closer in (("{", "}"), ("[", "]")):
        i, j = text.find(opener), text.rfind(closer)
        if 0 <= i < j:
            try:
                return json.loads(text[i:j + 1])
            except ValueError:
                continue
    raise ValueError("no JSON in model reply")


def complete_json(prompt: str, system: str = "", cfg: dict | None = None):
    return parse_json(complete(prompt, system, cfg))
