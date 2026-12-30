# Working in this repository

A content review system: an agent proposes labels, a human decides, and every change is measured on frozen data.

**Design first.** `docs/designs/DESIGN.md` is the main design doc. It covers the whole platform and each component's status.
Each phase has its own detailed doc next to it, such as `phase-1.md`, linked from there.

- Don't write code for a component until its phase doc and its row in `DESIGN.md` are both marked `approved`.
- While designing, ask questions and challenge the idea. Don't just agree. Prose and diagrams, no code.
- Work in this order: agree on the problem, argue about a proposal, then write the doc one section at a time. Test it with
  the `goldfish` skill, and the owner approves it. Only then build, `verify`, and do the harsh review.
- When building, follow the approved design. If you need a file it doesn't list, stop and raise it.
- When something changes, update the doc in the same pull request. Keep the README of each folder you touch correct.

**Code**

- Plain and readable. Standard library only in the core.
- Write the tests first. `python3 -m unittest discover -s tests -t .`
- After a code change, run the `verify` skill before calling the work done.
- `run_tool()` and `agent()` in `src/agent.py` are written by hand by the owner. Propose changes to them; don't make them.
- Never commit keys or `.env`.
