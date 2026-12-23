# Human approval

**Status:** skeleton · **Depends on:** [agent robustness](01-agent-robustness.md)

## 1. The problem

The agent's proposal is saved in `agent_runs` and stops there. The promise is that a human approves it, but there is
no command to approve or reject one, so agent work never becomes a label.

## 2. The technical plan

*To design.* Starting points to argue with:

- List pending proposals, then approve or reject each one with a person's name.
- The label belongs to the person and links back to the agent run.
- A rejection keeps the human's own label, which is a candidate for the golden set.
- The current review commands accept bad input: `review-label` takes an unknown review or item, and `review-complete`
  reports success for a review that doesn't exist. Approval shouldn't be built on that without fixing it.

## 3. Alternatives

*To design.*

## 4. Detailed implementation

*To design.* Expected files are listed in the [system doc](../system.md#4-detailed-implementation).

| File | Change | Why |
|---|---|---|

### Done when

*To design.*

---

## Working notes

Not part of the design. The open questions must be empty before the readiness check.

### Open questions

1. System doc questions 3 and 4 come first.
2. Is approval part of an open review, or a separate queue?
3. Where do stopped runs go, so that a human still sees those items?
4. Can an approved label be changed?

### Goldfish log

| Date | Check | Result | What changed in the doc |
|---|---|---|---|
