"""Model adapter tests. No network beyond a small server on localhost.

    python3 -m unittest tests.test_models -v
"""
import http.server
import json
import os
import socket
import threading
import time
import unittest
from unittest import mock

from src import config
from src.agent import Trace, agent
from src.models import (PROVIDERS, FakeClient, ModelError, ModelResponse, OpenAICompatClient,
                        call, client_from_env, request_body)
from src.tools import TOOLS
from tests.test_agent import GOOD_LABEL, make_ctx

# The exact body Groq returned on the first live run (item 3, gpt-oss-20b).
GROQ_TOOL_USE_FAILED = json.dumps({"error": {
    "message": "Failed to parse tool call arguments as JSON",
    "type": "invalid_request_error",
    "code": "tool_use_failed",
    "failed_generation": '{"name": "get_policy", "arguments": {""}"}'}})

# Put together from the source code of Ollama 0.40.26 (phase-1.md, section 4).
OLLAMA_PARSE_ERROR = json.dumps({"error": {
    "message": "error parsing tool call: invalid character '}' after object key",
    "type": "api_error", "param": None, "code": None}})

TOOL_LIST = ("Call one of these tools:\n"
             "- get_thread_context(item_id)\n"
             "- get_policy()\n"
             "- submit_label(label, reason, policy_rule, confidence)")


def groq_rejection(failed_generation=None, message="Failed to call a function"):
    err = {"message": message, "type": "invalid_request_error", "code": "tool_use_failed"}
    if failed_generation is not None:
        err["failed_generation"] = failed_generation
    return json.dumps({"error": err})


def rejected_error(message):
    return f"error: your last tool call was rejected: {message}\n{TOOL_LIST}"


class RejectedCallTests(unittest.TestCase):
    """Each row of the rejection table in phase-1.md, section 4."""

    def recover(self, status, body):
        return OpenAICompatClient._recover_rejected_call(status, body, TOOLS)

    # Row 1: a tool we offer, with arguments that are a JSON object.

    def test_valid_arguments_become_an_ordinary_call(self):
        gen = json.dumps({"name": "submit_label",
                          "arguments": {"label": "ok", "reason": "r", "policy_rule": "p"}})
        resp = self.recover(400, groq_rejection(gen))
        self.assertIsNone(resp.error)
        [c] = resp.tool_calls
        self.assertEqual(c.name, "submit_label")
        self.assertEqual(c.args, {"label": "ok", "reason": "r", "policy_rule": "p"})
        self.assertEqual(list(c.args), ["label", "reason", "policy_rule"])   # order kept

    def test_arguments_as_a_json_string_are_read_too(self):
        gen = json.dumps({"name": "get_thread_context", "arguments": '{"item_id": "3"}'})
        [c] = self.recover(400, groq_rejection(gen)).tool_calls
        self.assertEqual((c.name, c.args), ("get_thread_context", {"item_id": "3"}))

    # Row 2: a tool we offer, with invalid JSON.

    def test_groq_invalid_json_becomes_a_bad_tool_call(self):
        resp = self.recover(400, GROQ_TOOL_USE_FAILED)
        self.assertIsNone(resp.error)
        [c] = resp.tool_calls
        self.assertEqual(c.name, "get_policy")
        self.assertEqual(c.args, {"_invalid_json": '{"name": "get_policy", "arguments": {""}"}'})

    def test_arguments_that_are_not_an_object_fall_to_invalid_json(self):
        gen = json.dumps({"name": "submit_label", "arguments": "null"})
        [c] = self.recover(400, groq_rejection(gen)).tool_calls
        self.assertEqual(c.args, {"_invalid_json": gen})

    def test_a_format_we_have_not_seen_that_names_our_tool(self):
        gen = '<call> "name": "submit_label" label=ok'
        [c] = self.recover(400, groq_rejection(gen)).tool_calls
        self.assertEqual((c.name, c.args), ("submit_label", {"_invalid_json": gen}))

    # Row 3: anything else is an error with no tool call.

    def test_a_tool_we_do_not_offer_is_an_error(self):
        gen = json.dumps({"name": "ban_user", "arguments": {}})
        resp = self.recover(400, groq_rejection(gen, message="tool ban_user not found"))
        self.assertEqual(resp.tool_calls, [])
        self.assertEqual(resp.error, rejected_error("tool ban_user not found"))

    def test_plain_text_is_an_error(self):
        resp = self.recover(400, groq_rejection("I think the comment is fine."))
        self.assertEqual(resp.tool_calls, [])
        self.assertEqual(resp.error, rejected_error("Failed to call a function"))

    def test_unrecoverable_name_is_an_error_not_a_made_up_tool(self):
        for gen in ("garbage", "", None):
            with self.subTest(failed_generation=gen):
                resp = self.recover(400, groq_rejection(gen))
                self.assertEqual(resp.tool_calls, [])
                self.assertTrue(resp.error.startswith("error: your last tool call was rejected"))

    def test_ollama_parse_error_is_an_error(self):
        resp = self.recover(500, OLLAMA_PARSE_ERROR)
        self.assertEqual(resp.tool_calls, [])
        self.assertEqual(resp.error, rejected_error(
            "error parsing tool call: invalid character '}' after object key"))

    def test_the_provider_message_is_cut_at_500_characters(self):
        resp = self.recover(400, groq_rejection("garbage", message="x" * 600))
        self.assertEqual(resp.error, rejected_error("x" * 500))

    # Not a rejected call at all.

    def test_other_errors_are_not_swallowed(self):
        for status, body in ((400, json.dumps({"error": {"code": "invalid_model"}})),
                             (429, GROQ_TOOL_USE_FAILED),          # rate limit stays fatal
                             (400, "not json"),
                             (500, json.dumps({"error": {"message": "out of memory"}})),
                             (400, OLLAMA_PARSE_ERROR)):           # Ollama's is a 500
            with self.subTest(status=status, body=body):
                self.assertIsNone(self.recover(status, body))

    def test_each_recovered_call_gets_a_unique_malformed_id(self):
        a = self.recover(400, GROQ_TOOL_USE_FAILED).tool_calls[0].id
        b = self.recover(400, GROQ_TOOL_USE_FAILED).tool_calls[0].id
        self.assertNotEqual(a, b)
        self.assertTrue(a.startswith("malformed_"))


class RejectedCallInTheLoopTests(unittest.TestCase):
    """The rejection rows driven through agent() and run_tool(): the owner's code."""

    def recover(self, status, body):
        return OpenAICompatClient._recover_rejected_call(status, body, TOOLS)

    def test_the_loop_recovers_from_invalid_json(self):
        broken = self.recover(400, groq_rejection('{"name": "submit_label", "arguments": {label}}'))
        client = FakeClient([broken, call("get_policy"), call("submit_label", **GOOD_LABEL)])
        trace = Trace()
        outcome = agent("3", make_ctx(), client, trace=trace)

        self.assertEqual(outcome["status"], "proposed")
        self.assertEqual(outcome["steps"], 3)
        first_tool = [s for s in trace.steps if s["kind"] == "tool"][0]
        self.assertFalse(first_tool["ok"])                   # logged as a failed call
        self.assertTrue(client.seen[1][-1]["content"].startswith("error"))   # model was told

    def test_a_missing_argument_gets_the_real_error(self):
        gen = json.dumps({"name": "submit_label",
                          "arguments": {"label": "ok", "reason": "r", "policy_rule": "p"}})
        client = FakeClient([self.recover(400, groq_rejection(gen)),
                             call("submit_label", **GOOD_LABEL)])
        outcome = agent("3", make_ctx(), client)
        self.assertEqual(outcome["status"], "proposed")
        self.assertIn("Missing: confidence.", client.seen[1][-1]["content"])

    def test_row_three_rejections_count_as_failed_turns_with_no_made_up_call(self):
        rejections = [self.recover(400, groq_rejection("plain text")),
                      self.recover(400, groq_rejection(json.dumps({"name": "ban_user"}))),
                      self.recover(500, OLLAMA_PARSE_ERROR)]
        client = FakeClient(rejections + [call("submit_label", **GOOD_LABEL)])
        outcome = agent("3", make_ctx(), client)

        self.assertEqual(outcome["status"], "stopped")
        self.assertEqual(outcome["reason"], "stuck")
        for seen in client.seen:
            for m in seen:
                self.assertNotIn("tool_calls", m)
                self.assertNotEqual(m["role"], "tool")
        self.assertEqual(client.seen[1][-1], {"role": "user", "content": rejections[0].error})


class ParseTests(unittest.TestCase):
    """_parse(): arguments that aren't a JSON object count as invalid JSON."""

    def parse(self, arguments, **extra):
        fn = {"name": "get_thread_context", **extra}
        if arguments is not ...:
            fn["arguments"] = arguments
        data = {"choices": [{"message": {"content": None, "tool_calls": [
            {"id": "call_1", "type": "function", "function": fn}]}}]}
        return OpenAICompatClient._parse(data).tool_calls[0]

    def test_a_json_object_string_is_parsed(self):
        c = self.parse('{"item_id": "3", "b": 1}')
        self.assertEqual((c.id, c.args), ("call_1", {"item_id": "3", "b": 1}))
        self.assertEqual(list(c.args), ["item_id", "b"])

    def test_json_that_is_not_an_object_is_invalid(self):
        for raw in ("null", "[1, 2]", "5", '"item_id"', "true"):
            with self.subTest(raw=raw):
                self.assertEqual(self.parse(raw).args, {"_invalid_json": raw})

    def test_broken_json_is_invalid(self):
        self.assertEqual(self.parse('{""}').args, {"_invalid_json": '{""}'})

    def test_arguments_already_parsed_as_an_object_are_accepted(self):
        self.assertEqual(self.parse({"item_id": "3"}).args, {"item_id": "3"})

    def test_arguments_already_parsed_as_anything_else_are_invalid(self):
        for raw in ([1, 2], 5, True):
            with self.subTest(raw=raw):
                self.assertEqual(self.parse(raw).args, {"_invalid_json": json.dumps(raw)})

    def test_no_arguments_means_none(self):
        self.assertEqual(self.parse(...).args, {})
        self.assertEqual(self.parse("").args, {})
        self.assertEqual(self.parse(None).args, {})

    def test_text_and_usage_are_kept_and_nothing_is_measured(self):
        resp = OpenAICompatClient._parse({"choices": [{"message": {"content": "hi"}}],
                                          "usage": {"prompt_tokens": 3}})
        self.assertEqual((resp.text, resp.tool_calls, resp.usage), ("hi", [], {"prompt_tokens": 3}))
        self.assertIsNone(resp.seconds)
        self.assertIsNone(resp.error)


class RequestBodyTests(unittest.TestCase):
    MESSAGES = [{"role": "user", "content": "hi"}]

    def test_everything_but_the_model_name(self):
        self.assertEqual(request_body(self.MESSAGES, TOOLS, None),
                         {"messages": self.MESSAGES, "temperature": 0,
                          "tools": TOOLS, "tool_choice": "auto"})

    def test_reasoning_effort_is_sent_only_when_set(self):
        self.assertEqual(request_body(self.MESSAGES, TOOLS, "low")["reasoning_effort"], "low")
        self.assertNotIn("reasoning_effort", request_body(self.MESSAGES, TOOLS, ""))

    def test_no_tools_sends_no_tool_settings(self):
        body = request_body(self.MESSAGES, [], None)
        self.assertNotIn("tools", body)
        self.assertNotIn("tool_choice", body)


# ── chat() over HTTP ─────────────────────────────────────────────────

class FakeServer:
    """A /chat/completions endpoint on localhost that answers what a test sets."""

    def __init__(self):
        self.status, self.body, self.delay = 200, "{}", 0
        self.requests = []
        server = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers["Content-Length"])
                server.requests.append({"path": self.path, "headers": dict(self.headers),
                                        "body": json.loads(self.rfile.read(length))})
                time.sleep(server.delay)
                payload = server.body.encode()
                try:
                    self.send_response(server.status)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                except (BrokenPipeError, ConnectionResetError):
                    pass                                   # the client timed out

            def log_message(self, *args):
                pass

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}/v1"
        threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.01},
                         daemon=True).start()

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def completion(message, usage=None):
    return json.dumps({"choices": [{"message": message}], "usage": usage or {}})


class ChatTests(unittest.TestCase):
    MESSAGES = [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}]

    def setUp(self):
        self.server = FakeServer()
        self.addCleanup(self.server.stop)
        self.client = OpenAICompatClient(self.server.url, "test-key", "m", reasoning_effort="low")

    def answer(self, status, body, delay=0):
        self.server.status, self.server.body, self.server.delay = status, body, delay

    def test_sends_the_request_body_with_the_model_name(self):
        self.answer(200, completion({"content": "hi"}))
        self.client.chat(self.MESSAGES, TOOLS)
        [req] = self.server.requests
        self.assertEqual(req["path"], "/v1/chat/completions")
        self.assertEqual(req["body"], {"model": "m", **request_body(self.MESSAGES, TOOLS, "low")})
        self.assertEqual(req["headers"]["Authorization"], "Bearer test-key")

    def test_a_reply_is_parsed_and_timed(self):
        self.answer(200, completion(
            {"content": None, "tool_calls": [{"id": "call_1", "type": "function", "function": {
                "name": "get_policy", "arguments": "{}"}}]},
            usage={"prompt_tokens": 10, "completion_tokens": 2}))
        resp = self.client.chat(self.MESSAGES, TOOLS)
        self.assertEqual([(c.id, c.name, c.args) for c in resp.tool_calls],
                         [("call_1", "get_policy", {})])
        self.assertEqual(resp.usage, {"prompt_tokens": 10, "completion_tokens": 2})
        self.assertIsInstance(resp.seconds, float)
        self.assertGreaterEqual(resp.seconds, 0)

    def test_a_rejected_call_comes_back_to_the_model_and_is_timed(self):
        self.answer(400, GROQ_TOOL_USE_FAILED)
        resp = self.client.chat(self.MESSAGES, TOOLS)
        self.assertEqual(resp.tool_calls[0].name, "get_policy")
        self.assertEqual(resp.usage, {})                    # a rejected call has no tokens
        self.assertIsInstance(resp.seconds, float)

    def test_ollama_rejection_comes_back_as_an_error(self):
        self.answer(500, OLLAMA_PARSE_ERROR)
        resp = self.client.chat(self.MESSAGES, TOOLS)
        self.assertEqual(resp.tool_calls, [])
        self.assertTrue(resp.error.startswith("error: your last tool call was rejected: "
                                              "error parsing tool call"))

    def test_the_offered_tools_decide_the_rows(self):
        # A rejected call to a tool we didn't offer in this request is row 3.
        self.answer(400, GROQ_TOOL_USE_FAILED)
        only_submit = [t for t in TOOLS if t["function"]["name"] == "submit_label"]
        resp = self.client.chat(self.MESSAGES, only_submit)
        self.assertEqual(resp.tool_calls, [])
        self.assertEqual(resp.error, "error: your last tool call was rejected: Failed to parse "
                                     "tool call arguments as JSON\nCall one of these tools:\n"
                                     "- submit_label(label, reason, policy_rule, confidence)")

    def test_other_http_errors_are_model_errors(self):
        for status, body in ((500, '{"error": {"message": "out of memory"}}'),
                             (429, '{"error": {"message": "rate limit"}}'),
                             (401, '{"error": {"message": "invalid api key"}}'),
                             (404, '{"error": {"message": "model m not found"}}')):
            with self.subTest(status=status):
                self.answer(status, body)
                with self.assertRaises(ModelError) as caught:
                    self.client.chat(self.MESSAGES, TOOLS)
                self.assertIn(str(status), str(caught.exception))
                self.assertIn(json.loads(body)["error"]["message"], str(caught.exception))

    def test_an_unreadable_reply_is_a_model_error(self):
        for body in ("not json", "{}", '{"choices": []}', "[]"):
            with self.subTest(body=body):
                self.answer(200, body)
                with self.assertRaises(ModelError):
                    self.client.chat(self.MESSAGES, TOOLS)

    def test_a_timeout_is_a_model_error(self):
        self.answer(200, completion({"content": "late"}), delay=1)
        client = OpenAICompatClient(self.server.url, "k", "m", timeout=0.2)
        with self.assertRaises(ModelError):
            client.chat(self.MESSAGES, TOOLS)

    def test_a_server_that_is_down_is_a_model_error(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]                         # free and nobody listening
        client = OpenAICompatClient(f"http://127.0.0.1:{port}/v1", "k", "m")
        with self.assertRaises(ModelError):
            client.chat(self.MESSAGES, TOOLS)

    def test_model_error_is_a_runtime_error(self):
        self.assertTrue(issubclass(ModelError, RuntimeError))

    def test_the_key_is_not_in_a_model_error(self):
        self.answer(401, '{"error": {"message": "invalid api key"}}')
        with self.assertRaises(ModelError) as caught:
            self.client.chat(self.MESSAGES, TOOLS)
        self.assertNotIn("test-key", str(caught.exception))


class ClientSettingsTests(unittest.TestCase):
    def test_the_timeout_is_300_seconds(self):
        self.assertEqual(OpenAICompatClient("http://x/v1", "k", "m").timeout, 300)

    def test_latest_is_removed_from_the_model_name(self):
        c = OpenAICompatClient("http://x/v1", "k", "gpt-oss-20b-16k:latest")
        self.assertEqual((c.model, c.name), ("gpt-oss-20b-16k", "gpt-oss-20b-16k"))
        c = OpenAICompatClient("http://x/v1", "k", "qwen3:8b")
        self.assertEqual(c.name, "qwen3:8b")                   # only a trailing :latest

    def test_fake_client_has_no_reasoning_effort(self):
        self.assertIsNone(FakeClient([]).reasoning_effort)

    def test_a_response_measures_nothing_by_default(self):
        self.assertIsNone(ModelResponse().seconds)
        self.assertIsNone(ModelResponse().error)


class ClientFromEnvTests(unittest.TestCase):
    """Only the variables a test sets: never the owner's .env."""

    def client(self, **env):
        with mock.patch.dict(os.environ, env, clear=True), \
             mock.patch.object(config, "_cache", {}):
            return client_from_env()

    def test_each_provider_has_a_default_model(self):
        groq = self.client(GROQ_API_KEY="k")
        self.assertEqual((groq.name, groq.base_url), ("openai/gpt-oss-20b", PROVIDERS["groq"][0]))
        ollama = self.client(CR_AGENT_PROVIDER="ollama")
        self.assertEqual(ollama.name, "gpt-oss-20b-16k")
        self.assertEqual(ollama.base_url, "http://localhost:11434/v1")

    def test_the_model_can_be_set(self):
        c = self.client(CR_AGENT_PROVIDER="ollama", CR_AGENT_MODEL="gpt-oss-20b-16k:latest")
        self.assertEqual(c.name, "gpt-oss-20b-16k")

    def test_base_url_overrides_the_provider_address(self):
        c = self.client(GROQ_API_KEY="k", CR_AGENT_BASE_URL="http://127.0.0.1:9/v1/")
        self.assertEqual(c.base_url, "http://127.0.0.1:9/v1")
        self.assertEqual(c.api_key, "k")

    def test_reasoning_effort_comes_from_the_environment(self):
        self.assertEqual(self.client(GROQ_API_KEY="k", CR_REASONING_EFFORT="low")
                         .reasoning_effort, "low")
        self.assertIsNone(self.client(GROQ_API_KEY="k").reasoning_effort)

    def test_a_missing_key_is_not_a_model_error(self):
        with self.assertRaises(RuntimeError) as caught:
            self.client()
        self.assertNotIsInstance(caught.exception, ModelError)
        self.assertIn("GROQ_API_KEY", str(caught.exception))

    def test_an_unknown_provider_exits(self):
        with self.assertRaises(SystemExit):
            self.client(CR_AGENT_PROVIDER="openrouter")


if __name__ == "__main__":
    unittest.main()
