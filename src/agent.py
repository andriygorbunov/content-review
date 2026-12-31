"""The investigation agent: model -> tool call -> run tool -> result back -> repeat.

YOURS TO WRITE (by hand):  run_tool()  and  agent()   -- at the bottom.
Already here, for you:     prompts, Trace (logging), message helpers in models.py.

Tests:  python3 -m unittest tests.test_agent -v
They fail until both functions are written. That is the spec.
"""
import json
from datetime import datetime, timezone

from .models import assistant_message, tool_message
from .tools import REGISTRY, TOOLS, ToolResult

MAX_STEPS = 8

SYSTEM_PROMPT = """You are a content review agent. You review ONE item and propose a label.

Rules:
- Read the policy with get_policy before deciding. Base the label on a specific rule or note.
- If the item replies to something and the meaning depends on it, use get_thread_context.
- Finish by calling submit_label. That is the only way to finish.
- When in doubt, propose "ok": a false positive is a wrongful action against a real user.
- Your label is a proposal. A human approves it."""

NUDGE = ("You did not call a tool. Finish by calling submit_label with "
         "label, reason, policy_rule and confidence.")


def task_message(item_id):
    return {"role": "user",
            "content": f"Review item {item_id}. Start with get_thread_context "
                       f"for item {item_id}."}


# ── logging ──────────────────────────────────────────────────────────

class Trace:
    """Every step of a run. In memory during the run; save() writes it to SQLite.

    Call from the loop:
        trace.model(step, resp)          after each model call
        trace.tool(step, call, result)   after each tool call
    """

    def __init__(self):
        self.steps = []

    def model(self, step, resp):
        # The call ids are kept because they appear in the next request, so a
        # replay has to give the model the same ones. `args` is the object the
        # model sent, not a copy: run_tool() must not change it.
        self.steps.append({
            "step": step, "kind": "model", "text": resp.text,
            "error": resp.error, "seconds": resp.seconds,
            "tool_calls": [{"id": c.id, "name": c.name, "args": c.args}
                           for c in resp.tool_calls],
            "usage": resp.usage})

    def tool(self, step, call, result):
        self.steps.append({
            "step": step, "kind": "tool", "name": call.name, "args": call.args,
            "ok": result.ok, "result": result.text})

    def save(self, conn, snapshot_id, item_id, model_name, outcome):
        now = datetime.now(timezone.utc).isoformat()
        cur = conn.execute(
            """INSERT INTO agent_runs (snapshot_id, item_id, model, status,
                                       proposal_json, steps, reason, created_at)
               VALUES (?,?,?,?,?,?,?,?)""",
            (snapshot_id, str(item_id), model_name, outcome["status"],
             json.dumps(outcome.get("proposal")), outcome["steps"],
             outcome.get("reason"), now))
        run_id = cur.lastrowid
        for s in self.steps:
            conn.execute(
                """INSERT INTO agent_steps (run_id, step, kind, payload_json)
                   VALUES (?,?,?,?)""",
                (run_id, s["step"], s["kind"], json.dumps(s)))
        conn.commit()
        return run_id

    def print(self):
        for s in self.steps:
            if s["kind"] == "model" and s.get("error"):
                said = s["error"].removeprefix("error: ").replace("\n", " ")
                print(f"  [{s['step']}] model  ERR {said[:90]}")
            elif s["kind"] == "model":
                said = (s["text"] or "").strip().replace("\n", " ")
                calls = ", ".join(c["name"] for c in s["tool_calls"]) or "-"
                print(f"  [{s['step']}] model  calls: {calls}"
                      + (f"   says: {said[:80]}" if said else ""))
            else:
                mark = "ok " if s["ok"] else "ERR"
                args = json.dumps(s["args"])[:60]
                print(f"  [{s['step']}]   {mark} {s['name']}({args}) -> "
                      f"{s['result'][:70].replace(chr(10), ' ')}")


# ════════════════════════════════════════════════════════════════════
#  YOURS: write these two. Plain and readable; no clever one-liners.
# ════════════════════════════════════════════════════════════════════

def run_tool(name, args, ctx):
    """Run one tool call. The single way the agent calls a tool.

    Must return a ToolResult.ValueError becomes error text, anything else is raised:
      1. unknown `name`         -> ToolResult(False, None, "error: unknown tool ...")
                                    (mention which tools exist, so the model can fix it)
      2. call REGISTRY[name](ctx, **args)
      3. ValueError             -> ToolResult(False, None, f"error: {e}")
      4. Any other exception, including TypeError              -> raises
      5. success                -> ToolResult(True, value, text)
                                    text = value if it's a str, else json.dumps(value)
    """
    if name not in REGISTRY:
        return ToolResult(False, None, f"error: unknown tool name: {name}, valid tool names: {list(REGISTRY)}")
    tool_schema = next((t["function"] for t in TOOLS if t["function"]["name"] == name), None)
    if tool_schema is None:     # drift between REGISTRY and TOOLS is our bug, not the model's
        raise KeyError(f"{name} is in REGISTRY but not in TOOLS")
    tool_params = tool_schema["parameters"]["properties"]        # {"item_id": {...}}
    if not tool_params:
        return _call_tool(name, {}, ctx)    
    if "_invalid_json" in args:
        return ToolResult(
            False, None,
            f"error: your arguments for {name} were not valid JSON: "
            f"{args['_invalid_json']!r}. Call {name} again with a JSON object "
            f"as arguments; use {{}} if the tool takes no arguments.")
    unknown, missing = [], []
    for param in tool_params:
        if param not in args:
            missing.append(param)
    for arg in args:
        if arg not in tool_params:
            unknown.append(arg)
    if unknown or missing:
        return ToolResult(
            False, None,
            (f"error: {name} takes: {', '.join(tool_params)}."
            + (f" Unknown: {', '.join(unknown)}." if unknown else "")
            + (f" Missing: {', '.join(missing)}." if missing else "")))
    return _call_tool(name, args, ctx)

def _call_tool(name, args, ctx):
    try:
        result = REGISTRY[name](ctx, **args)
    except ValueError as e:
        return ToolResult(False, None, f"error: {e}")
    return ToolResult(True, result, result if isinstance(result, str) else json.dumps(result))

def agent(item_id, ctx, client, max_steps=MAX_STEPS, trace=None):
    """Review one item. Returns a dict:

      {"status": "proposed", "proposal": {...}, "steps": n}
      {"status": "stopped",  "proposal": None,  "steps": max_steps, "reason": "step limit"}

    Shape of the loop:
      - messages starts with SYSTEM_PROMPT (role "system") and task_message(item_id)
      - each step = ONE client.chat(messages, TOOLS) call; log it with trace.model()
        (steps are numbered from 1: the first model call is step 1)
      - append assistant_message(resp) to messages
      - no tool calls?  append {"role": "user", "content": NUDGE}, next step
      - for each tool call: result = run_tool(...); trace.tool(...);
        append tool_message(call.id, result.text)
        if it was submit_label and result.ok -> return "proposed" with result.value
      - out of steps -> return "stopped"

    `trace` may be None: create a Trace() in that case so callers can skip it.
    """
    if trace is None:
        trace = Trace()
    messages = [{"role": "system", "content": SYSTEM_PROMPT}, task_message(item_id)]
    for step in range(1, max_steps + 1):
        resp = client.chat(messages, TOOLS)
        trace.model(step, resp)
        messages.append(assistant_message(resp))
        if not resp.tool_calls:
            messages.append({"role": "user", "content": NUDGE})
            continue
        for call in resp.tool_calls:
            result = run_tool(call.name, call.args, ctx)
            trace.tool(step, call, result)
            messages.append(tool_message(call.id, result.text))
            if call.name == "submit_label" and result.ok:
                return {"status": "proposed", "proposal": result.value, "steps": step}
    return {"status": "stopped",  "proposal": None,  "steps": max_steps, "reason": "step limit"}
        
