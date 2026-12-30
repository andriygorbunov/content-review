"""Tools the agent can call.

Every tool:
  * takes a ToolContext first (where to read from), then keyword arguments
  * reads the FROZEN snapshot or policy.md, never live `items` (D4 in DESIGN.md)
  * returns a plain Python value, or raises ValueError with a message written
    for the model: the loop sends that message back so the model can recover

TOOLS is the list of schemas sent to the model. REGISTRY maps a tool name to
the Python function. run_tool() in agent.py is the only thing that uses it.
"""
import os
from dataclasses import dataclass

LABELS = ("violating", "ok")


@dataclass
class ToolContext:
    conn: object            # sqlite3 connection
    snapshot_id: int
    policy_path: str = "policy.md"


@dataclass
class ToolResult:
    """What run_tool() returns.

    ok     did the tool succeed?
    value  the Python value (the loop uses it, e.g. the submit_label proposal)
    text   what the MODEL sees as the tool result, success or error
    """
    ok: bool
    value: object
    text: str


# ── the tools ────────────────────────────────────────────────────────

def get_thread_context(ctx, item_id):
    """The item plus its parent chain up to the thread root."""
    def fetch(sid):
        return ctx.conn.execute(
            """SELECT source_id, kind, parent_source_id, author, text
               FROM frozen_items WHERE snapshot_id=? AND source_id=?""",
            (ctx.snapshot_id, str(sid))).fetchone()

    item = fetch(item_id)
    if item is None:
        raise ValueError(f"no item with id {item_id!r} in this snapshot")

    chain, parent_id, seen = [], item["parent_source_id"], set()
    while parent_id and parent_id not in seen:     # `seen` guards against a cycle
        seen.add(parent_id)
        parent = fetch(parent_id)
        if parent is None:
            break
        chain.append(dict(parent))
        parent_id = parent["parent_source_id"]

    return {
        "item": dict(item),
        "parents": chain,               # nearest parent first, root last
        "depth": len(chain),
    }


def get_policy(ctx):
    """The content policy the label must be based on."""
    if not os.path.exists(ctx.policy_path):
        raise ValueError("policy file is missing")
    with open(ctx.policy_path) as f:
        return f.read()


def submit_label(ctx, label, reason, policy_rule, confidence):
    """Finish the review with a PROPOSAL. A human approves it, the agent doesn't.

    Validation is strict on purpose: an invalid proposal is rejected and the
    model is told why. It is never coerced into a label (fail closed).
    """
    if label not in LABELS:
        raise ValueError(f"label must be one of {LABELS}, got {label!r}")
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("reason must be a non-empty sentence")
    try:
        confidence = float(confidence)
    except (TypeError, ValueError):
        raise ValueError(f"confidence must be a number, got {confidence!r}")
    except OverflowError:                       # an integer like 10**400
        raise ValueError("confidence must be between 0 and 1, got a number "
                         "too large to read")
    if not 0.0 <= confidence <= 1.0:
        raise ValueError(f"confidence must be between 0 and 1, got {confidence}")
    return {"label": label, "reason": reason.strip(),
            "policy_rule": str(policy_rule).strip(), "confidence": confidence}


REGISTRY = {
    "get_thread_context": get_thread_context,
    "get_policy": get_policy,
    "submit_label": submit_label,
}


# ── schemas the model sees ───────────────────────────────────────────
# Descriptions are prompts. They tell the model when to use a tool, not just
# what it does.

TOOLS = [
    {"type": "function", "function": {
        "name": "get_thread_context",
        "description": "Get the item under review plus its parent comments up to "
                       "the thread root. Use when the meaning depends on what "
                       "the item is replying to.",
        "parameters": {"type": "object",
                       "properties": {"item_id": {"type": "string"}},
                       "required": ["item_id"]}}},
    {"type": "function", "function": {
        "name": "get_policy",
        "description": "Get the content policy. Read it before deciding: the "
                       "label must be based on a specific rule or note in it.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "submit_label",
        "description": "Finish the review by proposing a label. This is the only "
                       "way to finish. A human approves the proposal.",
        "parameters": {"type": "object",
                       "properties": {
                           "label": {"type": "string", "enum": list(LABELS)},
                           "reason": {"type": "string",
                                      "description": "One sentence."},
                           "policy_rule": {"type": "string",
                                           "description": "The policy rule or "
                                           "note this decision rests on."},
                           "confidence": {"type": "number",
                                          "minimum": 0, "maximum": 1}},
                       "required": ["label", "reason", "policy_rule", "confidence"]}}},
]
