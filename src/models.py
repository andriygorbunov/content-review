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
import http.client
import json
import re
import time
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
    seconds: float = None                         # time of the HTTP call; None if not measured
    error: str = None                             # set when the provider rejected the tool call


class ModelError(RuntimeError):
    """The model can't be reached, timed out, returned an HTTP error, or sent a
    reply we can't read. The run can't go on; it is not the model's mistake to fix.
    A missing API key is not one of these: config.require() raises before the run."""


def request_body(messages, tools, reasoning_effort):
    """Everything we send except the model name.

    The client and the replay fingerprint both build the request with this, so a
    new setting can't be left out of the fingerprint.
    """
    body = {"messages": messages, "temperature": 0}
    if tools:
        body["tools"] = tools
        body["tool_choice"] = "auto"
    if reasoning_effort:                          # only sent if you set it
        body["reasoning_effort"] = reasoning_effort
    return body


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
    reasoning_effort = None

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

    def __init__(self, base_url, api_key, model, reasoning_effort=None, timeout=300):
        # Ollama treats "name" and "name:latest" as the same model.
        model = model.removesuffix(":latest")
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.name = model
        self.reasoning_effort = reasoning_effort
        self.timeout = timeout          # long: a local model is slow to load the first time

    def chat(self, messages, tools):
        body = {"model": self.model, **request_body(messages, tools, self.reasoning_effort)}
        req = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(body).encode(),
            headers={"Authorization": f"Bearer {self.api_key}",
                     "Content-Type": "application/json",
                     "User-Agent": "content-review"},
        )
        started = time.monotonic()
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                raw = r.read()
        except urllib.error.HTTPError as e:
            error_body = e.read().decode(errors="replace")
            seconds = time.monotonic() - started
            recovered = self._recover_rejected_call(e.code, error_body, tools)
            if recovered is not None:
                recovered.seconds = seconds
                return recovered
            # Anything else: surface the provider's own error text; it usually
            # says exactly what is wrong (bad model id, rate limit, bad schema).
            raise ModelError(f"{self.base_url} -> HTTP {e.code}: {error_body[:500]}") from None
        except (OSError, http.client.HTTPException) as e:
            # URLError (refused, DNS), a timeout, or a connection cut mid-reply.
            reason = getattr(e, "reason", None) or e
            raise ModelError(f"{self.base_url} -> {reason}") from None
        seconds = time.monotonic() - started

        try:
            resp = self._parse(json.loads(raw))
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            raise ModelError(f"{self.base_url} -> unreadable reply: "
                             f"{raw[:500].decode(errors='replace')}") from None
        resp.seconds = seconds
        return resp

    _malformed_count = 0

    @classmethod
    def _recover_rejected_call(cls, status, body, tools):
        """Turn a tool call the provider rejected into something the model can fix.

        Groq answers HTTP 400 with the code `tool_use_failed`, for invalid JSON,
        arguments that break the schema, a tool that doesn't exist, and plain
        text where it expected a call. Ollama answers HTTP 500 with
        `error parsing tool call` and doesn't name the tool. These are MODEL
        mistakes, not outages, so they go back to the model. In this order:

          1. a tool we offer, arguments a JSON object -> an ordinary tool call
          2. a tool we offer, invalid JSON            -> a call marked _invalid_json
          3. anything else                            -> no call, ModelResponse.error

        Returns None for every other error.
        """
        offered = [t["function"]["name"] for t in tools]

        if status == 500 and "error parsing tool call" in body:      # Ollama
            return ModelResponse(error=cls._rejected_error(_provider_message(body), tools))
        if status != 400:
            return None
        try:
            err = json.loads(body).get("error", {})
        except (json.JSONDecodeError, AttributeError):
            return None
        if not isinstance(err, dict) or err.get("code") != "tool_use_failed":
            return None

        generation = err.get("failed_generation") or ""
        name, args = _read_generation(generation)
        if name in offered and args is not None:                   # row 1
            return cls._malformed_call(name, args)
        found = re.search(r'"name"\s*:\s*"([^"]+)"', generation)
        if found and found.group(1) in offered:                    # row 2
            return cls._malformed_call(found.group(1), {"_invalid_json": generation})
        return ModelResponse(error=cls._rejected_error(err.get("message") or body, tools))

    @classmethod
    def _malformed_call(cls, name, args):
        cls._malformed_count += 1
        return ModelResponse(tool_calls=[ToolCall(
            id=f"malformed_{cls._malformed_count}", name=name, args=args)])

    @staticmethod
    def _rejected_error(message, tools):
        lines = [f"error: your last tool call was rejected: {str(message)[:500]}",
                 "Call one of these tools:"]
        for t in tools:
            params = ", ".join(t["function"].get("parameters", {}).get("properties", {}))
            lines.append(f"- {t['function']['name']}({params})")
        return "\n".join(lines)

    @staticmethod
    def _parse(data):
        msg = data["choices"][0]["message"]
        if not isinstance(msg, dict):
            raise TypeError(f"message is not an object: {msg!r}")
        calls = []
        for tc in msg.get("tool_calls") or []:
            raw = tc["function"].get("arguments")
            if raw is None or raw == "":
                args = {}
            elif isinstance(raw, dict):            # a provider that sends them parsed
                args = raw
            elif isinstance(raw, str):
                args = _json_object(raw)
                if args is None:
                    # Small models emit broken JSON sometimes. Don't crash: hand the
                    # tool a marker it will reject, so the error goes back to the
                    # model as a tool result and it gets a chance to fix it.
                    args = {"_invalid_json": raw}
            else:
                args = {"_invalid_json": json.dumps(raw)}
            calls.append(ToolCall(tc["id"], tc["function"]["name"], args))
        return ModelResponse(text=msg.get("content"), tool_calls=calls,
                             usage=data.get("usage") or {})


def _json_object(text):
    """`text` parsed as JSON, if it is an object. None otherwise."""
    try:
        value = json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return None
    return value if isinstance(value, dict) else None


def _read_generation(generation):
    """Groq's failed_generation as (name, args), or (None, None) if it isn't
    JSON with a name and arguments that are an object or a JSON string of one."""
    value = _json_object(generation)
    if value is None or not isinstance(value.get("name"), str):
        return None, None
    args = value.get("arguments")
    if isinstance(args, str):
        args = _json_object(args)
    if not isinstance(args, dict):
        return value["name"], None
    return value["name"], args


def _provider_message(body):
    """The error message inside a provider's JSON body, or the body itself."""
    try:
        err = json.loads(body).get("error")
    except (json.JSONDecodeError, AttributeError):
        return body
    if isinstance(err, dict) and isinstance(err.get("message"), str):
        return err["message"]
    return err if isinstance(err, str) else body


# ── choosing a client from config ────────────────────────────────────

PROVIDERS = {
    #  name      base_url                              key variable    default model
    "groq":   ("https://api.groq.com/openai/v1",       "GROQ_API_KEY", "openai/gpt-oss-20b"),
    "ollama": ("http://localhost:11434/v1",            None,           "gpt-oss-20b-16k"),
}


def client_from_env():
    """CR_AGENT_PROVIDER (default groq), CR_AGENT_MODEL (default: the provider's),
    CR_AGENT_BASE_URL (default: the provider's address), CR_REASONING_EFFORT."""
    provider = config.get("CR_AGENT_PROVIDER", "groq")
    if provider not in PROVIDERS:
        raise SystemExit(f"unknown CR_AGENT_PROVIDER={provider!r} "
                         f"(use: {', '.join(PROVIDERS)})")
    base_url, key_var, default_model = PROVIDERS[provider]
    api_key = config.require(key_var) if key_var else "ollama"
    return OpenAICompatClient(
        config.get("CR_AGENT_BASE_URL", base_url), api_key,
        model=config.get("CR_AGENT_MODEL", default_model),
        reasoning_effort=config.get("CR_REASONING_EFFORT"),
    )
