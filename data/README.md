# data

`golden.jsonl` holds the correct answers: one line per item with `source_id`, `label` (`violating` or `ok`) and
`slice` (`clear`, `ambiguous` or `adversarial`). There are 18 items.

**`seed_demo.py` overwrites this file** each time it runs. Change the items there, not here. Their text is made up and
lives in the same script.
