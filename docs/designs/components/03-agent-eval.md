# Agent eval

**Status:** skeleton · **Depends on:** [record and replay](02-record-replay.md)

## 1. The problem

We don't know how good the agent is. The evals score labelers that map text to a label. The agent works on an item
in a thread, and it can stop with no label, which the current metrics can't express.

## 2. Goals and non-goals

*To design.*

## 3. Technical plan

*To design.* Starting points to argue with:

- Replay the agent over every golden item and reuse the metrics in `evals.py`.
- Report coverage next to precision and recall, overall and per slice (D9).
- Compare with `keyword-v2` on the same snapshot.

## 4. Alternatives considered

*To design.*

## 5. Detailed implementation

*To design.* Expected files are listed in the [system doc](../system.md#5-detailed-implementation).

| File | Change | Why |
|---|---|---|

## 6. Tests and done when

*To design.*

## 7. Open questions

1. Does a stopped run on a violating item count against recall, or only against coverage?
2. Do we also score behavior, such as reading the policy before submitting?
3. How do agent results fit in `eval_runs`, so that `history` and `compare` keep working?
4. `labeler_version` doesn't know about the agent's prompt and tools. What identifies an agent version?

## 8. Goldfish log

| Date | Check | Result | What changed in the doc |
|---|---|---|---|
