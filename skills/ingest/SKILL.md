---
name: ingest
description: Turn documents into searchable Markdown and their content into LeanWiki records. Use when the user drops a PDF, Word, PowerPoint, Excel, HTML, CSV or image file into inbox/, hands you a document, or when the session start says sources wait to be extracted.
---

# Ingest a document

A document comes in once, as a source: its text in `sources/<day>-<name>.md`, the original in the storage folder. What in it is knowledge for this project becomes records, each a claim with the source cited. The repo must be a LeanWiki (`leanwiki.yaml` exists); if not, use the setup skill first.

1. **Convert.** The session start converts what is in `inbox/` already. For a file elsewhere: `python3 .leanwiki/lw.py ingest <file>` (it is copied, not moved). `python3 .leanwiki/lw.py ingest --list` shows what waits.
2. **A meeting?** A transcript or meeting notes go through the meeting skill instead. One that came in through the inbox: `git mv sources/<file>.md meetings/raw/<file>.md` (`mkdir -p meetings/raw` first), then the meeting skill.
3. **No text yet** (`text: pending` in the header, e.g. a scanned PDF or an image): open the original the header names (a `storage:` path is relative to the storage folder in `leanwiki.yaml`), read it, write its text under the header, and set `text: written`. For a long PDF read it in page ranges.
4. **Extract.** Read the source. For every statement in it that should outlive the document (a price, a term, a rule, a date, who does what): `python3 .leanwiki/lw.py similar "<the claim>"`, then `add` (with `--source sources/<file>.md`), `confirm` or `supersede`. A figure the wiki keeps: `fact set <key> <value> --source sources/<file>.md`. Something to do: `task add` with a `--done-when`. A decision only when the document records one that was taken (a signed offer, an accepted quote). A record is one claim, not a copy of the document: the source stays searchable as it is. When you cannot tell whether a claim replaces a current record or stands beside it, ask the user and write nothing for it.
5. **Finish.** Set `extracted: <today>` in the source's header, run `python3 .leanwiki/lw.py check`, and commit the source with what you wrote (only those files; `git status` shows them).

Without a storage folder on this machine the original stays in `inbox/processed/`, which git ignores: suggest a storage folder to the user (`storage:` in `leanwiki.yaml`) when the team shares documents. A better reader is used when it is installed: `pip install markitdown` reads more formats and layouts, and `pdftotext` (poppler) is used for PDFs.
