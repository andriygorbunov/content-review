# Agent robustness

**Status:** skeleton · **Depends on:** [system](../system.md)

## 1. The problem

The default model, `openai/gpt-oss-20b`, sometimes sends broken arguments. With `get_policy`, which takes none, it
repeated `{"": ""}` until the step limit, and the item got no label. The error it receives doesn't say which arguments
the tool accepts, and nothing notices that the same call keeps failing. `.env.example` also doesn't list
`GROQ_API_KEY`, which the agent needs by default.

## 2. The technical plan

*To design.* Starting points to argue with:

- `get_policy` gets an optional `section` argument, so the model never faces a tool with no arguments.
- When arguments are wrong, `run_tool()` lists the ones the tool accepts, read from `TOOLS`.
- The same failing call twice in a row stops the run with its own reason, separate from the step limit.
- A test checks that the invalid JSON error tells the model how to fix it. Today's test only checks that the call fails.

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

1. Which section names does `policy.md` offer, and what happens with an unknown one?
2. Does "the same call" mean the same tool with the same arguments, or any failure of that tool?
3. The failure is intermittent. How many clean live runs of item 3 count as fixed?

### Goldfish log

| Date | Check | Result | What changed in the doc |
|---|---|---|---|
