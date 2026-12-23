# Designs

We design first, then build one component at a time, then make the demo. The method is Dave Rensin's
[Elephant-Goldfish model](https://drensin.medium.com/elephants-goldfish-and-the-new-golden-age-of-software-engineering-c33641a48874).
The elephant is one long session that knows everything we discussed. A goldfish is a new session that knows only the doc.

**Grow the elephant. No code.**

1. **Load context.** A new session reads the docs and says how the system works today. Correct it right away.
2. **Interview.** The owner describes what they want. The AI asks questions and challenges the answers for 20 to 30
   minutes, until the problem and the "done when" list are clear. If it starts agreeing with everything, push back.
3. **Proposal.** The AI proposes the first solution in prose and diagrams, and the owner argues with it. Don't rush this.

**Write the doc.**

4. Start from [TEMPLATE.md](TEMPLATE.md). Write one section at a time in the same session, and agree on each before the next.

**Test it on goldfish.**

5. Run the [three checks](goldfish/README.md): comprehension, critic, readiness. Fix the doc, not the chat.
6. The owner reads the doc and approves it.

**Build.**

7. A new session gets the approved doc and follows it exactly.
8. [Verify](../../.claude/skills/verify/SKILL.md): run the real program and try to break it. The goldfish checks test the
   doc, and this tests the result. A wrong assumption found here goes back into the doc.
9. [Harsh code review](goldfish/README.md#after-the-code-harsh-review), repeated until only trivial points are left.

## Status

`skeleton` → `interview` (steps 1 to 3) → `draft` (step 4) → `goldfish` → `approved` → `built`.
No component is built until both its own doc and the system doc are `approved`.

| Order | Doc | Status | Depends on |
|---|---|---|---|
| 0 | [System](system.md) | interview | |
| 1 | [Agent robustness](components/01-agent-robustness.md) | skeleton | system |
| 2 | [Record and replay](components/02-record-replay.md) | skeleton | 1 |
| 3 | [Agent eval](components/03-agent-eval.md) | skeleton | 2 |
| 4 | [Golden set and LLM judge](components/04-golden-set-and-judge.md) | skeleton | 3 |
| 5 | [CI gates](components/05-ci-gates.md) | skeleton | 3 |
| 6 | [Human approval](components/06-human-approval.md) | skeleton | 1 |
| 7 | [Report and demo](components/07-report-and-demo.md) | skeleton | 2, 3 |

## Notes

- [`docs/DESIGN.md`](../DESIGN.md) is the record of iteration 1 and holds decisions D1 to D5. Where it and an approved
  doc here differ, the approved doc wins.
- The `README.md` in each code folder gives a new session quick context. AI-written ones are often wrong, so the owner
  checks them. They can go once the design docs mention every code file.
