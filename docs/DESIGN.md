# Design notes

> New design work happens in [`docs/designs/`](designs/README.md). This file is the record of iteration 1.

The system at a glance, then one section per iteration. Each iteration section says what it builds, the interface, and at least one decision with the alternative that was rejected.

## Architecture

A content review system where an agent investigates and **proposes**, a gate decides what may be auto-labeled, and humans decide everything else. Every model, prompt, or tool change is measured on frozen data before it ships.

```mermaid
flowchart LR
  subgraph SRC["Content"]
    HN[Public threads<br/>HN API] --> LIVE[(items<br/>live, drifts)]
    LIVE -->|freeze| FROZEN[(frozen_items<br/>immutable)]
  end

  subgraph AGENT["Agent"]
    LOOP[agent loop<br/>step limit, fail closed]
    MC[ModelClient<br/>Fake · Groq/Ollama]
    ANT[Anthropic adapter]
    RT[run_tool<br/>single choke point]
    TOOLS[tools: thread context ·<br/>policy · submit_label]
    AUTH[lookup_author<br/>live HN]
    RR[record / replay<br/>of tool calls]
    REP[repeat detection]
    TRACE[(agent_runs<br/>agent_steps)]
    LOOP --> MC
    MC -.-> ANT
    LOOP --> RT --> TOOLS
    RT --> RR --> AUTH
    LOOP --> REP
    LOOP --> TRACE
  end

  subgraph DECIDE["Decision"]
    PROP[proposal<br/>label · reason · rule]
    GATE{auto-label gate τ<br/>zero false positives}
    HQ[human review queue]
    HUMAN[human review<br/>open · label · complete]
    LABELS[(labels)]
    PROP --> GATE
    GATE -->|above τ| LABELS
    GATE -->|below τ| HQ --> HUMAN --> LABELS
  end

  subgraph EVAL["Evals"]
    KW[keyword labelers<br/>baseline]
    EV[evals · per-slice ·<br/>hillclimb · kappa]
    AEV[agent eval<br/>on replayed traces]
    JUDGE[LLM judge<br/>calibrated vs humans]
    CI[CI gate]
    PF[Promptfoo]
    KW --> EV --> CI
    AEV --> CI
    JUDGE --> CI
    PF --> CI
  end

  FROZEN --> TOOLS
  FROZEN --> KW
  FROZEN --> HUMAN
  TOOLS -->|submit_label| PROP
  TRACE --> AEV
  RR --> AEV
  EV -->|sets τ| GATE

  classDef exists fill:#d9ead3,stroke:#38761d,color:#1b3d12
  classDef built fill:#cfe2f3,stroke:#1c4587,color:#0b2447
  classDef planned fill:#fff2cc,stroke:#b45f06,color:#5c3003,stroke-dasharray:5 4
  class HN,LIVE,FROZEN,HUMAN,LABELS,KW,EV,CI exists
  class LOOP,MC,RT,TOOLS,TRACE,PROP built
  class ANT,AUTH,RR,REP,GATE,HQ,AEV,JUDGE,PF planned
```

**Legend:** 🟩 existed before iteration 1 · 🟦 built in iteration 1 · 🟨 planned (dashed), see the roadmap below.

### Roadmap

| Iteration | Adds | Diagram nodes |
|---|---|---|
| **1 — Agent loop** ✅ | Tool-calling loop with step limit, provider-agnostic `ModelClient` (Fake, Groq), 3 tools, run traces, `agent-run` CLI | agent loop, ModelClient, run_tool, tools, agent_runs/steps, proposal |
| **2 — Record / replay** | Tool calls recorded once and replayed in evals; first live tool (`lookup_author`) to make drift real | record / replay, lookup_author |
| **3 — Robustness + first agent eval** | Repeat detection, clearer tool errors, optional-argument tools; one agent eval case end to end on replayed traces | repeat detection, agent eval |
| **4 — LLM judge** | Golden set grown to 60–80 items; LLM judge; judge-vs-human kappa | LLM judge |
| **5 — CI for the agent** | Agent eval gated in CI on replayed traces (no API key needed); Promptfoo config | CI gate (extended), Promptfoo |
| **6 — Approval + auto-label gate** | Human approval of proposals; threshold τ chosen from the frozen eval so auto-labels have zero false positives, everything else goes to the human queue | auto-label gate τ, human review queue |
| **Later** | Anthropic adapter (with credits); LangGraph port of the loop using `interrupt()` for approval; cost-to-outcome model comparison; prompt-injection screening | Anthropic adapter |

---

## Iteration 1: the tool-calling agent loop (Dec 15)

### What and why

An **investigation agent** that reviews one item from a frozen snapshot, gathers what it needs through tools, and **proposes** a label with a reason. It never writes a final label itself. A human approves the proposal, the same human-in-the-loop rule as the existing review workflow.

This replaces "one prompt in, one label out" (`LLMLabeler`) with a loop where the model decides what it needs to look at. The principle: **the agent gathers and proposes; the gate and the human decide.**

### The loop

```mermaid
sequenceDiagram
    participant H as Human (CLI)
    participant L as agent loop
    participant M as ModelClient
    participant T as run_tool()
    H->>L: agent-run --snapshot base --item 12
    loop until submit_label or max_steps
        L->>M: chat(messages, tools)
        M-->>L: text and/or tool_calls
        L->>T: each tool call (name, args)
        T-->>L: result, or error as text
        L->>L: append result to messages, log the step
    end
    L-->>H: proposal (label, reason, policy rule) + transcript
```

Plain Python, about 40 lines. `run_tool()` is the **single choke point** every tool call goes through. Iteration 2's record/replay plugs in there and nowhere else.

**Stopping rules**
- The model calls `submit_label` → done, return the proposal.
- `max_steps` (default 8) reached → return `stopped: step limit`. **No label.** Fail closed.
- The model answers in plain text without calling a tool → counts as a step; the loop adds a reminder to use `submit_label` and continues.
- A tool raises, or the model calls a tool that doesn't exist → the error goes **back to the model as the tool result**. The loop doesn't crash; the model gets a chance to recover.

### Tools (iteration 1)

| Tool | Reads | Deterministic? | Why it exists |
|---|---|---|---|
| `get_thread_context(item_id)` | frozen snapshot | yes | The item, its parent chain, and the thread root. Replies are often only judgeable in context. |
| `get_policy()` | `policy.md` | yes | So the reason cites a rule instead of a vibe. This is what fixes item 12: the policy says quoting abuse to report it is **not** violating. |
| `submit_label(label, reason, policy_rule, confidence)` | — | — | The only way to finish. Structured output through a tool, not text parsing. |

**Deferred to iteration 2:** `lookup_author(username)` against the live Hacker News API. It's the natural target for record/replay because live data drifts (karma, account age). It needs real fetched threads to mean anything; the seed's authors (`alice`, `bob`) are made up and would match unrelated real HN users.

### The model interface

```python
class ModelClient:
    def chat(self, messages, tools) -> ModelResponse: ...

ModelResponse:  text: str | None
                tool_calls: list[ToolCall]     # ToolCall(id, name, args: dict)
```

| Adapter | Used for |
|---|---|
| `FakeClient` | Tests, my sandbox, CI. Returns scripted responses. |
| `OpenAICompatClient(base_url, api_key, model)` | **Groq now.** Also local Ollama and OpenRouter: same API, different URL. |
| `AnthropicClient` | Later, when there are credits. |

Messages inside the loop use the OpenAI-style shape (`role: user / assistant / tool`). Groq and Ollama take it as-is; the Anthropic adapter will translate.

### Logging

Every step goes to a new `agent_steps` table: run id, step number, what the model said, each tool call with arguments and result, and errors. It's for debugging now, it becomes the **trace** that evals read later, and it's the raw material for record/replay.

### Decisions

**D1. Own small interface, not a framework (yet).**
Rejected: LangGraph from day one. *Why:* the raw loop is about 40 lines, and every message it sends is visible, which makes failures debuggable and keeps the control flow explicit. LangGraph comes later as a port of the same loop, using `interrupt()` for human approval, which is a better demo once there's something to compare against.

**D2. One OpenAI-compatible adapter for every open-model provider.**
Rejected: one client per provider (Groq SDK, Ollama SDK). *Why:* Groq, Ollama and OpenRouter speak the same API. One adapter plus a base URL makes a provider swap a config change, which is the model-swap feature the project exists to show.

**D3. Structured finish through a `submit_label` tool, not by parsing the final text.**
Rejected: reuse `LLMLabeler._parse()` on free text. *Why:* small open models drift in output format. A tool call carries typed arguments and fails loudly when they're wrong. The fail-closed rule from `_parse` still applies: an invalid label means no proposal, never an enforcement.

**D4. Tools read the frozen snapshot, never live `items`.**
*Why:* otherwise the agent's evidence drifts while its eval inputs don't, and freezing protects nothing. The only live tool (`lookup_author`, iteration 2) gets record/replay before it's used in an eval.

**D5. Build on `openai/gpt-oss-20b` (Groq free tier); the rest of Groq's list is the swap lineup.**
Rejected: build on the biggest model available (`gpt-oss-120b`). *Why:* the free tier caps tokens per day, and gpt-oss spends extra tokens reasoning, so the smallest capable model gets the most iterations per day. Building on the weaker model also surfaces tool-calling failures early, which is what the loop's error handling is for. Selected with `CR_AGENT_MODEL`; no code change to swap.

| Model | Role |
|---|---|
| `openai/gpt-oss-20b` | Default. Build and iterate. |
| `qwen/qwen3.8-27b` | First challenger: different family, similar size. |
| `openai/gpt-oss-120b` | The "bigger model" point on the cost-to-outcome chart. |
| `openai/gpt-oss-safeguard-20b` | Purpose-built policy classifier (bring your own policy). One-shot **labeler** challenger, not the agent. Question it answers: does a specialised safety model beat a general agent with tools? |
| `meta-llama/llama-prompt-guard-2-*` | Later, L4 guardrails: screen real comments for prompt injection before the agent reads them. |

### Done when

- On item **12** (quote reported, gold `ok`): calls `get_policy`, proposes `ok`, cites the quoting rule.
- On item **3** (plain harassment, gold `violating`): proposes `violating`.
- On item **15** (obfuscated "m0ron", gold `violating`): reported either way. Small models may miss it, and that's an honest eval data point, not a failing test.
- Step limit, unknown tool, and tool error each behave as described above (unit tests on `FakeClient`).
- Live run on Groq with the transcript printed.

### Results (first live runs, `openai/gpt-oss-20b` on Groq)

- Item **12**: proposed `ok`, as expected. Item **15**: proposed `violating`, as expected.
- Item **3**: Groq first rejected the request with `400 tool_use_failed` (the model emitted malformed JSON for `get_policy`). The adapter now turns that into an ordinary failed tool call the model can recover from. On the rerun the model kept sending `{"": ""}` to the zero-argument `get_policy` until the step limit: **stopped, no label**. Fail-closed held; recovery did not.
- Finding: this model intermittently malforms calls to tools that take no arguments. Planned fix is in the tool design (an optional `section` argument), not the prompt, plus clearer argument errors and repeat detection (iteration 3).
