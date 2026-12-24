# System design

**Status:** in discussion, not ready to build from.

This is the master design for the whole platform. Each component has its [own doc](README.md#status) with the details.

Only section 1 and the decisions [already built](#decisions-already-built) are up to date. The rest of sections 2 to 4 is
an early guess and will be rewritten. Until then, follow section 1 and the [list of decisions](#interview-decisions) at
the end.

## 1. The problem

Human reviewers spend much of their time on routine cases that an agent could handle, which leaves less time for the
hard ones. But moderation mistakes hurt users and the company's reputation, and people stay accountable for every
decision, including the ones an agent makes. So an agent should decide alone only where it has proven to be reliable,
and send everything else to a person.

Being reliable once isn't enough. Content, models, policy and the system itself keep changing, and any of them can
quietly make decisions worse. We want to automate more reviews while keeping decision quality at an agreed level, and to
trace each improvement or regression to the change that caused it. When a reviewer disagrees with the agent, that should
make the next version better, and we should be able to prove that it did.

## 2. The technical plan

### What is missing today

- **The agent is not measured.** `agent-run` reviews one item and saves a trace, but no eval reads it. Precision,
  recall and kappa cover only the keyword labelers.
- **Its runs can't be repeated.** Each run calls a live model, so the same item can give a different result. CI has no
  API key and can't run it at all.
- **It gets stuck.** In live runs the default model sent bad arguments to `get_policy`, a tool that takes none, until
  the step limit. Item 3, a plain harassment case, ended with no label.
- **Proposals go nowhere.** The agent only proposes, and a human decides, but there is no command to approve a proposal.
- **Two checks are weaker than they look.** CI doesn't run the unit tests. `eval --no-slice-regression` compares a
  labeler only with its own earlier run, so it misses a regression from `keyword` to `keyword-v2`. CI also starts from
  an empty database, so there would be no earlier run to compare with.

### Scope

**Goals**

1. The agent finishes, or stops early with a clear reason. It never guesses a label.
2. An agent run can be recorded once and replayed exactly, with no network and no API key.
3. The agent is scored on the golden set with the same metrics as the other labelers.
4. An LLM judge scores the agent's reasons, and we measure how well it agrees with a human.
5. A pull request fails when unit tests break or the agent's score drops.
6. A reader can see one good run, one stopped run and the eval results without installing anything.

**Non-goals**

- Multiple agents, retrieval or model routing.
- A web app or a hosted service.
- Labeling without a human. See open question 3.
- High volume. The golden set is tens of items, and SQLite is enough.

### How the parts fit

```mermaid
flowchart LR
  SNAP[(frozen snapshot)] --> LOOP
  subgraph AGENT[Agent]
    LOOP[agent loop] --> MODEL[model client]
    LOOP --> TOOLS[run_tool]
  end
  MODEL <--> CASS[(recordings<br/>JSON in git)]
  TOOLS <-->|live tools only| CASS
  LOOP --> OUT[proposal or stop]
  OUT --> EVAL[agent eval]
  OUT --> HUMAN[human approval] --> LABELS[(labels)]
  GOLD[golden set] --> EVAL
  OUT --> JUDGE[LLM judge]
  JUDGE --> EVAL
  EVAL --> CI[CI gate]
  EVAL --> REPORT[static HTML report]
  CASS --> REPORT

  classDef exists fill:#d9ead3,stroke:#38761d,color:#1b3d12
  classDef planned fill:#fff2cc,stroke:#b45f06,color:#5c3003,stroke-dasharray:5 4
  class SNAP,LOOP,MODEL,TOOLS,OUT,LABELS,GOLD exists
  class CASS,EVAL,HUMAN,JUDGE,CI,REPORT planned
```

Green exists today. Yellow is planned. The CI box means the agent gate; CI already gates `keyword-v2`.

### Rules that every component keeps

1. **Evals read frozen data only.** Tools read the snapshot. A tool that must read live data is recorded.
2. **Fail closed.** A bad answer, a tool error or a step limit never becomes a `violating` label.
3. **The agent proposes and a human decides.** Agent code never writes to `labels`.
4. **`run_tool()` is the only way to call a tool, and `ModelClient.chat()` is the only way to call a model.**
5. **A stopped run is not an `ok`.** It is counted and shown separately.
6. **The core needs only the Python standard library.** Anything else is optional and never needed to replay.

### Components

| # | Component | Takes | Gives |
|---|---|---|---|
| 1 | Agent robustness | a snapshot item | a proposal, or a stop with a specific reason |
| 2 | Record and replay | a live run | recordings that reproduce the run offline |
| 3 | Agent eval | replayed runs, golden set | precision, recall and coverage, overall and per slice |
| 4 | Golden set and judge | proposals, human ratings | reason scores, judge-to-human kappa |
| 5 | CI gates | eval results, saved baseline | pass or fail on a pull request |
| 6 | Human approval | a proposal | a label with a person's name on it |
| 7 | Report and demo | recordings, eval results | a static page and a GIF of it |

### Decisions already built

These come from the first version of the agent (Dec 15, 2026) and still hold.

**D1. Our own small agent loop, not a framework yet.** The loop is short and every message it sends is visible, which
makes failures easy to debug. LangGraph can come later, as a port of the same loop.

**D2. One client for every OpenAI-compatible provider.** Groq, Ollama and OpenRouter share the same API, so changing
provider or model is a settings change.

**D3. The agent finishes by calling `submit_label`.** Small models drift in how they format text. A tool call has named
fields that we can check, and an invalid label means no proposal.

**D4. Tools read the frozen snapshot, never live `items`.** Otherwise the agent's evidence would change while the content
it is scored on doesn't. Any live tool has to be recorded before an eval uses it.

**D5. Build on a small model, `gpt-oss-20b`.** It is cheap to run, and a weaker model shows tool-calling failures early.

**What the first live runs showed:** items 12 and 15 got the expected label. On item 3, the model kept sending
`{"": ""}` to `get_policy`, which takes no arguments, until the step limit. It ended with no label, so failing closed
worked and recovering didn't. The planned fix is in the tool's design, not the prompt.

### Proposed decisions

These are proposals until this doc is approved.

**D6. Record model responses as well as tool results.** The first plan was to record only tool calls, inside
`run_tool()`. That isn't enough for CI, because the agent still needs a model to decide each step. So there are two
recording points, one at each boundary in rule 4. Tools that read frozen data run for real in a replay.

**D7. A recording is matched to the exact request.** Its key is a hash of the model name, settings, messages and tool
schemas. If someone edits the prompt, the policy or a tool, the key no longer matches and the replay fails with
"record again". Without this, CI would keep passing on answers to an old prompt.

**D8. Recordings are JSON files in git.** Databases are gitignored, so the existing `agent_steps` table never reaches
CI. JSON files do, and their changes show up in review.

**D9. The agent eval reports coverage next to precision.** Coverage is the share of items that got a proposal.
Precision alone would improve if the agent simply stopped on every hard item.

**D10. The regression baseline is a file in git.** The gate compares a new result with that file, so it works across
labelers and on a fresh CI machine.

## 3. Alternatives

| Alternative | Why not |
|---|---|
| Call the live model in CI | Needs a secret, costs quota, and a failure could be the model's randomness instead of our change. |
| Record tool calls only | The model would still have to be live. See D6. |
| Match recordings by item and step number | Simple, but a prompt change would silently replay old answers. See D7. |
| Count a stopped run as `ok` | Hides failures inside the true negatives. See D9. |
| Start with LangGraph | The loop is short, and every message in it is visible. A port can come later. See D1. |
| Fill in the Anthropic stub in `LLMLabeler` first | `ModelClient` already reaches a working provider. One client for the labeler, agent and judge is less code. |
| Live web demo | Needs hosting and a key. A static report made from recordings can't break. |

## 4. Detailed implementation

Build in the order of the [status table](README.md#status), one pull request per component. Expected files:

| File | Change | Component |
|---|---|---|
| `src/tools.py` | Optional `section` argument on `get_policy`; later, `lookup_author` | 1, 2 |
| `src/agent.py` | Clearer argument errors, stop on a repeated failing call; later, the tool recording point | 1, 2 |
| `.env.example` | Add `GROQ_API_KEY` and the `CR_AGENT_*` settings | 1 |
| `src/replay.py` | New. Recording and replaying for models and live tools | 2 |
| `data/recordings/` | New. Recorded runs | 2 |
| `src/agent_eval.py` | New. Runs the agent over the golden set and scores it | 3 |
| `src/evals.py` | Baseline comparison; accept runs with no proposal | 3, 5 |
| `seed_demo.py`, `data/golden.jsonl` | More items. The seed script writes the golden file | 4 |
| `src/judge.py` | New. Scores the agent's reasons | 4 |
| `src/labelers.py` | `LLMLabeler` uses `ModelClient` | 4 |
| `data/baselines/` | New. Saved scores that the gate compares with | 5 |
| `.github/workflows/evals.yml` | Run unit tests, the slice gate and the agent gate | 5 |
| `src/cli.py` | One new command per feature | 2 to 7 |
| `src/db.py` | Link an approved label to its agent run | 6 |
| `src/report.py` | New. Writes the static HTML report | 7 |
| `README.md`, `demo/` | Shorter README with the GIF; updated scripts | 7 |

Each component doc turns its rows into exact steps, function signatures and tests.

### Done when

- [ ] Unit tests cover each component with `FakeClient` and pass in CI.
- [ ] A recorded run replays with the network off and gives the same proposal and steps.
- [ ] Editing the system prompt without recording again makes CI fail.
- [ ] The agent has precision, recall and coverage on the full golden set.
- [ ] Judge-to-human kappa is reported with its sample size.
- [ ] A pull request that adds false positives to one slice fails.
- [ ] The report opens as a local file and shows a proposed run, a stopped run and the eval.

---

## Working notes

Not part of the design. The open questions must be empty before the readiness check.

### Interview decisions

Made on Dec 23, 2026. Sections 2 to 4 don't reflect these yet.

1. **The agent may decide some cases alone, for both `violating` and `ok`.** Unsure cases go to a person. This replaces
   the "labeling without a human" non-goal and rule 3, and answers open question 3.
2. **Reviewer disagreement feeds the next version.** We change the prompt, policy, tools, thresholds or model, never the
   model's weights.
3. **Noticing that the world has changed is designed for, but left out of the demo.**
4. **Add about 300 public comments from Civil Comments** (CC0) to the 18 handwritten items. This answers open question 2.
5. **Models can run locally through Ollama**, so that recording isn't held back by a daily request limit.

### Open questions

1. **What does the judge score?** *Proposal:* whether the reason is supported by the item and the cited policy rule.
   The golden set already checks the label, so judging the label again adds little.
2. **Where do the extra golden items come from?** Answered by interview decision 4. *Earlier proposal:* write them by hand, 60 to 80 in total. Real Hacker News
   comments are more realistic, but this repository is public, and it would publish real people's comments marked
   "violating". The same concern applies to usernames in recordings of `lookup_author`.
3. **Is auto-labeling in scope?** Answered by interview decision 1. *Earlier proposal:* leave it out. With 60 correct
   `ok` items and no mistakes, the real false positive rate could still be about 5%.
4. **Is human approval a plain command or a LangGraph port?** *Proposal:* a plain command first, because the main
   promise depends on it. LangGraph stays optional.
5. **What does Promptfoo add?** *Proposal:* a thin config that replays the same recordings, so there is one source of
   truth for scores.
6. **What are the pass marks for the agent?** *Proposal:* set them after the first full recorded run, not before.

### Goldfish log

| Date | Check | Result | What changed in the doc |
|---|---|---|---|
