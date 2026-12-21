---
name: benchmark
description: Write and run LeanWiki's benchmark, the fixed questions with known answers that every change to the wiki is measured against. Use before a migration, after a large change, or when the user asks whether the wiki still knows what it knew.
---

# The benchmark

The questions live in `eval/questions.yaml`. A fresh agent answers each from the repo at a commit; a script grades the answer. A question answered right before a change and wrong after it blocks the change.

- **No question set yet:** follow `python3 .leanwiki/lw.py prompt questions` to write one (20 to 40 cases), then `python3 .leanwiki/lw.py eval check` until it is clean. Commit the question set on its own.
- **Run:** `python3 .leanwiki/lw.py eval run` (answers, with an agent) or `eval run --retrieval-only` (no agent: does the search find a gold file in its first five hits).
- **Compare:** `python3 .leanwiki/lw.py eval compare <before.json> <after.json>` lists every lost case and exits 1 if there is one.
- **A pattern too narrow for a correct answer** is fixed in the question file in a commit of its own; then `eval grade` both runs again and say so. Never change the key to make a wrong answer pass.
