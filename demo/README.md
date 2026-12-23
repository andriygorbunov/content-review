# demo

Each script creates its own database. Run from anywhere; `NOPAUSE=1` skips the key presses.

| Script | Shows |
|---|---|
| `0_human_loop.sh` | A human review, then how well the keyword labelers agree with that human. |
| `1_drift.sh` | Live edits change the live score, and the frozen score holds. |
| `2_hillclimb.sh` | Finding errors, fixing them, and spotting what the fix broke. |
| `3_llm.sh` | The LLM labeler. **Doesn't run yet:** `LLMLabeler._call()` is a stub. |
| `_lib.sh` | Shared helpers. |
