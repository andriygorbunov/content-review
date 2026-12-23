# Human approval

**Status:** skeleton · **Depends on:** [agent robustness](01-agent-robustness.md)

## 1. The problem

The agent's proposal is saved in `agent_runs` and stops there. The promise is that a human approves it, but there is
no command to approve or reject one, so agent work never becomes a label.

## 2. Goals and non-goals

*To design.*

## 3. Technical plan

*To design.* Starting points to argue with:

- List pending proposals, then approve or reject each one with a person's name.
- The label belongs to the person and links back to the agent run.
- A rejection keeps the human's own label, which is a candidate for the golden set.

## 4. Alternatives considered

*To design.*

## 5. Detailed implementation

*To design.* Expected files are listed in the [system doc](../system.md#5-detailed-implementation).

| File | Change | Why |
|---|---|---|

## 6. Tests and done when

*To design.*

## 7. Open questions

1. System doc questions 3 and 4 come first.
2. Is approval part of an open review, or a separate queue?
3. Where do stopped runs go, so that a human still sees those items?
4. Can an approved label be changed?

## 8. Goldfish log

| Date | Check | Result | What changed in the doc |
|---|---|---|---|
