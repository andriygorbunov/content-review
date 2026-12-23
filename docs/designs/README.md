# Designs

We design first, then build one component at a time, then make the demo. The working method is the
[Elephant-Goldfish model](https://drensin.medium.com/elephants-goldfish-and-the-new-golden-age-of-software-engineering-c33641a48874):

1. **Elephant.** One long session where we argue about the approach. No code.
2. **Design doc.** The result is written here, section by section. The doc is the source of truth, not the chat.
3. **Goldfish.** Fresh sessions that see only the doc and the files it names. They run [three checks](goldfish/README.md).
   When a goldfish gets something wrong, fix the doc, not the chat.
4. **Human approval.** Set the status below to `approved`.
5. **Build.** A fresh session implements the approved doc. A file that isn't in the doc's file list means the doc gets discussed first.

## Status

Statuses: `skeleton` → `draft` → `goldfish` → `approved` → `built`.
No component is built until both its own doc and the system doc are `approved`.

| Order | Doc | Status | Depends on |
|---|---|---|---|
| 0 | [System](system.md) | draft | |
| 1 | [Agent robustness](components/01-agent-robustness.md) | skeleton | system |
| 2 | [Record and replay](components/02-record-replay.md) | skeleton | 1 |
| 3 | [Agent eval](components/03-agent-eval.md) | skeleton | 2 |
| 4 | [Golden set and LLM judge](components/04-golden-set-and-judge.md) | skeleton | 3 |
| 5 | [CI gates](components/05-ci-gates.md) | skeleton | 3 |
| 6 | [Human approval](components/06-human-approval.md) | skeleton | 1 |
| 7 | [Report and demo](components/07-report-and-demo.md) | skeleton | 2, 3 |

New docs start from [TEMPLATE.md](TEMPLATE.md).

[`docs/DESIGN.md`](../DESIGN.md) is the record of iteration 1 and holds decisions D1 to D5.
Where it and an approved doc here differ, the approved doc wins.
