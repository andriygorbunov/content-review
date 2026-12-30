# tests

Run from the repository root: `python3 -m unittest discover -s tests -t .`

| File | What it covers |
|---|---|
| `test_agent.py` | The tools, `Trace`, the `agent_runs` table, `run_tool()` and the agent loop, driven by `FakeClient`. |
| `test_models.py` | The model client: tool calls the provider rejected, reading arguments, the request body, errors and timeouts, and settings from the environment. |

No key or outside network is needed. `test_models.py` starts a small server on localhost for the HTTP tests. CI doesn't run these yet, and the evals, freezing and kappa code have no unit tests.
