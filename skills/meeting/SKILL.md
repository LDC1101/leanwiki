---
name: meeting
description: Process a meeting transcript or rough notes into clean notes, decisions, records and tasks, with a second agent that reviews the result against the wiki before anything is replaced or committed. Use when the user gives you a transcript, recording notes or minutes, or a file waits in meetings/raw/.
---

# Process a meeting

The repo must be a LeanWiki (`leanwiki.yaml` exists); if not, use the setup skill first.

1. **The transcript in `meetings/raw/`.** Ask for the meeting's date when it is not in the file. A file anywhere else, in any format: `python3 .leanwiki/lw.py ingest <file> --meeting --day <YYYY-MM-DD>`. One that came in through the inbox: `git mv sources/<file>.md meetings/raw/<file>.md`. Text pasted into the chat: write it to `meetings/raw/<YYYY-MM-DD>-<slug>.md` as it is.
2. **Process.** Spawn the `leanwiki:meeting-processor` agent with the transcript's path. It writes the notes to `meetings/<same name>.md`, adds the new decisions, records and tasks, and reports what it wrote and what it could not settle. It does not commit.
3. **Review.** Spawn the `leanwiki:meeting-reviewer` agent with the notes' path and the ids of the new decisions, and nothing of the processor's report: it reads the files itself.
4. **Act on the verdict.**
   - `BLOCKED`: show the user the required corrections and commit nothing. Correct the notes, decisions or records (or have the processor run again), then review again.
   - `APPROVED_WITH_NOTES`: make the listed corrections (supersede or retire a record, add the missing section), then go on.
   - `APPROVED`: go on.
5. **Replace what the meeting replaced.** For every supersession the reviewer verified: `python3 .leanwiki/lw.py decide supersede <old id> --title "…" --owner <who decided> --body "…" --evidence meetings/<notes>.md --decided-on <the meeting's day>`, and add a line to the notes' Contradictions and supersessions section: `<old id> superseded by <new id> on <day>`.
6. **Questions.** Ask the user the questions for an owner from the processor's and the reviewer's reports. Write the answers through the same commands, with `--source "said: <owner>, <day>"`.
7. **Commit.** `python3 .leanwiki/lw.py check`, then commit the transcript, the notes and what the pipeline wrote (only those files; `git status` shows them) as `Process meeting: <day> <slug>`.
