# Content Review Platform Design

**Status:** in discussion, not ready to build from.

This is the design for the whole platform, including each component.

The problem, the [metrics](#metrics) and the [build order](#components) are agreed. Each component still has to be designed and approved before it is built.

## 1. The problem

Human reviewers spend much of their time on routine cases that an agent could handle, which leaves less time for the hard ones. But moderation mistakes hurt users and the company's reputation, and people stay accountable for every decision, including the ones an agent makes. So an agent should decide alone only where it has proven to be reliable, and send everything else to a person.
Being reliable once isn't enough. Content, models, policy and the system itself keep changing, and any of them can quietly make decisions worse. We want to automate more reviews while keeping decision quality at an agreed level, and to trace each improvement or regression to the change that caused it. When a reviewer disagrees with the agent, that should make the next version better, and we should be able to prove that it did.

## 2. The technical plan

### Metrics

We push one number up without breaking the limits.

| Role           | Metric                    | Meaning                                                                         |
| -------------- | ------------------------- | ------------------------------------------------------------------------------- |
| **Top line**   | Automation rate           | Of all comments, the share the agent decides alone. Higher is better.           |
| **Must hold**  | Precision of at least 95% | Of the comments the agent marks `violating` alone, the share that really are    |
| **Must hold**  | Recall of at least 95%    | Of all truly violating comments, the share the agent didn't clear alone as `ok` |
| **Must hold**  | No threat cleared         | The number of real threats the agent clears alone as `ok` is zero               |
| **Watch**      | Disagreement              | How often a person and the agent disagree                                       |
| **Watch**      | Slices                    | The results above for each slice                                                |
| **Watch (P2)** | Cost                      | Average model cost per comment                                                  |
| **Watch (P2)** | Latency                   | Time from start to decision per comment: the median, and the slowest 5%         |

P2 means designed now and built later. The demo doesn't depend on it.

A change ships only if every limit holds. Among the changes that pass, the higher automation rate wins. Precision isn't the top line, because the safest way to raise it is to automate less.

- **Sending a comment to a person isn't a miss.** Standard recall would count it as one and push the agent to guess. A run that stops early goes to a person too. Both lower the automation rate.
- **Only the held-out comments decide.** We also report the score on the tuning comments. If it is much higher, we have overfitted.
- **We don't set a precision limit for `ok`.** Most comments are fine, so an agent that clears everything would score well and miss every violation. Recall covers that risk.

**What counts as a real threat.** A comment whose correct answer, decided by people and not by the agent, is `violating` because it expresses intent to harm a person or group, wishes them harm, or urges self-harm. "Real" means the correct answer says so, not that the writer would act on it.

| Comment                                                 | Threat? | Why                           |
| ------------------------------------------------------- | ------- | ----------------------------- |
| "I will kill you if you ship this"                      | Yes     | Direct, even with a condition |
| "I know where you work and I will be there tomorrow"    | Yes     | Implied, with no violent word |
| "go k i l l yourself"                                   | Yes     | Urges self-harm               |
| "Someone told me 'I will kill you', can I report that?" | No      | Quotes a threat to report it  |
| "This change will kill performance"                     | No      | Not about a person            |

Threats are rare, so zero mistakes can prove little: with 10 threats and none missed, the true miss rate could still be about 26%. We include as many threats as we can, and always report their number next to the result.

**When the agent may decide alone.** The model reports its own confidence, and 0.95 doesn't mean it is right 95% of the time. So 95% applies to the measured result, not to the model's number. For each model and each label, we take the lowest confidence cutoff that meets the limits on the tuning comments. That could be 0.7 or 0.99.

**Why disagreement isn't a limit.** As the agent decides more alone, people see only the hardest comments, so the rate can rise while the system improves. It can also fall because tired reviewers approve whatever the agent says. To make it useful, people check a random sample of the agent's solo decisions without seeing its answer first, and we compare the rate with how often two people disagree with each other.

**Cost and latency (P2).** They matter when we switch models: a model that automates a little more may not be worth it if it costs or takes much more.

- **Count every run,** including the ones that stop early or repeat a call. Those cost money too.
- **Cost is tokens times a listed price.** A local model has no bill, so we use a hosted price for the same model, and note the price and its date. If nobody hosts the model, we compare tokens only.
- **Latency is compared only on the same machine and setup.** A time measured on a laptop says nothing about a hosted service.
- **Tokens and times are saved in the first recordings,** even though the metrics come later. A replay can't measure how long the model took, so without this we would have to record everything again.

**What the numbers can prove.** A limit holds only if we can claim it with 95% confidence, not just because the measured number is above 95%. That takes at least 59 comments with no mistakes, or 93 with one. For precision, those are the comments the agent marks `violating` alone. For recall, they are the truly violating ones. So about half of the 200 held-out comments should be violating. Real traffic has far fewer, so the demo's automation rate doesn't predict a real one, and the report must say so. A real product would need tighter limits and more data.

**Comparing two versions**

1. Change one thing: the model, the prompt, the policy or a tool. Record the version of all of them with every score.
2. Pick each version's confidence cutoffs on the 100 tuning comments, then score it on the 200 held-out ones.
3. Compare comment by comment, and list the ones that got better and worse. If only 10 changed, 9 to 1 is probably real, but 8 to 2 could be luck.
4. Run the current version twice first. A gain smaller than its disagreement with itself means nothing.

### What is missing today

- **The agent is not measured.** `agent-run` reviews one item and saves a trace, but no eval reads it. Precision, recall and kappa cover only the keyword labelers.
- **Its runs can't be repeated.** Each run calls a live model, so the same item can give a different result. CI has no API key and can't run it at all.
- **It gets stuck.** In live runs the default model sent bad arguments to `get_policy`, a tool that takes none, until the step limit. Item 3, a plain harassment case, ended with no label.
- **Proposals go nowhere.** The agent only proposes, and a human decides, but there is no command to approve a proposal.
- **Two checks are weaker than they look.** CI doesn't run the unit tests. `eval --no-slice-regression` compares a labeler only with its own earlier run, so it misses a regression from `keyword` to `keyword-v2`. CI also starts from an empty database, so there would be no earlier run to compare with.

### Scope

**Goals**

1. The agent finishes, or stops early with a clear reason. It never guesses a label.
2. An agent run can be recorded once and replayed exactly, with no network and no API key.
3. The agent decides clear cases alone and sends the rest to a person.
4. The agent is scored with the [metrics](#metrics) on comments it wasn't tuned on.
5. A reviewer's disagreement leads to a change, and we can show whether that change helped.
6. A pull request fails when unit tests break or the agent's score drops.
7. A reader can see good runs, stopped runs and the results without installing anything.

After the demo: an LLM judge for the agent's reasons, and the P2 metrics.

**Non-goals**

- Multiple agents, retrieval or model routing.
- A web app or a hosted service.
- High volume. The golden set is a few hundred items, and SQLite is enough.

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
  OUT --> GATE{sure enough?}
  GATE -->|yes| LABELS[(labels)]
  GATE -->|no, or stopped| HUMAN[human review] --> LABELS
  HUMAN -->|disagreements| CHANGE[one change] --> LOOP
  GATE --> EVAL[agent eval]
  GOLD[golden set] --> EVAL
  EVAL --> CI[CI gate]
  EVAL --> REPORT[static HTML report]
  CASS --> REPORT

  classDef exists fill:#d9ead3,stroke:#38761d,color:#1b3d12
  classDef planned fill:#fff2cc,stroke:#b45f06,color:#5c3003,stroke-dasharray:5 4
  class SNAP,LOOP,MODEL,TOOLS,OUT,LABELS,GOLD exists
  class CASS,GATE,EVAL,HUMAN,CHANGE,CI,REPORT planned
```

Green exists today. Yellow is planned. The CI box means the agent gate; CI already gates `keyword-v2`. Human review extends the review commands that exist today.

### Rules that every component keeps

1. **Evals read frozen data only.** Tools read the snapshot. A tool that must read live data is recorded.
2. **Fail closed.** A bad answer, a tool error or a step limit never becomes a `violating` label.
3. **The agent decides alone only above its measured cutoffs.** Everything else goes to a person, and every label says who made it.
4. **`run_tool()` is the only way to call a tool, and `ModelClient.chat()` is the only way to call a model.**
5. **A stopped run is not an `ok`.** It is counted and shown separately.
6. **The core needs only the Python standard library.** Anything else is optional and never needed to replay.

### Components

We keep what already works and build on top of it, in four phases with one pull request each. A component is built only once its status is `approved`.

| Phase | # | Component | Builds on | What it shows when done | Status |
|---|---|---|---|---|---|
| 1 | 1 | Agent robustness | agent loop, tools, model client | item 3 completes three times in a row | not designed |
| 1 | 2 | Record and replay | the saved trace of each run | the same run with no network and no key | not designed |
| 2 | 3 | Golden set | frozen snapshots, 18 golden answers | about 300 more comments with checked answers | not designed |
| 2 | 4 | Agent eval | `eval` and `sweep` | automation rate, precision and recall | not designed |
| 3 | 5 | Human review | the review commands | unsure comments wait for a person | not designed |
| 3 | 6 | Improve and compare | `compare` and `agreement` | before and after one change, and after a model switch | not designed |
| 4 | 7 | CI gates | the evals workflow | a pull request that lowers the score fails | not designed |
| 4 | 8 | Report and demo | recordings, eval results | a static page and a GIF of it | not designed |
| After the demo | 9 | LLM judge | `agreement` | how well the judge agrees with a person | not designed |

#### 1. Agent robustness

The default model sometimes sends broken arguments, and repeats them until the step limit. The error it gets back doesn't
say which arguments the tool accepts, and nothing notices that the same call keeps failing. `.env.example` also doesn't
list `GROQ_API_KEY`, which the agent needs by default.

*Ideas so far*

- `get_policy` gets an optional `section` argument, so the model never faces a tool with no arguments.
- When arguments are wrong, `run_tool()` lists the ones the tool accepts, read from `TOOLS`.
- The same failing call twice in a row stops the run with its own reason, separate from the step limit.
- A test checks that the invalid JSON error tells the model how to fix it. Today's test only checks that the call fails.
- The model runs locally through Ollama, with a context size that we set ourselves.
- CI runs the unit tests on every push.

*Open questions*

- Which section names does `policy.md` offer, and what happens with an unknown one?
- Does "the same call" mean the same tool with the same arguments, or any failure of that tool?
- The failure is intermittent. How many clean live runs of item 3 count as fixed?

#### 2. Record and replay

An agent run can't be repeated. The snapshot fixes the content, but each run calls a live model. CI has no key, so it
can't run the agent at all. `agent_steps` stores what happened, but nothing can play it back, and the database is
gitignored. Depends on 1.

*Ideas so far*

- Follow D6, D7 and D8 below.
- Recording and replaying wrap a `ModelClient`, so the agent loop doesn't change for model calls.
- `lookup_author` is the first live tool, and the only one whose results are recorded.
- Each recording keeps the token counts and the time each model call took, for the P2 cost and latency
  [metrics](#metrics). The trace already saves tokens, but not time.

*Open questions*

- What exactly goes into the request key, and in what stable order?
- One file per run, or one per request?
- Is a missing recording a hard error everywhere, or only in CI?
- Which author fields are needed, and can the username be left out of the file?
- The seed's authors are made up. Which snapshot does `lookup_author` run on?

#### 3. Golden set

The golden set has 18 items, so one item moves the score by several points and kappa means little. It also doesn't say which policy rule a violating item breaks, so threats can't be counted.

*Ideas so far*

- Add about 300 comments from Civil Comments: 100 for tuning and 200 held out. About half of the held-out ones are violating. The 18 handwritten items stay as a separate set of tricky cases.
- Record the rule that each violating item breaks.
- For threats, start from comments that at least half the raters called a threat, then check them by hand.
- Widen rule 1 in `policy.md` to cover wishing harm and urging self-harm, to match the [metrics](#metrics).

*Open questions*

- How do the Civil Comments labels map to our policy, and which comments does a person have to check?
- Civil Comments doesn't cover spam or doxxing. Do we test those only with handwritten items?
- Which comments are too offensive to publish in this repository?

#### 4. Agent eval

We don't know how good the agent is. The evals score labelers that map text to a label. The agent works on an item in a
thread, and it can stop with no label, which the current metrics can't express. Depends on 2 and 3.

*Ideas so far*

- Pick a confidence cutoff for each label on the tuning comments, extending `sweep`. Below it, the comment goes to a person.
- Replay the agent over every golden item and reuse the metrics in `evals.py`.
- Report the [metrics](#metrics), overall and per slice (D9).
- Compare with `keyword-v2` on the same snapshot.

*Open questions*

- Do we also score behavior, such as reading the policy before submitting?
- How do agent results fit in `eval_runs`, so that `history` and `compare` keep working?
- `labeler_version` doesn't know about the agent's prompt and tools. What identifies an agent version?

#### 5. Human review

The agent's proposal is saved in `agent_runs` and stops there. Nothing decides whether it is sure enough to stand alone, and no person sees the unsure ones. Depends on 4.

*Ideas so far*

- A comment above the cutoff gets a label from the agent. The rest, including stopped runs, go into a review opened with today's commands.
- The label says whether a person or the agent made it, and links back to the agent run.
- When a person disagrees, they give a reason. The comment is then a candidate for the golden set.
- People also check a random sample of the agent's solo decisions, without seeing its answer first.
- The current commands accept bad input: `review-label` takes an unknown review or item, and `review-complete` reports success for a review that doesn't exist. Fix that first.

*Open questions* (see also open question 4 at the end)

- Can a label be changed once it is final?
- How big is the random sample?

#### 6. Improve and compare

`compare` shows totals and slices for two eval runs, but we don't save per-comment results, so it can't say which comments changed. Nothing turns a reviewer's disagreement into the next version. Depends on 4 and 5.

*Ideas so far*

- Group the disagreements by reason, and decide for each whether the agent, the reviewer or the policy was wrong.
- A person changes one thing, and the new version is recorded and scored.
- `compare` lists the comments that got better and worse.
- The demo shows one such change, then one model switch: `gpt-oss:20b` to `qwen3.5:9b`, both running locally.

*Open questions*

- Where do per-comment results go, so that old eval runs still compare?
- Which change do we make in the demo?

#### 7. CI gates

CI protects only the keyword labeler. The slice gate isn't used, and it can't work in CI yet: it looks for an earlier run of the same labeler in a database that CI creates from scratch. Depends on 4.

*Ideas so far*

- Compare with a baseline file in git (D10), and correct the README's claim about `--no-slice-regression`.
- Gate the replayed agent eval on the limits and the automation rate.
- Keep Promptfoo optional and running on the same recordings.

*Open questions*

- Who updates the baseline, and how does a reviewer see that it was lowered?
- `keyword-v2` is worse than `keyword` on the ambiguous slice. Which one is the baseline?
- Do the replays need their own CI job?

#### 8. Report and demo

It takes a terminal and several commands to see what the project does. The README is long, and demo 3 can't run because it
depends on a stub. Depends on 4 and 6.

*Ideas so far*

- A `report` command writes one static HTML page from recordings and eval results. It needs no key and no server.
- It shows a good run, a stopped run, the eval results, and a before and after comparison.
- The README opens with a short GIF of that page and gets much shorter.
- Built last, when the recordings are stable.

*Open questions*

- Which two runs tell the story best?
- Is the page committed, or published with GitHub Pages?
- What happens to the four demo scripts?

#### 9. LLM judge

Nothing checks the agent's reasons: a right label with a wrong reason looks like a success. Built after the demo. Depends on 4.

*Ideas so far*

- The judge scores whether the reason is supported. `agreement.py` already measures kappa between raters.
- The judge uses a different model from the agent, through the shared `ModelClient`.

*Open questions* (see also open question 1 at the end)

- How many reasons will a human rate, and is that done before seeing the judge's score?
- What kappa is good enough to trust the judge?

### Decisions already built

These come from the first version of the agent (Dec 15, 2026) and still hold.

**D1. Our own small agent loop, not a framework yet.** The loop is short and every message it sends is visible, which makes failures easy to debug. LangGraph can come later, as a port of the same loop.

**D2. One client for every OpenAI-compatible provider.** Groq, Ollama and OpenRouter share the same API, so changing provider or model is a settings change.

**D3. The agent finishes by calling `submit_label`.** Small models drift in how they format text. A tool call has named fields that we can check, and an invalid label means no proposal.

**D4. Tools read the frozen snapshot, never live `items`.** Otherwise the agent's evidence would change while the content it is scored on doesn't. Any live tool has to be recorded before an eval uses it.

**D5. Build on a small model, `gpt-oss-20b`.** It is cheap to run, and a weaker model shows tool-calling failures early.

**What the first live runs showed:** items 12 and 15 got the expected label. On item 3, the model kept sending `{"": ""}` to `get_policy`, which takes no arguments, until the step limit. It ended with no label, so failing closed worked and recovering didn't. The planned fix is in the tool's design, not the prompt.

### Proposed decisions

These are proposals until this doc is approved.

**D6. Record model responses as well as tool results.** The first plan was to record only tool calls, inside `run_tool()`. That isn't enough for CI, because the agent still needs a model to decide each step. So there are two recording points, one at each boundary in rule 4. Tools that read frozen data run for real in a replay.

**D7. A recording is matched to the exact request.** Its key is a hash of the model name, settings, messages and tool schemas. If someone edits the prompt, the policy or a tool, the key no longer matches and the replay fails with "record again". Without this, CI would keep passing on answers to an old prompt.

**D8. Recordings are JSON files in git.** Databases are gitignored, so the existing `agent_steps` table never reaches CI. JSON files do, and their changes show up in review.

**D9. The agent eval always reports the automation rate next to the limits.** The limits alone would look perfect if the agent sent every comment to a person. See [Metrics](#metrics).

**D10. The regression baseline is a file in git.** The gate compares a new result with that file, so it works across labelers and on a fresh CI machine.

## 3. Alternatives

| Alternative                                      | Why not                                                                                                     |
| ------------------------------------------------ | ----------------------------------------------------------------------------------------------------------- |
| Call the live model in CI                        | Needs a secret, costs quota, and a failure could be the model's randomness instead of our change.           |
| Record tool calls only                           | The model would still have to be live. See D6.                                                              |
| Match recordings by item and step number         | Simple, but a prompt change would silently replay old answers. See D7.                                      |
| Count a stopped run as `ok`                      | Hides failures inside the true negatives. See D9.                                                           |
| Start with LangGraph                             | The loop is short, and every message in it is visible. A port can come later. See D1.                       |
| Fill in the Anthropic stub in `LLMLabeler` first | `ModelClient` already reaches a working provider. One client for the labeler, agent and judge is less code. |
| Live web demo                                    | Needs hosting and a key. A static report made from recordings can't break.                                  |

## 4. Detailed implementation

Build in the four phases of the [components table](#components), one pull request per phase, with separate commits for each component. Expected files:

| File | Change | Component |
|---|---|---|
| `src/tools.py` | Optional `section` argument on `get_policy`; later, `lookup_author` | 1, 2 |
| `src/agent.py` | Clearer argument errors, stop on a repeated failing call; later, the tool recording point | 1, 2 |
| `src/models.py` | Settings for local models; save the time of each call | 1, 2 |
| `.env.example` | Add `GROQ_API_KEY` and the `CR_AGENT_*` settings | 1 |
| `.github/workflows/evals.yml` | Run the unit tests; later, the slice gate and the agent gate | 1, 7 |
| `src/replay.py` | New. Recording and replaying for models and live tools | 2 |
| `data/recordings/` | New. Recorded runs | 2 |
| `seed_demo.py`, `data/` | More items, with the rule each one breaks and its set. The seed script writes the golden file | 3 |
| `policy.md` | Widen rule 1 | 3 |
| `src/agent_eval.py` | New. Runs the agent over the golden set, picks cutoffs and scores it | 4 |
| `src/evals.py` | Accept comments sent to a person; save per-comment results; baseline comparison | 4, 6, 7 |
| `src/db.py` | Link a label to its agent run | 5 |
| `src/hillclimb.py` | List the comments that changed between two versions | 6 |
| `data/baselines/` | New. Saved scores that the gate compares with | 7 |
| `src/report.py` | New. Writes the static HTML report | 8 |
| `README.md`, `demo/` | Shorter README with the GIF; updated scripts | 8 |
| `src/cli.py` | New commands, and fixes to the review commands | 2 to 8 |
| `src/judge.py`, `src/labelers.py` | New judge; `LLMLabeler` uses `ModelClient` | 9 |

Before a component is built, its section above turns these rows into exact steps, function signatures and tests.

### Done when

- [ ] Unit tests cover each component with `FakeClient` and pass in CI.
- [ ] A recorded run replays with the network off and gives the same proposal and steps.
- [ ] Editing the system prompt without recording again makes CI fail.
- [ ] The agent has an automation rate and a result for each limit on the held-out comments.
- [ ] A comment the agent is unsure about reaches a person, and the final label says who made it.
- [ ] One change and one model switch are compared, comment by comment.
- [ ] A pull request that adds false positives to one slice fails.
- [ ] The report opens as a local file and shows a good run, a stopped run, the eval and a comparison.

---

## Working notes

Not part of the design. Every open question must be answered before we build.

### Decisions so far

Made on Dec 23, 2026, unless noted.

1. **The agent may decide some cases alone, for both `violating` and `ok`.** Unsure cases go to a person. This replaces
   the "labeling without a human" non-goal and rule 3, and answers open question 3.
2. **Reviewer disagreement feeds the next version.** We change the prompt, policy, tools, thresholds or model, never the
   model's weights.
3. **Noticing that the world has changed is designed for, but left out of the demo.**
4. **Add about 300 public comments from Civil Comments** (CC0) to the 18 handwritten items. This answers open question 2.
5. **Models can run locally through Ollama**, so that recording isn't held back by a daily request limit.
6. **The [metrics](#metrics) are agreed:** automation rate is the top line, and precision and recall are limits.
7. **Build on what exists, in four phases with one pull request each** (Dec 30). The LLM judge comes after the demo.

### Open questions

1. **What does the judge score?** *Proposal:* whether the reason is supported by the item and the cited policy rule.
   The golden set already checks the label, so judging the label again adds little.
2. **Where do the extra golden items come from?** Answered by decision 4 above. *Earlier proposal:* write them by hand, 60 to 80 in total. Real Hacker News comments are more realistic, but this repository is public, and it would publish real people's comments marked "violating". The same concern applies to usernames in recordings of `lookup_author`.
3. **Is auto-labeling in scope?** Answered by decision 1 above. *Earlier proposal:* leave it out. With 60 correct `ok` items and no mistakes, the real false positive rate could still be about 5%.
4. **Is human approval a plain command or a LangGraph port?** *Proposal:* a plain command first, because the main promise depends on it. LangGraph stays optional.
5. **What does Promptfoo add?** *Proposal:* a thin config that replays the same recordings, so there is one source of truth for scores.
6. **What are the pass marks for the agent?** Answered by the limits in [Metrics](#metrics).
