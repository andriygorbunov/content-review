# tests

Run from the repository root: `python3 -m unittest discover -s tests -t .`

| File | What it covers |
|---|---|
| `test_agent.py` | The tools, `run_tool()` and the agent loop, driven by `FakeClient`. |
| `test_models.py` | Turning Groq's `tool_use_failed` error into a bad tool call the model can fix. |

No network or key is needed. CI doesn't run these yet, and the evals, freezing and kappa code have no unit tests.
