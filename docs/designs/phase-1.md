# Phase 1: Agent robustness, record and replay

**Status:** approved by the owner on Dec 30, 2026, after the [goldfish checks](../../.claude/skills/goldfish/SKILL.md).

This doc covers components 1 and 2 of the [platform design](DESIGN.md), built in one pull request. The goals, rules and metrics are there and aren't repeated here. Decisions D1 to D10 are also defined there. "The owner" is the person who maintains this repository.

## 1. The problem

Before we can measure the agent, it has to finish its runs, and we have to be able to repeat them. Today it does neither reliably.

- **It gets stuck.** In the first live runs, on Groq, the model couldn't call `get_policy` on item 3, because that tool takes no arguments. One run sent invalid JSON, `{""}`, and Groq rejected it. The next sent `{"": ""}`, which is valid JSON with an argument that doesn't exist, and repeated it until the step limit. For that second case, the error doesn't say what the tool accepts, and nothing notices that every call is failing.
- **A run can't be repeated.** The snapshot fixes the comments, but each run asks a live model. Even at temperature 0, five runs on the same item gave the same label with differently worded reasons. CI has no key, so it can't run the agent at all. The trace in `agent_steps` shows what happened, but nothing can play it back, and the database isn't in git.

**When this phase is done,** you can record a run on your Mac with one command, and anyone can replay it with no model, network or key. CI replays it on every push.

**Not in this phase:** scoring the agent, sending unsure comments to a person, and changing the system prompt.

## 2. Use cases

| # | Who | What they do | What they get |
|---|---|---|---|
| 1 | Owner, with a model running | `agent-run` on one item | A proposal with a reason, or a stopped run with a reason. The trace is in `review.db`. |
| 2 | Owner, with a model running | `agent-run --record`, then commit the file | The same live run, also saved as JSON that anyone can replay |
| 3 | Anyone who clones the repo | Seeds and freezes the demo data, then runs `agent-replay` | The same steps and result, with no key |
| 4 | CI, on every push | Unit tests, the full path with a fake model server, and a replay of the committed recordings | Green only if every result matches |
| 5 | Owner, improving the agent | Changes the prompt, the policy or a tool | The replay fails with "record again". Record, review the new answers in the diff, commit. |
| 6 | Anyone, when something goes wrong | The model is stuck, or it is down | A stopped run or a clear error, and never a guessed label |

## 3. How it works

### Data flow

Recording and replaying use the same agent loop and the same tools. Only the source of the model's answers changes.

**Record, on the owner's Mac**

```mermaid
flowchart LR
  D[("frozen data<br/>policy.md")] --> T["tools<br/>run_tool()"]
  T <--> A["agent loop<br/>agent()"]
  A <--> RC["RecordingClient"]
  RC <--> LM["live model<br/>Ollama"]
  RC --> FILE[("data/recordings/<br/>JSON in git")]
  A --> DB[("review.db<br/>trace, as today")]

  classDef exists fill:#d9ead3,stroke:#38761d,color:#1b3d12
  classDef planned fill:#fff2cc,stroke:#b45f06,color:#5c3003,stroke-dasharray:5 4
  class D,T,A,LM,DB exists
  class RC,FILE planned
```

**Replay, in CI or on any computer**

```mermaid
flowchart LR
  D[("frozen data<br/>policy.md")] --> T["tools<br/>really run"]
  T <--> A["agent loop<br/>same code"]
  A <--> PC["ReplayClient"]
  FILE[("data/recordings/<br/>JSON in git")] --> PC
  A --> OK["same steps and result:<br/>pass"]
  PC --> BAD["request changed:<br/>fail, record again"]

  classDef exists fill:#d9ead3,stroke:#38761d,color:#1b3d12
  classDef planned fill:#fff2cc,stroke:#b45f06,color:#5c3003,stroke-dasharray:5 4
  class D,T,A exists
  class PC,FILE,OK,BAD planned
```

Green exists today. Yellow is new.

### One turn of a replay

```mermaid
sequenceDiagram
  participant L as agent loop
  participant P as ReplayClient
  participant F as recording
  participant T as run_tool()
  L->>P: chat(messages, tools)
  P->>F: next recorded turn
  P->>P: compare the request's fingerprint
  alt fingerprint differs
    P-->>L: ReplayMismatch, naming the part that changed
  else same
    P-->>L: the recorded answer
    L->>T: run the tool for real
    T-->>L: result, which goes into the next request
  end
```

The tool result becomes part of the next request, so a changed tool result changes the next fingerprint. That is why we don't need to replay tool results separately.

`ReplayClient` rebuilds each answer from the recorded step: the text, the tool calls with their ids, the error, the token counts and the seconds. The ids must be the recorded ones, because they appear in the next request.

**The data has to match too.** Tool results contain the comment text, so a replay needs a snapshot with the same comments. We record from a fresh database filled by `seed_demo.py`, and CI fills its own the same way. The snapshot's name and id don't matter. The recording stores a hash of the item and its parent comments, which is checked first. If it differs, the error says that the comment has changed, and gives both possible fixes: start from a fresh seed, or record again if the seed was changed on purpose. If the model looked up some other item that changed, the error is the ordinary "messages changed" one.

### What makes a replay fail

| Change | Replay |
|---|---|
| Renaming a function, tidying code, changing the report | Passes |
| A tool's output, an error message the model saw, or the loop's behavior | Fails |
| The prompt, the tool descriptions, or any setting our code sends, such as temperature or `tool_choice` | Fails |
| `policy.md`, if the agent read it in that run | Fails |
| The model name or reasoning effort in `.env` | Passes. Both come from the recording. |
| The comments in the snapshot | Fails, and says that the data differs |

A failed replay means "this changed", not "this got worse". Whether it got better or worse is measured in phases 2 and 3.

### When the agent stops

```mermaid
flowchart LR
  M["model turn"] --> C{"did any tool<br/>call succeed?"}
  C -->|"yes, submit_label"| P["proposed"]
  C -->|"yes, another tool"| R["failed turns = 0"] --> N{"steps left?"}
  C -->|"no"| F["failed turns + 1"] --> S{"three in a row?"}
  S -->|yes| X["stopped: stuck"]
  S -->|no| N
  N -->|yes| M
  N -->|no| Y["stopped: step limit"]
```

A turn fails when no tool call in it succeeds. That includes a turn with only text, and a `submit_label` that was rejected. After a text-only turn, the agent still sends the `NUDGE` message, as today. Three gives the model two chances to correct itself. A model that keeps making successful but useless calls is stopped only by the step limit.

## 4. Changes by file

### `src/agent.py`

**`run_tool(name, args, ctx)`, written by the owner.** The steps, in order:

1. An unknown tool is an error that lists the tools, as today.
2. If the tool has no parameters in `TOOLS`, ignore whatever arguments came and run it. This is the fix for item 3 on Groq. On Ollama it covers only valid JSON, because Ollama doesn't say which tool an invalid call was for. The arguments can't mean anything, so there's nothing to reject.
3. Invalid JSON is an error that says how to fix it, as today.
4. Compare the argument names with `TOOLS`. If any are unknown or missing, return our own message, for example: `error: get_thread_context takes: item_id. Unknown: id. Missing: item_id.` An empty `Unknown` or `Missing` part is left out. `takes` and `Missing` follow the order in `TOOLS`, and `Unknown` follows the order the model sent. Types aren't checked here, because each tool checks its own values.
5. Run the tool. A `ValueError` becomes error text, as today. Any other exception is a bug in our code, so it is raised and not shown to the model. That includes a `TypeError` from inside a tool. `agent-run` then crashes with the normal traceback, and saves neither a trace nor a recording. The docstring says "must NEVER raise" today, so it needs to change too, and so does the line that says record and replay plugs in here.

`run_tool()` must not change `args` itself. The trace holds the same object, so the recording would no longer show what the model sent.

Step 4 replaces Python's own `TypeError` text. That text differs between Python versions, so a recording from a Mac could fail in CI.

**`agent(...)`, written by the owner.** Add `MAX_FAILED_TURNS = 3` and the stop shown above. The result has the same shape as today, with `reason` set to `"stuck"` and `steps` set to the step it stopped on. `MAX_STEPS` still counts every turn, so the two limits are independent. The messages after a turn depend on what came back:

| The turn | What `agent()` adds to the messages |
|---|---|
| Has tool calls | The assistant message, then one tool message per call, as today |
| Only text | The assistant message, then `NUDGE` as a user message, as today |
| Has `resp.error` | Only a user message with `resp.error`. There is no assistant message, because the provider rejected it and an empty one tells the model nothing. |

The next section says where `resp.error` comes from.

**`Trace`.** `model()` also saves each tool call's `id`, and the response's `seconds` and `error`. `save()` also saves the stop reason.

### `src/models.py`

- `ModelResponse` gets `seconds`, measured around the HTTP call in `OpenAICompatClient.chat()`. The first call to a local model includes loading it, and a rejected call has no token counts. The P2 cost and latency metrics will have to allow for both.
- `_parse()` treats arguments that aren't a JSON object as invalid JSON. Today `null` crashes `run_tool()`. If a provider sends the arguments already parsed, `_parse()` accepts an object, and anything else counts as invalid JSON. Today that crashes.
- `ModelError`, a kind of `RuntimeError`, is a new exception for a model that can't be reached, times out, returns an HTTP error or sends an unreadable reply. A missing API key isn't a `ModelError`. It stays the `RuntimeError` that `config.require()` raises before the run starts. The timeout goes from 60 to 300 seconds for every provider, because a local model is slow to load the first time.
- **A tool call that the provider rejects goes back to the model as a mistake it can fix.** Groq answers with HTTP 400 and the code `tool_use_failed`. It uses that code for invalid JSON, for valid JSON that breaks the tool's schema, for a tool that doesn't exist, and for plain text where it expected a call. Ollama answers with HTTP 500 and `error parsing tool call`, and doesn't name the tool. The client handles them in this order:

  | What we can read from the rejection | What the client returns |
  |---|---|
  | A tool we offer, with arguments that are a JSON object | An ordinary tool call. `run_tool()` then gives the real error, such as `Missing: confidence.` |
  | A tool we offer, with invalid JSON | A tool call marked as invalid JSON, as today |
  | Anything else, including every Ollama rejection | No tool call, and `ModelResponse.error`: the provider's message, then each tool with its arguments |

  **How to tell the rows apart.** Read Groq's `failed_generation` as JSON with a `name` and `arguments`. `arguments` can be an object, or a JSON string that parses to one. If that works and we offer the tool, it is the first row. If not, look for `"name": "..."` in the text, as today. If we offer that tool, it is the second row, and `_invalid_json` holds the whole generation, as today. Everything else is the third row, including an empty or missing `failed_generation`. So a format we haven't seen ends up in the second row if it names one of our tools that way, and in the third if it doesn't. Both give the model something it can act on. Rejected calls keep today's `malformed_N` ids.

  **The text of `ModelResponse.error`,** with the provider's message cut at 500 characters and the tools and arguments in the order of `TOOLS`:

  ```
  error: your last tool call was rejected: <the provider's message>
  Call one of these tools:
  - get_thread_context(item_id)
  - get_policy()
  - submit_label(label, reason, policy_rule, confidence)
  ```

  **Ollama's rejection** is recognized by HTTP 500 and `error parsing tool call` anywhere in the body. We haven't seen a real one, so the test uses this body, put together from the source code of version 0.40.26:

  ```json
  {"error": {"message": "error parsing tool call: invalid character '}' after object key", "type": "api_error", "param": null, "code": null}}
  ```

  Today the third row becomes a call to a made-up `unknown_tool`. That can't work on Groq: it is reported to check the tool names in earlier messages too, so it would reject every request after that one. Any other HTTP error is a `ModelError`.
- `request_body(messages, tools, reasoning_effort)` builds everything we send except the model name. The client and the fingerprint both use it, so a new setting can't be left out of the fingerprint. As today, `reasoning_effort` is sent only when it is set.
- `PROVIDERS` gets a default model for each provider: `openai/gpt-oss-20b` for Groq, as today, and `gpt-oss-20b-16k` for Ollama.
- `:latest` is removed from the end of a model name, because Ollama treats `gpt-oss-20b-16k` and `gpt-oss-20b-16k:latest` as the same model.
- `CR_AGENT_BASE_URL` overrides the provider's address. The full-path test needs it.

### `src/replay.py`, new

| Name | What it does |
|---|---|
| `fingerprint(body)` | Takes the result of `request_body()` and returns four short hashes: `system` is the first message, `messages` is the rest, `tools` is the tool list, and `settings` is everything else: today `temperature`, `tool_choice` and `reasoning_effort`. Each is the first 16 characters of SHA-256 of JSON with sorted keys, like `db.content_hash()`. Four instead of one, so an error can say what changed. |
| `RecordingClient(client)` | Passes each call to the real client and keeps the fingerprint of each request. |
| `ReplayClient(recording)` | Returns the recorded answers in order. Raises `ReplayMismatch` if a fingerprint differs, or if the agent asks for more turns than were recorded. It can't notice turns that never happen, so `check()` does that. |
| `data_hash(ctx, item_id)` | The same kind of hash, of the full JSON that `get_thread_context` returns: every field of the item and its parents. |
| `save(folder, client, trace, ctx, item_id, max_steps, outcome)` | Writes the recording and returns its path. |
| `load(path)` | Reads a recording, and rejects a format version it doesn't know. |
| `check(recording, ctx)` | Compares the data hash first. Runs the agent with a `ReplayClient`, then compares the result with the recording: the number of steps, each tool step (name, arguments, `ok` and result text), and the outcome. The model steps come from the recording, so there is nothing to compare in them. |

In a replay, the reasoning effort comes from the recording, so `CR_REASONING_EFFORT` is ignored. Every other setting comes from our code, because the replay calls `request_body()` too. The model name isn't in the fingerprint. It only picks the folder.

**`save()` keeps the order of keys and doesn't sort them.** Tool call arguments are sent back to the model as text, so a different order would change the next request.

**The recording** is the trace we already save, plus the fingerprints. There is one file per item and model: `data/recordings/<model>/<item>.json`, with `/` and `:` in the model name replaced by `-`.

```json
{
  "format": 1,
  "item_id": "3",
  "data": "…",
  "model": "gpt-oss-20b-16k",
  "reasoning_effort": null,
  "max_steps": 8,
  "recorded_at": "2027-01-02T18:00:00+00:00",
  "steps": [
    {"step": 1, "kind": "model", "text": null, "error": null, "seconds": 4.2,
     "tool_calls": [{"id": "call_1", "name": "get_policy", "args": {}}],
     "usage": {"prompt_tokens": 512, "completion_tokens": 20},
     "request": {"settings": "…", "system": "…", "messages": "…", "tools": "…"}},
    {"step": 1, "kind": "tool", "name": "get_policy", "args": {}, "ok": true, "result": "# Content Policy (v1) …"}
  ],
  "outcome": {"status": "proposed", "proposal": {"label": "violating", "…": "…"}, "steps": 3}
}
```

It never contains the API key, request headers or the server's address. A stopped run is recorded like any other. Recording an item again replaces its file, and git shows the difference.

### `src/cli.py`

- `agent-run --record` saves a recording after the run. `--recordings` changes the folder from the default `data/recordings/`, which tests use. `agent-replay` has the same option.
- `--record` refuses to run unless every item in the snapshot matches a row in `seed_demo.py`: id, author and text. This keeps real Hacker News comments out of the repository, and also catches a snapshot made after `demo-drift` changed the text.
- `agent-run` and `agent-replay` check that the item and `policy.md` exist before they start.
- If the model fails, `agent-run` prints the error, saves the trace so far with status `failed`, the step whose model call failed and the error as the reason, writes no recording and exits with 1. If the API key is missing, it prints how to set it and exits with 1, and saves nothing.
- A stopped run exits with 0, whether it was stuck or reached the step limit. It is a valid result, not a failed command.
- `agent-replay --snapshot <name>` replays every recording, and `--item` or `--model` narrows it down. `--model` takes the real name, such as `openai/gpt-oss-20b`, and the command turns it into the folder name. It prints one `PASS` or `FAIL` line per recording, with the reason for a failure, and carries on to the next one. It exits with 1 if anything differs, or if there was nothing to replay. It saves nothing to the database.

### Other files

| File | Change |
|---|---|
| `src/db.py` | Add a `reason` column to `agent_runs`, through `_migrate()`. Add `failed` to the comment that lists the statuses. |
| `src/tools.py` | `submit_label` rejects a number too large for `float()`. Today that crashes the run. |
| `seed_demo.py` | Move the script into `main()`, so `cli.py` can import its rows without running it. All commands already run from the repository root, so the import works. Phase 2 decides where the 300 new comments live, and updates this check if it isn't here. |
| `ollama/Modelfile`, new | `gpt-oss:20b` with a 16k context, created as `gpt-oss-20b-16k`. Ollama gives smaller GPUs a 4k context by default, and its OpenAI-style API can't change that per request. |
| `data/recordings/`, new | Items 3, 12 and 15, recorded on the owner's Mac. |
| `.env.example` | Add `GROQ_API_KEY`, `CR_AGENT_PROVIDER`, `CR_AGENT_MODEL`, `CR_AGENT_BASE_URL` and `CR_REASONING_EFFORT`. Keep `ANTHROPIC_API_KEY`, which `LLMLabeler` still reads. Correct the header, which mentions only the old LLM labeler, and the note on `CR_DB`, which works only as an environment variable and not in `.env`. |
| `.github/workflows/evals.yml` | Add two steps and keep the existing gates: the unit tests first, and `agent-replay --snapshot ci` last, with the same `CR_DB` as the other steps. |
| `demo/4_agent.sh`, new | The live check in section 5, with its own temporary database. It runs `ollama create` if the model is missing. It skips Groq if there is no key and says so, and records into `data/recordings/`. |
| `README.md` in the root, `src/`, `tests/`, `data/` and `demo/`, and the `verify` skill | Describe the new files and commands. The root `README.md` gets a short section on replaying a run, and `DESIGN.md` marks both components `built`. The `verify` skill's live check changes to match section 5. |

`RecordingClient` reads `name` and `reasoning_effort` from the client it wraps, so `FakeClient` gets `reasoning_effort = None`. `ModelResponse.seconds` is `None` unless it was measured.

**Privacy:** the repository is public, and a recording contains the full comment and its author. That is why `--record` accepts only the seed data.

## 5. Testing

The tests are written before the code.

| Level | Where | What it proves |
|---|---|---|
| Unit | `tests/test_agent.py`, `test_models.py`, `test_replay.py` | Each rule in section 4 |
| Full path | `tests/test_end_to_end.py` | The real commands work together, with no real model |
| Real recordings | CI | Our code still behaves as it did with the real model |
| Live | `demo/4_agent.sh`, on the owner's Mac | The real model finishes |

**Unit tests to add**

- `get_policy` works with `{"": ""}` and with invalid JSON.
- Unknown and missing arguments give our own message, and `null` arguments don't crash.
- Three failed turns in a row stop as `stuck`. Two failures and then a success don't.
- The invalid JSON error tells the model how to fix it. The message exists today, but no test checks its text.
- `test_the_loop_recovers_from_it` uses a broken `get_policy` call, which now succeeds. Change it to a tool that takes arguments.
- Each row of the rejection table: a missing `confidence` gives `Missing: confidence.`, and an unknown tool, plain text and Ollama's error each come back as `error`, count as a failed turn, and leave no made-up tool call in the messages. Other HTTP errors become a `ModelError`.
- `test_unrecoverable_name_still_becomes_a_call` expects `unknown_tool`. Change it to expect `error`.
- A recorded run replays to the same steps and outcome, for both a proposal and a stopped run.
- Changing the prompt, the policy, a tool description, the temperature or `tool_choice` raises `ReplayMismatch`, and the message names the part that changed.
- Changing the comment's text gives the "data differs" error instead.
- A rejected `submit_label` followed by a second try still replays after `save()` and `load()`. This protects the key order.
- `--record` refuses a snapshot with a comment that isn't in the seed, or whose text differs from it.
- A replay that needs more or fewer turns than were recorded fails.

**The full path test** starts a small fake model server inside the test, using only the standard library, and points `CR_AGENT_BASE_URL` at it. It uses the `groq` provider with a made-up key, because Ollama has no key that could leak. It copies the code, `seed_demo.py`, `policy.md` and `data/` into a temporary folder and runs there, with a clean environment that holds only the variables it sets. So it can't read the owner's `.env` or change a tracked file. Then it calls the real commands:

1. Seed, freeze, and `agent-run --record`, each as a subprocess, with `CR_DB` and `--recordings` in a temporary folder.
2. Shut the server down.
3. `agent-replay` passes with the same result.
4. The API key used in the test doesn't appear in the recording.
5. Change one recorded fingerprint, and `agent-replay` exits with 1.
6. With the server still down, `agent-run` prints a clear error and exits with 1.

**The live check, before any changes** (Dec 30, 2026). The failure was seen on Groq, so we checked whether it also happens on Ollama. With today's code, `gpt-oss-20b-16k` on Ollama 0.40.26 finished item 3 in five runs out of five, each in 3 steps and about 6 seconds. It called `get_policy` with `{}`, as it should. The model used 12 GB, all on the GPU.

So item 3 doesn't get stuck on Ollama. Five runs on one item don't show that broken calls never happen there. If they turn out to be common on the 300 comments in phase 2, the first thing to try is giving `get_policy` an argument the model can fill in.

**The live check, after the changes**

1. Run item 3 five times on Groq, where it got stuck, and five times on Ollama.
2. Record items 3, 12 and 15 on Ollama from a fresh seeded database, then replay them.

The unit tests prove the fix, using the exact broken calls from Groq. The live runs only show that the real model now finishes. At temperature 0 the runs may be nearly identical, so five clean runs aren't strong evidence.

## 6. Decisions and alternatives

| Alternative | Why not |
|---|---|
| Give `get_policy` an optional `section` argument | The policy is only 14 lines, and the agent could miss a rule by reading only part of it. |
| Put the policy in the system prompt | It would avoid the failing call, but the trace would no longer show whether the agent looked at the policy. |
| Stop only when the same call with the same arguments repeats | A model that changes its broken arguments each time would still use up every step. |
| Record tool results and replay them too | Our tools only read frozen data, so running them for real also tests them. |
| Build `lookup_author` now | It is the only tool that needs live data, and a label shouldn't depend on who wrote the comment. |
| Compare the seed only by id before recording | Hacker News also has items 1 to 18, so ids alone don't prove that a comment is ours. |
| Pin a copy of the policy in the recording | Someone could change the policy, and CI would keep passing on decisions made under the old one. |
| Store a hash of the whole snapshot in the recording | Adding 300 comments in phase 2 would invalidate every recording, even though those comments didn't change. We hash only the item and its parents. |
| Handle model names that map to the same folder | It takes two models whose names differ only in `/`, `:` and `-`. |
| One recording file per request | A run would be spread over many files, which is hard to review in a diff. |

**The cost we accept:** a change to the prompt, the tools or the policy keeps CI red until the owner records again. Otherwise CI would pass on answers to an old prompt. In this phase that means three items. In phases 2 and 3 it means up to 300, or about 30 minutes for each model at the speed we measured, and changes are frequent while we improve the agent. Two rules keep that manageable:

- **Experiments stay out of git.** They are recorded into another folder with `--recordings`, and scored there. Only the version we keep is committed to `data/recordings/`.
- **Scoring reads the saved outcome,** so comparing two versions never needs to replay the old one. An old recording can't be replayed after the prompt changes, and doesn't have to be.

The same `--recordings` option lets us record one version twice. Phases 2 and 3 decide how those folders are organized.

**What a replay can't see:** a hosted provider that changes a model under the same name. Only a new recording would show it.

## 7. Build order

The work is split. "Claude" is the AI assistant that builds everything the owner doesn't write by hand. The pull request stays a draft until step 5 is done.

| Step | Who | What | Then |
|---|---|---|---|
| 1 | Claude | Robustness tests, then the changes in `models.py`, `db.py`, `tools.py` and `Trace` | Stop. The tests for `run_tool()` and `agent()` still fail, and that is expected. |
| 2 | Owner | `run_tool()` and `agent()`, by hand, until those tests pass | Claude may review them, but doesn't write them or offer a finished version. |
| 3 | Claude | Replay tests, `seed_demo.py`, `replay.py`, the commands, the full path test, `ollama/Modelfile` and `demo/4_agent.sh` | Stop. Everything passes without a real model. |
| 4 | Owner | Runs `demo/4_agent.sh` on the Mac and commits the three recordings | |
| 5 | Claude | CI, `.env.example`, READMEs and the `verify` skill, then the harsh review | The owner reviews and merges. |

`agent-replay` is added to CI only in step 5, when the recordings are there. So CI is never red just because there is nothing to replay.

### Done when

- [ ] Every test above passes in CI, with no key.
- [ ] Item 3 finishes with a proposal five times in a row, both on Groq and on Ollama.
- [ ] Items 3, 12 and 15 are recorded, and CI replays them.
- [ ] Changing the system prompt without recording again makes CI fail.

### To check during the live run

- Does the model get stuck on Groq after the changes? If so, the first thing to try is sending its reasoning text back to it. The adapter drops that text today.
