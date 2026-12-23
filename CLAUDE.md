# Working in this repository

A content review system: an agent proposes labels, a human decides, and every change is measured on frozen data.

**Design first.** Read `docs/designs/README.md` for the method and the status of each component.

- Don't write code for a component until its doc and `docs/designs/system.md` are marked `approved`.
- While designing, ask questions and challenge the idea. Don't just agree. Prose and diagrams, no code.
- When building, follow the approved doc. If you need a file it doesn't list, stop and raise it.
- When something changes, update the doc in the same pull request. Keep the README of each folder you touch correct.

**Code**

- Plain and readable. Standard library only in the core.
- Write the tests first. `python3 -m unittest discover -s tests -t .`
- After a code change, run the `verify` skill before calling the work done.
- `run_tool()` and `agent()` in `src/agent.py` are written by hand by the owner. Propose changes to them; don't make them.
- Never commit keys or `.env`.
