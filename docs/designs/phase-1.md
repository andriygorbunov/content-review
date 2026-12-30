# Phase 1: Agent robustness, record and replay

**Status:** proposed, waiting for the goldfish checks and the owner's approval. No code until then.

This doc covers components 1 and 2 of the [platform design](DESIGN.md), built in one pull request. The goals, rules and metrics are there and aren't repeated here. Decisions D1 to D10 are also defined there.

## 1. The problem

Before we can measure the agent, it has to finish its runs, and we have to be able to repeat them. Today it does neither reliably.

- **It gets stuck.** On item 3, the model kept sending `{"": ""}` to `get_policy`, which takes no arguments, until the step limit. The error never said which arguments the tool accepts, and nothing noticed that every call was failing.
- **A run can't be repeated.** The snapshot fixes the comments, but each run asks a live model. CI has no key, so it can't run the agent at all. The trace in `agent_steps` shows what happened, but nothing can play it back, and the database isn't in git.

**When this phase is done,** you can record a run on your Mac with one command, and anyone can replay it with no model, network or key. CI replays it on every push.

**Not in this phase:** scoring the agent, sending unsure comments to a person, and changing the system prompt.

## 2. Use cases

| # | Who | What they do | What they get |
|---|---|---|---|
| 1 | Owner, with a model running | `agent-run` on one item | A proposal with a reason, or a stopped run with a reason. The trace is in `review.db`. |
| 2 | Owner, with a model running | `agent-run --record`, then commit the file | The same live run, also saved as JSON that anyone can replay |
| 3 | Anyone who clones the repo | `agent-replay` | The same steps and result, with no key |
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

### What makes a replay fail

| Change | Replay |
|---|---|
| Renaming a function, tidying code, changing the report | Passes |
| A tool's output, an error message the model saw, or the loop's behavior | Fails |
| The prompt, the tool descriptions, a setting in our code such as temperature | Fails |
| `policy.md`, if the agent read it in that run | Fails |
| The model name in `.env` | Passes. The model name comes from the recording. |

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

A turn fails when no tool call in it succeeds. That includes a turn with only text, and a `submit_label` that was rejected. Three gives the model two chances to correct itself.

## 4. Changes by file

### `src/agent.py`

**`run_tool(name, args, ctx)`, written by the owner.** The steps, in order:

1. An unknown tool is an error that lists the tools, as today.
2. If the tool has no parameters in `TOOLS`, ignore whatever arguments came and run it. This is the fix for item 3. The arguments can't mean anything, so there's nothing to reject.
3. Invalid JSON is an error that says how to fix it, as today.
4. Compare the argument names with `TOOLS`. If any are unknown or missing, return our own message, for example: `error: get_thread_context takes: item_id. Unknown: id. Missing: item_id.`
5. Run the tool. A `ValueError` becomes error text, as today. Any other exception is a bug in our code, so it is raised and not shown to the model.

Step 4 replaces Python's own `TypeError` text. That text differs between Python versions, so a recording from a Mac could fail in CI.

**`agent(...)`, written by the owner.** Add `MAX_FAILED_TURNS = 3` and the stop shown above. The result has the same shape as today, with `reason` set to `"stuck"` and `steps` set to the step it stopped on.

**`Trace`.** `model()` also saves each tool call's `id` and the call's `seconds`. `save()` also saves the stop reason.

### `src/models.py`

- `ModelResponse` gets `seconds`, measured around the HTTP call in `OpenAICompatClient.chat()`.
- `_parse()` treats arguments that aren't a JSON object as invalid JSON. Today `null` crashes `run_tool()`.
- `ModelError` is a new exception for a model that can't be reached, times out, returns an HTTP error or sends an unreadable reply. The timeout goes from 60 to 300 seconds, because a local model is slow to load the first time.
- `TEMPERATURE = 0` becomes a named constant, so a replay can compare it.
- `PROVIDERS` gets a default model for each provider: `openai/gpt-oss-20b` for Groq, as today, and `gpt-oss-20b-16k` for Ollama.
- `CR_AGENT_BASE_URL` overrides the provider's address. The full-path test needs it.

### `src/replay.py`, new

| Name | What it does |
|---|---|
| `fingerprint(settings, messages, tools)` | Returns four short hashes: `settings`, `system`, `messages` and `tools`. Each is SHA-256 of JSON with sorted keys. Four instead of one, so an error can say what changed. |
| `RecordingClient(client)` | Passes each call to the real client and keeps the fingerprint of each request. |
| `ReplayClient(recording)` | Returns the recorded answers in order. Raises `ReplayMismatch` if a fingerprint differs, or if the agent asks for more turns than were recorded. |
| `save(folder, client, trace, item_id, max_steps, outcome)` | Writes the recording and returns its path. |
| `load(path)` | Reads a recording, and rejects a format version it doesn't know. |
| `check(recording, ctx)` | Runs the agent with a `ReplayClient`, then compares every step and the outcome with the recording. |

`settings` holds the temperature and the reasoning effort. In a replay, the temperature comes from our code and the reasoning effort from the recording.

**The recording** is the trace we already save, plus the fingerprints. There is one file per item and model: `data/recordings/<model>/<item>.json`, with `/` and `:` in the model name replaced by `-`.

```json
{
  "format": 1,
  "item_id": "3",
  "model": "gpt-oss-20b-16k",
  "reasoning_effort": null,
  "max_steps": 8,
  "recorded_at": "2027-01-02T18:00:00+00:00",
  "steps": [
    {"step": 1, "kind": "model", "text": null, "seconds": 4.2,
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

- `agent-run --record` saves a recording after the run. `--recordings` changes the folder, which tests use.
- `agent-run` checks that the item and `policy.md` exist before it calls the model.
- If the model fails, `agent-run` prints the error, saves the trace so far with status `failed`, writes no recording and exits with 1.
- `agent-replay --snapshot <name>` replays every recording, and `--item` or `--model` narrows it down. It prints one line per recording. It exits with 1 if anything differs, or if there was nothing to replay. It saves nothing to the database.

### Other files

| File | Change |
|---|---|
| `src/db.py` | Add a `reason` column to `agent_runs`, through `_migrate()`. The new status `failed` needs no change to the table. |
| `ollama/Modelfile`, new | `gpt-oss:20b` with a 16k context, created as `gpt-oss-20b-16k`. Ollama gives smaller GPUs a 4k context by default, and its OpenAI-style API can't change that per request. |
| `data/recordings/`, new | Items 3, 12 and 15, recorded on the owner's Mac. |
| `.env.example` | Add `GROQ_API_KEY`, `CR_AGENT_PROVIDER`, `CR_AGENT_MODEL`, `CR_AGENT_BASE_URL` and `CR_REASONING_EFFORT`. |
| `.github/workflows/evals.yml` | Run the unit tests, then `agent-replay --snapshot ci`. |
| `demo/4_agent.sh`, new | The live check in section 5. |
| `README.md` in `src/`, `tests/`, `data/` and `demo/`, and the `verify` skill | Describe the new files and commands. |

`src/tools.py` and `src/config.py` don't change.

**Privacy:** the repository is public, so we only commit recordings of the made-up seed items. A recording contains the full comment and its author.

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
- The invalid JSON error tells the model how to fix it.
- A recorded run replays to the same steps and outcome, for both a proposal and a stopped run.
- Changing the prompt, the policy, a tool description or the temperature raises `ReplayMismatch`, and the message names the part that changed.
- A replay that needs more or fewer turns than were recorded fails.

**The full path test** starts a small fake model server inside the test, using only the standard library, and points `CR_AGENT_BASE_URL` at it. Then it calls the real commands:

1. Seed, freeze, and `agent-run --record` into a temporary folder.
2. Shut the server down.
3. `agent-replay` passes with the same result.
4. The API key used in the test doesn't appear in the recording.
5. Change one recorded fingerprint, and `agent-replay` exits with 1.
6. With the server still down, `agent-run` prints a clear error and exits with 1.

**The live check** runs item 3 three times, records items 3, 12 and 15, then replays them. Three clean runs is a quick check, not proof that the model never gets stuck.

## 6. Decisions and alternatives

| Alternative | Why not |
|---|---|
| Give `get_policy` an optional `section` argument | The policy is only 14 lines, and the agent could miss a rule by reading only part of it. |
| Put the policy in the system prompt | It would avoid the failing call, but the trace would no longer show whether the agent looked at the policy. |
| Stop only when the same call with the same arguments repeats | A model that changes its broken arguments each time would still use up every step. |
| Record tool results and replay them too | Our tools only read frozen data, so running them for real also tests them. |
| Build `lookup_author` now | It is the only tool that needs live data, and a label shouldn't depend on who wrote the comment. |
| Pin a copy of the policy in the recording | Someone could change the policy, and CI would keep passing on decisions made under the old one. |
| One recording file per request | A run would be spread over many files, which is hard to review in a diff. |

**The cost we accept:** a change to the prompt, the tools or the policy keeps CI red until the owner records again. Those changes are rare and deliberate, and otherwise CI would pass on answers to an old prompt.

**What a replay can't see:** a hosted provider that changes a model under the same name. Only a new recording would show it.

## 7. Build order

1. Robustness tests, then the changes in `models.py`, `db.py` and `Trace`.
2. The owner writes `run_tool()` and `agent()` until the tests pass.
3. Replay tests, then `replay.py` and the commands, then the full path test.
4. The owner creates the Ollama model, runs `demo/4_agent.sh`, and commits the three recordings.
5. CI, READMEs and the `verify` skill, then the harsh review.

### Done when

- [ ] Every test above passes in CI, with no key.
- [ ] Item 3 finishes with a proposal three times in a row on the owner's Mac.
- [ ] Items 3, 12 and 15 are recorded, and CI replays them.
- [ ] Changing the system prompt without recording again makes CI fail.

### To check during the live run

- Does the 16k context fit in memory on the owner's Mac? `ollama ps` shows it.
- Does the model still get stuck? If so, the first thing to try is sending its reasoning text back to it. The adapter drops that text today.
