# Golden set and LLM judge

**Status:** skeleton · **Depends on:** [agent eval](03-agent-eval.md)

## 1. The problem

The golden set has 18 items, so one item moves the score by several points and kappa means little. Nothing checks the
agent's reasons either: a right label with a wrong reason looks like a success. `LLMLabeler._call()` is still a stub,
so there is no single-prompt model to compare the agent with.

## 2. Goals and non-goals

*To design.*

## 3. Technical plan

*To design.* Starting points to argue with:

- Grow the golden set to 60 to 80 items, with enough in each slice to report.
- The judge scores whether the reason is supported. `agreement.py` already measures kappa between raters.
- The judge uses a different model from the agent.
- `LLMLabeler` calls the shared `ModelClient`.

## 4. Alternatives considered

*To design.*

## 5. Detailed implementation

*To design.* Expected files are listed in the [system doc](../system.md#5-detailed-implementation).

| File | Change | Why |
|---|---|---|

## 6. Tests and done when

*To design.*

## 7. Open questions

1. System doc questions 1 and 2 come first.
2. How many reasons will a human rate, and is that done before seeing the judge's score?
3. What kappa is good enough to trust the judge?
4. How are items split, so that prompts aren't tuned on the items that score them?

## 8. Goldfish log

| Date | Check | Result | What changed in the doc |
|---|---|---|---|
