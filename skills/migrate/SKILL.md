---
name: migrate
description: Migrate a Markdown file of a LeanWiki repo into records without losing a line, with a classifier agent, a second agent that checks it, and a coverage proof. Use when the user wants to turn a memory file, notes or a long document into LeanWiki records.
---

# Migrate one file into records

Work on one file at a time. A file of claims becomes records; a to-do list or a task table becomes tasks (the classifier's `task` action); a file can hold both. The repo must already be a LeanWiki (`leanwiki.yaml` exists); if not, use the setup skill first.

1. **Committed first.** The file must be committed and unchanged: `git status <file>`. The migration proves coverage against that committed text.
2. **Measure before.** If `eval/questions.yaml` exists, run `python3 .leanwiki/lw.py eval run --retrieval-only` (and `eval run` when an agent may answer) and note the result file.
3. **Skeleton.** `python3 .leanwiki/lw.py migrate skeleton <file>` splits the file into units and writes the overlay it names (under `.leanwiki/migrations/`).
4. **Classify.** Spawn the `leanwiki:classifier` agent with the file's path. It fills in the overlay and iterates until `migrate check` is clean.
5. **Check.** Spawn the `leanwiki:classification-checker` agent with the same path. It sees only the file and the overlay, and fixes what it finds.
6. **Prove.** `python3 .leanwiki/lw.py migrate check <file>` must end with `0 finding(s), 0 lost`. Show the user the counts.
7. **Apply, after the user agrees.** `python3 .leanwiki/lw.py migrate apply <file>`. Nothing is committed yet; the output names the command that undoes exactly this migration. Afterwards the kept part of the file may still describe the old way ("append here"): propose an edit to the user.
8. **Measure after.** Run the same benchmark again and `python3 .leanwiki/lw.py eval compare <before> <after>`. A lost question means: do not commit, find out why.
9. **Commit** the records, the tasks, the ledger, the views, the rewritten file and the overlay together. Then look for what still points at the old file (instructions, agents, hooks) and propose repointing it.

Records the classifier flagged as replaced by a later one: supersede them after the migration (`lw.py supersede <id> …`), one by one, with the user.
