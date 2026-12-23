# src

The whole platform. Python standard library only. Entry point: `python3 -m src.cli <command>`.

| File | What it does |
|---|---|
| `cli.py` | Every command. Parses arguments and prints; the logic is in the other files. |
| `config.py` | Reads settings and keys from the environment, then from `.env`. |
| `db.py` | SQLite schema, migrations and hashing. `CR_DB` sets the path. |
| `fetch.py` | Pulls a Hacker News thread into `items`, the live table that can change. |
| `freeze.py` | Copies `items` into a named snapshot and checks it for changes. |
| `labelers.py` | Text in, `(label, reason, confidence)` out. Two keyword versions; `LLMLabeler` is a stub. |
| `evals.py` | Scores a labeler against the golden set, overall and per slice, with a pass or fail gate. |
| `hillclimb.py` | Groups errors, sweeps thresholds, and compares runs. |
| `agreement.py` | Cohen's and Fleiss' kappa between raters. |
| `models.py` | `ModelClient.chat()` for Groq, Ollama and a scripted fake. |
| `tools.py` | The agent's three tools and the schemas the model sees. |
| `agent.py` | `run_tool()`, the agent loop, and the trace of each step. |

**Watch out for**

- Evals read `frozen_items`. Only `eval --live` and `demo-drift` read `items`, to show the problem.
- The agent writes to `agent_runs` and `agent_steps`, never to `labels`.
- `policy.md` and `data/golden.jsonl` are found relative to the current folder, so run from the repository root.
