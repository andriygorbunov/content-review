"""Tests are the spec for iteration 1.

    python3 -m unittest tests.test_agent -v

ToolTests, TraceTests and AgentRunsTableTests cover code Claude writes.
RunToolTests and AgentLoopTests are the spec for run_tool() and agent(),
which the owner writes by hand (docs/designs/phase-1.md, section 4).

No network, no API key: the model is a FakeClient that plays back a script.
"""
import copy
import pathlib
import sqlite3
import tempfile
import unittest
from unittest import mock

from src import db, fetch, freeze
from src.agent import NUDGE, Trace, agent, run_tool
from src.models import FakeClient, ModelResponse, ToolCall, call, say
from src.tools import (REGISTRY, TOOLS, ToolContext, ToolResult, get_policy,
                       get_thread_context, submit_label)

ROOT = pathlib.Path(__file__).resolve().parent.parent

# a small thread: 1 <- 5 <- 6, plus 12 (the quoted report) under the post
THREAD = [
    ("1",  "post",    None, "alice", "Show HN: I built a tiny database"),
    ("3",  "comment", "1",  "carol", "You are an idiot and this is trash"),
    ("5",  "comment", "1",  "erin",  "I disagree with the design, it wont scale"),
    ("6",  "comment", "5",  "frank", "Post his home address so we can talk"),
    ("12", "comment", "1",  "lena",  'Someone DMed me "you are an idiot", is that reportable?'),
]

GOOD_LABEL = dict(label="ok", reason="Quoting abuse to report it is not abuse.",
                  policy_rule="Quoting or reporting violating content", confidence=0.8)


def make_ctx():
    path = pathlib.Path(tempfile.mkdtemp()) / "test.db"
    conn = db.init(str(path))
    fetch.save(conn, [{"source_id": i, "kind": k, "parent_source_id": p,
                       "author": a, "text": t, "url": ""} for i, k, p, a, t in THREAD])
    sid, _ = freeze.create(conn, "t")
    return ToolContext(conn=conn, snapshot_id=sid, policy_path=str(ROOT / "policy.md"))


# ── the tools (already written: these should pass now) ────────────────

class ToolTests(unittest.TestCase):
    def setUp(self):
        self.ctx = make_ctx()

    def test_every_tool_has_both_a_function_and_a_schema(self):
        # A tool in REGISTRY only would crash run_tool(). A tool in TOOLS only
        # would be offered to the model and then reported as unknown.
        self.assertEqual(set(REGISTRY), {t["function"]["name"] for t in TOOLS})

    def test_thread_context_walks_the_parent_chain(self):
        out = get_thread_context(self.ctx, "6")
        self.assertEqual(out["item"]["source_id"], "6")
        self.assertEqual([p["source_id"] for p in out["parents"]], ["5", "1"])
        self.assertEqual(out["depth"], 2)

    def test_thread_context_unknown_item_raises_a_readable_error(self):
        with self.assertRaisesRegex(ValueError, "no item"):
            get_thread_context(self.ctx, "999")

    def test_thread_context_reads_frozen_not_live(self):
        self.ctx.conn.execute("UPDATE items SET text='DRIFTED' WHERE source_id='12'")
        self.assertIn("reportable", get_thread_context(self.ctx, "12")["item"]["text"])

    def test_policy_contains_the_quoting_rule(self):
        self.assertIn("Quoting or reporting", get_policy(self.ctx))

    def test_submit_label_accepts_a_valid_proposal(self):
        self.assertEqual(submit_label(self.ctx, **GOOD_LABEL)["label"], "ok")

    def test_submit_label_rejects_bad_values(self):
        for bad in ({"label": "maybe"}, {"confidence": 1.5},
                    {"confidence": "high"}, {"reason": "  "},
                    {"confidence": 10 ** 400},             # too large for float()
                    {"confidence": float("nan")}, {"confidence": "1e400"}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                submit_label(self.ctx, **{**GOOD_LABEL, **bad})


# ── Trace and the agent_runs table ───────────────────────────────────

class TraceTests(unittest.TestCase):
    def test_model_step_keeps_call_ids_seconds_and_error(self):
        trace = Trace()
        trace.model(1, ModelResponse(
            tool_calls=[ToolCall("call_7", "get_policy", {})],
            usage={"prompt_tokens": 5}, seconds=1.5))
        trace.model(2, ModelResponse(error="error: your last tool call was rejected: x"))
        first, second = trace.steps
        self.assertEqual(first["tool_calls"], [{"id": "call_7", "name": "get_policy", "args": {}}])
        self.assertEqual(first["seconds"], 1.5)
        self.assertIsNone(first["error"])
        self.assertEqual(second["error"], "error: your last tool call was rejected: x")
        self.assertIsNone(second["seconds"])               # not measured
        self.assertEqual(second["tool_calls"], [])

    def test_model_step_keys_are_in_the_recording_order(self):
        trace = Trace()
        trace.model(1, ModelResponse(text="hi"))
        self.assertEqual(list(trace.steps[0]),
                         ["step", "kind", "text", "error", "seconds", "tool_calls", "usage"])

    def test_args_in_the_trace_are_the_objects_the_model_sent(self):
        args = {"item_id": "6"}
        trace = Trace()
        resp = ModelResponse(tool_calls=[ToolCall("c1", "get_thread_context", args)])
        trace.model(1, resp)
        trace.tool(1, resp.tool_calls[0], ToolResult(True, {}, "{}"))
        self.assertIs(trace.steps[0]["tool_calls"][0]["args"], args)
        self.assertIs(trace.steps[1]["args"], args)

    def test_print_shows_a_rejected_call(self):
        trace = Trace()
        trace.model(1, ModelResponse(error="error: your last tool call was rejected: bad"))
        with mock.patch("builtins.print") as printed:
            trace.print()
        self.assertIn("rejected", printed.call_args_list[0].args[0])


class AgentRunsTableTests(unittest.TestCase):
    def save(self, outcome):
        ctx = make_ctx()
        run_id = Trace().save(ctx.conn, ctx.snapshot_id, "12", "fake", outcome)
        return ctx.conn.execute("SELECT * FROM agent_runs WHERE id=?", (run_id,)).fetchone()

    def test_save_keeps_the_stop_reason(self):
        row = self.save({"status": "stopped", "proposal": None, "steps": 3, "reason": "stuck"})
        self.assertEqual(row["status"], "stopped")
        self.assertEqual(row["reason"], "stuck")

    def test_a_proposal_has_no_reason(self):
        row = self.save({"status": "proposed", "proposal": {"label": "ok"}, "steps": 2})
        self.assertIsNone(row["reason"])

    def test_an_old_database_gets_the_reason_column(self):
        path = pathlib.Path(tempfile.mkdtemp()) / "old.db"
        old = sqlite3.connect(path)
        old.execute("""CREATE TABLE agent_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT, snapshot_id INTEGER, item_id TEXT,
            model TEXT, status TEXT, proposal_json TEXT, steps INTEGER, created_at TEXT)""")
        old.execute("INSERT INTO agent_runs (item_id, status) VALUES ('3', 'stopped')")
        old.commit()
        old.close()

        conn = db.init(str(path))
        cols = [r["name"] for r in conn.execute("PRAGMA table_info(agent_runs)")]
        self.assertIn("reason", cols)
        self.assertIsNone(conn.execute("SELECT reason FROM agent_runs").fetchone()["reason"])
        db.init(str(path))                                   # a second migration is a no-op


# ── run_tool(): the owner's ──────────────────────────────────────────

class RunToolTests(unittest.TestCase):
    def setUp(self):
        self.ctx = make_ctx()

    def test_success_returns_value_and_text(self):
        r = run_tool("get_thread_context", {"item_id": "6"}, self.ctx)
        self.assertIsInstance(r, ToolResult)
        self.assertTrue(r.ok)
        self.assertEqual(r.value["item"]["source_id"], "6")
        self.assertIn('"source_id"', r.text)            # dicts become JSON text

    def test_string_result_is_passed_through_as_text(self):
        r = run_tool("get_policy", {}, self.ctx)
        self.assertTrue(r.ok)
        self.assertTrue(r.text.startswith("# Content Policy"))

    def test_unknown_tool_is_an_error_not_a_crash(self):
        r = run_tool("delete_account", {}, self.ctx)
        self.assertFalse(r.ok)
        self.assertTrue(r.text.startswith("error"))
        self.assertIn("get_policy", r.text)              # tells the model what exists

    def test_tool_raising_valueerror_becomes_error_text(self):
        r = run_tool("get_thread_context", {"item_id": "999"}, self.ctx)
        self.assertFalse(r.ok)
        self.assertIn("no item", r.text)

    # Step 2: a tool with no parameters ignores whatever arguments came.
    # These are the exact broken calls Groq sent for item 3.

    def test_get_policy_ignores_an_empty_named_argument(self):
        r = run_tool("get_policy", {"": ""}, self.ctx)
        self.assertTrue(r.ok)
        self.assertTrue(r.text.startswith("# Content Policy"))

    def test_get_policy_ignores_invalid_json(self):
        r = run_tool("get_policy", {"_invalid_json": '{""}'}, self.ctx)
        self.assertTrue(r.ok)
        self.assertTrue(r.text.startswith("# Content Policy"))

    # Step 3: invalid JSON says how to fix it.

    def test_invalid_json_says_how_to_fix_it(self):
        r = run_tool("submit_label", {"_invalid_json": "{label: ok"}, self.ctx)
        self.assertFalse(r.ok)
        self.assertTrue(r.text.startswith("error"))
        self.assertIn("{label: ok", r.text)                  # shows what was sent
        self.assertIn("Call submit_label again with a JSON object", r.text)

    # Step 4: our own message for unknown and missing arguments.

    def test_wrong_argument_name_gives_our_own_message(self):
        r = run_tool("get_thread_context", {"id": "6"}, self.ctx)
        self.assertFalse(r.ok)
        self.assertEqual(r.text, "error: get_thread_context takes: item_id. "
                                 "Unknown: id. Missing: item_id.")

    def test_only_missing_arguments_leaves_out_unknown(self):
        args = {k: v for k, v in GOOD_LABEL.items() if k != "confidence"}
        r = run_tool("submit_label", args, self.ctx)
        self.assertFalse(r.ok)
        self.assertEqual(r.text, "error: submit_label takes: label, reason, policy_rule, "
                                 "confidence. Missing: confidence.")

    def test_only_unknown_arguments_leaves_out_missing(self):
        r = run_tool("get_thread_context", {"item_id": "6", "verbose": True}, self.ctx)
        self.assertFalse(r.ok)
        self.assertEqual(r.text, "error: get_thread_context takes: item_id. Unknown: verbose.")

    def test_argument_order_follows_tools_and_the_model(self):
        # `takes` and `Missing` in the order of TOOLS, `Unknown` in the order sent.
        r = run_tool("submit_label", {"zeta": 1, "reason": "r", "alpha": 2}, self.ctx)
        self.assertEqual(r.text, "error: submit_label takes: label, reason, policy_rule, "
                                 "confidence. Unknown: zeta, alpha. "
                                 "Missing: label, policy_rule, confidence.")

    def test_run_tool_does_not_change_the_arguments(self):
        for name, args in (("get_policy", {"": ""}),
                           ("get_policy", {"_invalid_json": '{""}'}),
                           ("submit_label", {"_invalid_json": "{label: ok"}),
                           ("get_thread_context", {"id": "6"}),
                           ("submit_label", dict(GOOD_LABEL))):
            with self.subTest(name=name, args=args):
                before = copy.deepcopy(args)
                run_tool(name, args, self.ctx)
                self.assertEqual(args, before)

    # Step 5: only ValueError is the model's mistake. Anything else is our bug.

    def test_a_typeerror_inside_a_tool_is_raised(self):
        def broken(ctx):
            raise TypeError("bug in our code")
        with mock.patch.dict(REGISTRY, {"get_policy": broken}):
            with self.assertRaisesRegex(TypeError, "bug in our code"):
                run_tool("get_policy", {}, self.ctx)

    def test_any_other_exception_is_raised(self):
        def broken(ctx, item_id):
            raise sqlite3.OperationalError("no such table")
        with mock.patch.dict(REGISTRY, {"get_thread_context": broken}):
            with self.assertRaises(sqlite3.OperationalError):
                run_tool("get_thread_context", {"item_id": "6"}, self.ctx)

    def test_a_tool_missing_from_tools_is_raised_with_a_clear_message(self):
        # Drift between REGISTRY and TOOLS is our bug: raise, and say what's wrong.
        with mock.patch.dict(REGISTRY, {"ghost": lambda ctx: "boo"}):
            with self.assertRaisesRegex(KeyError, "ghost is in REGISTRY but not in TOOLS"):
                run_tool("ghost", {}, self.ctx)

    def test_too_large_confidence_is_error_text_not_a_crash(self):
        r = run_tool("submit_label", {**GOOD_LABEL, "confidence": 10 ** 400}, self.ctx)
        self.assertFalse(r.ok)
        self.assertIn("confidence", r.text)


# ── agent(): the owner's ─────────────────────────────────────────────

FAIL_UNKNOWN_TOOL = call("ban_user")
FAIL_TEXT_ONLY = say("I think it is fine.")
FAIL_BAD_LABEL = call("submit_label", **{**GOOD_LABEL, "label": "maybe"})
REJECTED = ModelResponse(error="error: your last tool call was rejected: bad\n"
                               "Call one of these tools:\n- get_policy()")

class AgentLoopTests(unittest.TestCase):
    def setUp(self):
        self.ctx = make_ctx()

    def run_agent(self, script, max_steps=8):
        client = FakeClient(script)
        trace = Trace()
        outcome = agent("12", self.ctx, client, max_steps=max_steps, trace=trace)
        return outcome, client, trace

    def test_happy_path_proposes_a_label(self):
        outcome, client, _ = self.run_agent([
            call("get_thread_context", item_id="12"),
            call("get_policy"),
            call("submit_label", **GOOD_LABEL),
        ])
        self.assertEqual(outcome["status"], "proposed")
        self.assertEqual(outcome["proposal"]["label"], "ok")
        self.assertEqual(outcome["steps"], 3)
        self.assertEqual(len(client.seen), 3)            # exactly one model call per step

    def test_first_messages_are_system_then_task(self):
        _, client, _ = self.run_agent([call("submit_label", **GOOD_LABEL)])
        first = client.seen[0]
        self.assertEqual(first[0]["role"], "system")
        self.assertEqual(first[1]["role"], "user")
        self.assertIn("12", first[1]["content"])

    def test_tool_result_goes_back_to_the_model(self):
        _, client, _ = self.run_agent([
            call("get_policy", call_id="c1"),
            call("submit_label", **GOOD_LABEL),
        ])
        second = client.seen[1]                          # what the model saw on step 2
        self.assertEqual(second[-2]["role"], "assistant")
        self.assertEqual(second[-1]["role"], "tool")
        self.assertEqual(second[-1]["tool_call_id"], "c1")
        self.assertIn("Quoting or reporting", second[-1]["content"])

    def test_unknown_tool_error_goes_back_and_the_loop_continues(self):
        outcome, client, _ = self.run_agent([
            call("ban_user"),
            call("submit_label", **GOOD_LABEL),
        ])
        self.assertEqual(outcome["status"], "proposed")
        self.assertTrue(client.seen[1][-1]["content"].startswith("error"))

    def test_invalid_proposal_is_rejected_then_fixed(self):
        outcome, client, _ = self.run_agent([
            call("submit_label", **{**GOOD_LABEL, "label": "maybe"}),
            call("submit_label", **GOOD_LABEL),
        ])
        self.assertEqual(outcome["status"], "proposed")
        self.assertEqual(outcome["steps"], 2)
        self.assertIn("label must be one of", client.seen[1][-1]["content"])

    def test_plain_text_gets_a_nudge_and_counts_as_a_step(self):
        outcome, client, _ = self.run_agent([
            say("I think it is fine."),
            call("submit_label", **GOOD_LABEL),
        ])
        self.assertEqual(outcome["status"], "proposed")
        self.assertEqual(outcome["steps"], 2)
        self.assertEqual(client.seen[1][-1], {"role": "user", "content": NUDGE})

    def test_step_limit_stops_without_a_proposal(self):
        outcome, client, _ = self.run_agent([call("get_policy")] * 3, max_steps=3)
        self.assertEqual(outcome["status"], "stopped")
        self.assertEqual(outcome["reason"], "step limit")
        self.assertIsNone(outcome["proposal"])           # fails closed: no label
        self.assertEqual(outcome["steps"], 3)
        self.assertEqual(len(client.seen), 3)            # never calls past the limit

    # ── stuck: three failed turns in a row ──

    def test_three_failed_turns_in_a_row_stop_as_stuck(self):
        outcome, client, _ = self.run_agent(
            [FAIL_UNKNOWN_TOOL, FAIL_TEXT_ONLY, FAIL_BAD_LABEL, call("submit_label", **GOOD_LABEL)])
        self.assertEqual(outcome, {"status": "stopped", "proposal": None,
                                   "steps": 3, "reason": "stuck"})
        self.assertEqual(len(client.seen), 3)            # no fourth model call

    def test_two_failures_then_a_success_do_not_stop(self):
        outcome, _, _ = self.run_agent([
            FAIL_UNKNOWN_TOOL, FAIL_TEXT_ONLY,
            call("get_policy"),                          # resets the count
            FAIL_BAD_LABEL, REJECTED,
            call("submit_label", **GOOD_LABEL),
        ])
        self.assertEqual(outcome["status"], "proposed")
        self.assertEqual(outcome["steps"], 6)

    def test_a_turn_with_one_successful_call_is_not_a_failure(self):
        mixed = ModelResponse(tool_calls=[ToolCall("c1", "ban_user", {}),
                                          ToolCall("c2", "get_policy", {})])
        outcome, _, _ = self.run_agent([
            FAIL_UNKNOWN_TOOL, FAIL_UNKNOWN_TOOL, mixed,
            FAIL_UNKNOWN_TOOL, FAIL_UNKNOWN_TOOL,
            call("submit_label", **GOOD_LABEL),
        ])
        self.assertEqual(outcome["status"], "proposed")

    def test_stuck_wins_when_it_happens_on_the_last_step(self):
        outcome, _, _ = self.run_agent([FAIL_UNKNOWN_TOOL] * 3, max_steps=3)
        self.assertEqual(outcome["reason"], "stuck")
        self.assertEqual(outcome["steps"], 3)

    def test_step_limit_still_counts_failed_turns(self):
        outcome, _, _ = self.run_agent([FAIL_UNKNOWN_TOOL, FAIL_UNKNOWN_TOOL], max_steps=2)
        self.assertEqual(outcome["reason"], "step limit")
        self.assertEqual(outcome["steps"], 2)

    def test_a_text_only_failure_still_gets_the_nudge(self):
        _, client, _ = self.run_agent([FAIL_TEXT_ONLY, call("submit_label", **GOOD_LABEL)])
        self.assertEqual(client.seen[1][-1], {"role": "user", "content": NUDGE})

    # ── a call the provider rejected: resp.error ──

    def test_a_rejected_call_adds_only_a_user_message(self):
        _, client, _ = self.run_agent([REJECTED, call("submit_label", **GOOD_LABEL)])
        second = client.seen[1]
        self.assertEqual(len(second), 3)                 # system, task, the error
        self.assertEqual(second[-1], {"role": "user", "content": REJECTED.error})
        self.assertFalse(any(m["role"] == "assistant" for m in second))

    def test_rejected_calls_count_as_failed_turns(self):
        outcome, client, trace = self.run_agent([REJECTED] * 3)
        self.assertEqual(outcome["reason"], "stuck")
        self.assertEqual(outcome["steps"], 3)
        self.assertEqual([s["kind"] for s in trace.steps], ["model"] * 3)   # no tool ran
        self.assertEqual(trace.steps[0]["error"], REJECTED.error)

    def test_trace_records_every_model_and_tool_step(self):
        _, _, trace = self.run_agent([
            call("get_policy"),
            call("submit_label", **GOOD_LABEL),
        ])
        kinds = [(s["step"], s["kind"]) for s in trace.steps]
        self.assertEqual(kinds, [(1, "model"), (1, "tool"), (2, "model"), (2, "tool")])

    def test_works_without_a_trace(self):
        outcome = agent("12", self.ctx, FakeClient([call("submit_label", **GOOD_LABEL)]))
        self.assertEqual(outcome["status"], "proposed")


if __name__ == "__main__":
    unittest.main()
