"""Model clients. The agent loop talks to ONE interface and never knows which
model is behind it. That is what makes swapping a model a config change.

    client.chat(messages, tools) -> ModelResponse(text, tool_calls)

Messages use the OpenAI-style shape (role: system / user / assistant / tool).
Groq, Ollama and OpenRouter accept it as-is. An Anthropic adapter, later, will
translate it.

Adapters:
  FakeClient         scripted responses, for tests, the sandbox and CI
  OpenAICompatClient Groq now; also local Ollama / OpenRouter (same API)
"""
import copy
import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field

from . import config


# ── the interface ────────────────────────────────────────────────────

@dataclass
class ToolCall:
    id: str
    name: str
    args: dict            # already parsed from JSON; see OpenAICompatClient


@dataclass
class ModelResponse:
    text: str = None                              # what the model said, if anything
    tool_calls: list = field(default_factory=list)
    usage: dict = field(default_factory=dict)     # tokens, for cost tracking later


# ── message helpers ──────────────────────────────────────────────────
# The loop appends these to `messages`. Kept here so the loop itself stays
# about the control flow, not about wire formats.

def assistant_message(resp):
    """The model's turn, in the shape the API expects back next time."""
    msg = {"role": "assistant", "content": resp.text or ""}
    if resp.tool_calls:
        msg["tool_calls"] = [
            {"id": c.id, "type": "function",
             "function": {"name": c.name, "arguments": json.dumps(c.args)}}
            for c in resp.tool_calls
        ]
    return msg


def tool_message(call_id, content):
    """One tool's result, linked to the call that asked for it."""
    return {"role": "tool", "tool_call_id": call_id, "content": content}


# ── adapters ─────────────────────────────────────────────────────────

class FakeClient:
    """Plays back a script of ModelResponses, one per chat() call.

    Records every `messages` list it was given (deep-copied), so tests can
    assert on exactly what the model would have seen.
    """
    name = "fake"

    def __init__(self, script):
        self.script = list(script)
        self.seen = []

    def chat(self, messages, tools):
        self.seen.append(copy.deepcopy(messages))
        if not self.script:
            raise RuntimeError("FakeClient: script exhausted (the loop called "
                               "the model more times than the test expected)")
        return self.script.pop(0)


def call(name, call_id=None, **args):
    """Test helper: a model response that calls one tool."""
    return ModelResponse(tool_calls=[ToolCall(call_id or f"call_{name}", name, args)])


def say(text):
    """Test helper: a model response with plain text and no tool call."""
    return ModelResponse(text=text)


class OpenAICompatClient:
    """Any OpenAI-compatible /chat/completions endpoint. Stdlib only."""

    def __init__(self, base_url, api_key, model, reasoning_effort=None, timeout=60):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.name = model
        self.reasoning_effort = reasoning_effort
        self.timeout = timeout

    def chat(self, messages, tools):
        body = {"model": self.model, "messages": messages, "temperature": 0}
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"
        if self.reasoning_effort:                 # only sent if you set it
            body["reasoning_effort"] = self.reasoning_effort

        req = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(body).encode(),
            headers={"Authorization": f"Bearer {self.api_key}",
                     "Content-Type": "application/json",
                     "User-Agent": "content-review"},
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                data = json.loads(r.read())
        except urllib.error.HTTPError as e:
            body = e.read().decode(errors="replace")
            recovered = self._recover_tool_use_failed(e.code, body)
            if recovered is not None:
                return recovered
            # Anything else: surface the provider's own error text; it usually
            # says exactly what is wrong (bad model id, rate limit, bad schema).
            raise RuntimeError(f"{self.base_url} -> HTTP {e.code}: {body[:500]}") from None
        return self._parse(data)

    _malformed_count = 0

    @classmethod
    def _recover_tool_use_failed(cls, status, body):
        """Turn Groq's `400 tool_use_failed` into an ordinary bad tool call.

        Groq validates tool-call JSON server-side. When the model emits broken
        arguments, Groq rejects the whole request instead of returning the call.
        That is a MODEL mistake, not a provider outage, so it should go back to
        the model as an error it can fix, the same path as any other bad call.
        Returns None for every other error.
        """
        if status != 400:
            return None
        try:
            err = json.loads(body).get("error", {})
        except (json.JSONDecodeError, AttributeError):
            return None
        if err.get("code") != "tool_use_failed":
            return None

        generation = err.get("failed_generation") or ""
        found = re.search(r'"name"\s*:\s*"([^"]+)"', generation)
        name = found.group(1) if found else "unknown_tool"
        cls._malformed_count += 1
        return ModelResponse(tool_calls=[ToolCall(
            id=f"malformed_{cls._malformed_count}",
            name=name,
            args={"_invalid_json": generation})])

    @staticmethod
    def _parse(data):
        msg = data["choices"][0]["message"]
        calls = []
        for tc in msg.get("tool_calls") or []:
            raw = tc["function"].get("arguments") or "{}"
            try:
                args = json.loads(raw)
            except json.JSONDecodeError:
                # Small models emit broken JSON sometimes. Don't crash: hand the
                # tool a marker it will reject, so the error goes back to the
                # model as a tool result and it gets a chance to fix it.
                args = {"_invalid_json": raw}
            calls.append(ToolCall(tc["id"], tc["function"]["name"], args))
        return ModelResponse(text=msg.get("content"), tool_calls=calls,
                             usage=data.get("usage") or {})


# ── choosing a client from config ────────────────────────────────────

PROVIDERS = {
    #  name      base_url                                   key variable
    "groq":   ("https://api.groq.com/openai/v1",            "GROQ_API_KEY"),
    "ollama": ("http://localhost:11434/v1",                 None),
}

DEFAULT_MODEL = "openai/gpt-oss-20b"


def client_from_env():
    """CR_AGENT_PROVIDER (default groq) + CR_AGENT_MODEL (default gpt-oss-20b)."""
    provider = config.get("CR_AGENT_PROVIDER", "groq")
    if provider not in PROVIDERS:
        raise SystemExit(f"unknown CR_AGENT_PROVIDER={provider!r} "
                         f"(use: {', '.join(PROVIDERS)})")
    base_url, key_var = PROVIDERS[provider]
    api_key = config.require(key_var) if key_var else "ollama"
    return OpenAICompatClient(
        base_url, api_key,
        model=config.get("CR_AGENT_MODEL", DEFAULT_MODEL),
        reasoning_effort=config.get("CR_REASONING_EFFORT"),
    )
