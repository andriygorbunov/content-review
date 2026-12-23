# Report and demo

**Status:** skeleton · **Depends on:** [record and replay](02-record-replay.md), [agent eval](03-agent-eval.md)

## 1. The problem

It takes a terminal and several commands to see what the project does. The README is long, and demo 3 can't run
because it depends on a stub.

## 2. Goals and non-goals

*To design.*

## 3. Technical plan

*To design.* Starting points to argue with:

- A `report` command writes one static HTML page from recordings and eval results. It needs no key and no server.
- It shows a proposed run, a stopped run and the eval results.
- The README opens with a short GIF of that page and gets much shorter.
- Built last, when the recordings are stable.

## 4. Alternatives considered

*To design.*

## 5. Detailed implementation

*To design.* Expected files are listed in the [system doc](../system.md#5-detailed-implementation).

| File | Change | Why |
|---|---|---|

## 6. Tests and done when

*To design.*

## 7. Open questions

1. Which two runs tell the story best?
2. Is the page committed, or published with GitHub Pages?
3. What happens to the four demo scripts?

## 8. Goldfish log

| Date | Check | Result | What changed in the doc |
|---|---|---|---|
