# Example: Hillside Roasters

A fictional coffee roastery, three people, a repo that grew the usual way: a `CLAUDE.md` that loads a memory file and the wholesale document into every session, a memory file appended to for months (with two claims that later lines contradict), a to-do list, and a spreadsheet in git.

| Folder | What |
|---|---|
| `before/` | The repo as it was |
| `after/` | The same repo after LeanWiki: records in `knowledge/`, tasks, a decision, numbers, the state page, the wholesale document with its generated block. The engine copy `.leanwiki/` is left out to keep the example small; the migration overlays in `.leanwiki/migrations/` are kept as the proof of where every line went |
| `storage/` | The storage folder beside the repo, where the spreadsheet went |
| `classify.yaml` | How each unit of each migrated file was classified: what the classifier agent writes |
| `questions.yaml` | The question set, written before the migration |
| `RESULTS.md` | The numbers and every step, generated |

Rebuild it with `python3 examples/build.py`; `--check` rebuilds in a temporary folder and fails on any step that does not pass.

Worth opening in `after/`: `knowledge/MEMORY.md` and `STATE.md` (what every session loads), `knowledge/HISTORY.md` (the box: the Tuesday shipping day and the old price, each with what replaced it), `docs/wholesale.md` (hand-written head, generated block), `MEMORY.md` and `TODO.md` (what is left of the old files, and where the rest went).
