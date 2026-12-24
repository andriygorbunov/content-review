---
name: verify
description: "Check a change to the content review CLI by running it and trying to break it. Use after changing src/, seed_demo.py, policy.md, data/ or demo/, before calling the work done. Not for docs-only changes."
---

Run everything from the repository root, with a new database so old results can't hide a problem:

```bash
export CR_DB=$(mktemp -d)/verify.db
```

1. **Unit tests:** `python3 -m unittest discover -s tests -t .`
2. **Normal path:**
   ```bash
   python3 seed_demo.py
   python3 -m src.cli freeze --name base
   python3 -m src.cli eval --snapshot base --labeler keyword-v2 --min-precision 0.65
   python3 -m src.cli agreement --snapshot base --raters keyword-v2,golden --by-slice --min-kappa 0.40
   python3 -m src.cli verify --snapshot base
   ```
   Then run the commands your change touches, and check each point under "Done when" for the component in `docs/designs/DESIGN.md`.
3. **Try to break it.** Pick what fits the change: an unknown snapshot, item or labeler; empty, very long or non-English
   text; the same command twice; a missing key; a run that hits the step limit. A bad input should give a clear message
   and a non-zero exit code. It must never give a `violating` label.
4. **Agent changes:** if a model key is set, run `agent-run` on items 3, 12 and 15, three times each, because failures
   are intermittent. Without a key, say that the live agent was not checked.
5. **Clean up:** `git status` should show only your own changes. `seed_demo.py` rewrites `data/golden.jsonl`.

Report the commands you ran and what they printed, including anything that failed or that you skipped. Fix what your
change broke and run the check again. Report older problems, but don't fix them in the same change.
