# Record and replay

**Status:** skeleton · **Depends on:** [agent robustness](01-agent-robustness.md)

## 1. The problem

An agent run can't be repeated. The snapshot fixes the content, but each run calls a live model. CI has no key, so it
can't run the agent at all. `agent_steps` stores what happened, but nothing can play it back, and the database is
gitignored.

## 2. The technical plan

*To design.* Starting points to argue with:

- Follow D6, D7 and D8 in the [system doc](../system.md#proposed-decisions).
- Recording and replaying wrap a `ModelClient`, so the agent loop doesn't change for model calls.
- `lookup_author` is the first live tool, and the only one whose results are recorded.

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

1. What exactly goes into the request key, and in what stable order?
2. One file per run, or one per request?
3. Is a missing recording a hard error everywhere, or only in CI?
4. Which author fields are needed, and can the username be left out of the file?
5. The seed's authors are made up. Which snapshot does `lookup_author` run on?

### Goldfish log

| Date | Check | Result | What changed in the doc |
|---|---|---|---|
