# CI gates

**Status:** skeleton · **Depends on:** [agent eval](03-agent-eval.md)

## 1. The problem

CI protects only the keyword labeler. It doesn't run the unit tests, so a broken agent still shows green. The slice
gate isn't used, and it can't work in CI yet: it looks for an earlier run of the same labeler in a database that CI
creates from scratch.

## 2. Goals and non-goals

*To design.*

## 3. Technical plan

*To design.* Starting points to argue with:

- Run the unit tests on every push. This depends on nothing else and can go first.
- Compare with a baseline file in git (D10), and correct the README's claim about `--no-slice-regression`.
- Gate the replayed agent eval on precision, coverage and new false positives.
- Keep Promptfoo optional and running on the same recordings.

## 4. Alternatives considered

*To design.*

## 5. Detailed implementation

*To design.* Expected files are listed in the [system doc](../system.md#5-detailed-implementation).

| File | Change | Why |
|---|---|---|

## 6. Tests and done when

*To design.*

## 7. Open questions

1. Who updates the baseline, and how does a reviewer see that it was lowered?
2. `keyword-v2` is worse than `keyword` on the ambiguous slice. Which one is the baseline?
3. Do the replays need their own CI job?

## 8. Goldfish log

| Date | Check | Result | What changed in the doc |
|---|---|---|---|
