"""Model adapter tests. No network.

    python3 -m unittest tests.test_models -v
"""
import json
import unittest

from src.agent import Trace, agent
from src.models import FakeClient, OpenAICompatClient, call
from tests.test_agent import GOOD_LABEL, make_ctx

# The exact body Groq returned on the first live run (item 3, gpt-oss-20b).
GROQ_TOOL_USE_FAILED = json.dumps({"error": {
    "message": "Failed to parse tool call arguments as JSON",
    "type": "invalid_request_error",
    "code": "tool_use_failed",
    "failed_generation": '{"name": "get_policy", "arguments": {""}"}'}})


class ToolUseFailedTests(unittest.TestCase):
    def recover(self, status, body):
        return OpenAICompatClient._recover_tool_use_failed(status, body)

    def test_groq_tool_use_failed_becomes_a_bad_tool_call(self):
        resp = self.recover(400, GROQ_TOOL_USE_FAILED)
        self.assertEqual(len(resp.tool_calls), 1)
        c = resp.tool_calls[0]
        self.assertEqual(c.name, "get_policy")                # name recovered
        self.assertIn("_invalid_json", c.args)               # marked as broken

    def test_unrecoverable_name_still_becomes_a_call(self):
        body = json.dumps({"error": {"code": "tool_use_failed",
                                     "failed_generation": "garbage"}})
        self.assertEqual(self.recover(400, body).tool_calls[0].name, "unknown_tool")

    def test_other_errors_are_not_swallowed(self):
        self.assertIsNone(self.recover(400, json.dumps({"error": {"code": "invalid_model"}})))
        self.assertIsNone(self.recover(429, GROQ_TOOL_USE_FAILED))     # rate limit stays fatal
        self.assertIsNone(self.recover(400, "not json"))

    def test_each_recovered_call_gets_a_unique_id(self):
        a = self.recover(400, GROQ_TOOL_USE_FAILED).tool_calls[0].id
        b = self.recover(400, GROQ_TOOL_USE_FAILED).tool_calls[0].id
        self.assertNotEqual(a, b)

    def test_the_loop_recovers_from_it(self):
        """End to end: the malformed call goes back as an error, the model fixes it."""
        broken = self.recover(400, GROQ_TOOL_USE_FAILED)
        client = FakeClient([broken, call("get_policy"), call("submit_label", **GOOD_LABEL)])
        trace = Trace()
        outcome = agent("3", make_ctx(), client, trace=trace)

        self.assertEqual(outcome["status"], "proposed")
        self.assertEqual(outcome["steps"], 3)
        first_tool = [s for s in trace.steps if s["kind"] == "tool"][0]
        self.assertFalse(first_tool["ok"])                   # logged as a failed call
        self.assertTrue(client.seen[1][-1]["content"].startswith("error"))   # model was told


if __name__ == "__main__":
    unittest.main()
