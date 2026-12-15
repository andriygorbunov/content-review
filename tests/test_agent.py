"""Tests are the spec for iteration 1.

    python3 -m unittest tests.test_agent -v

ToolTests pass already (the tools are written).
RunToolTests and AgentLoopTests fail until you write run_tool() and agent().

No network, no API key: the model is a FakeClient that plays back a script.
"""
import pathlib
import tempfile
import unittest

from src import db, fetch, freeze
from src.agent import NUDGE, Trace, agent, run_tool
from src.models import FakeClient, call, say
from src.tools import ToolContext, ToolResult, get_policy, get_thread_context, submit_label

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
                    {"confidence": "high"}, {"reason": "  "}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                submit_label(self.ctx, **{**GOOD_LABEL, **bad})


# ── run_tool(): yours ────────────────────────────────────────────────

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

    def test_wrong_arguments_become_error_text(self):
        r = run_tool("get_thread_context", {"id": "6"}, self.ctx)   # wrong arg name
        self.assertFalse(r.ok)
        self.assertTrue(r.text.startswith("error"))

    def test_invalid_json_from_the_model_becomes_error_text(self):
        r = run_tool("submit_label", {"_invalid_json": "{label: ok"}, self.ctx)
        self.assertFalse(r.ok)


# ── agent(): yours ───────────────────────────────────────────────────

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
        self.assertIsNone(outcome["proposal"])           # fails closed: no label
        self.assertEqual(outcome["steps"], 3)
        self.assertEqual(len(client.seen), 3)            # never calls past the limit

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
