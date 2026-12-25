---
name: setup
description: Set a repo up as a LeanWiki, an LLM wiki that maintains itself. Use when the user wants to set up LeanWiki, turn a repo's knowledge into records, give their agents a memory that stays small, or build an assistant or company operating system on a repo.
---

# Set up LeanWiki in this repo

LeanWiki turns a repo's knowledge into small validated records and generates what agents read from them. Setup copies the engine into the repo (`.leanwiki/`), so the gate and the upkeep run for everyone who commits.

## 1. Look first, change nothing

Run `leanwiki scan` in the repo. It shows what every session loads now (including what SessionStart hooks print), the largest Markdown files, and heavy files in git (spreadsheets, decks, images, video) that belong in a storage folder. Tell the user what you found in a few lines.

The repo must be a git repo. If it is not, ask before running `git init`.

## 2. Ask, in one message

- **Domains**: the areas the project's knowledge falls into, as single lowercase words. Propose them from the repo's folders and documents (for a company: product, sales, operations, finance; for software: architecture, api, deploy).
- **Owners**: the people whose word settles a question, as initials.
- **Storage folder** (optional): a folder beside the repo for heavy files, for example a synced drive.
- **Where unattended jobs will run**: this machine (and does it sleep?), a server, or GitHub Actions for the upkeep only.
- **Alerts** (optional): a shell command that reads a message on stdin and sends it (a chat webhook with curl, `mail`).

## 3. Set up

Tell the user that setup first copies the whole repo, git history and uncommitted files included, to a folder beside it, so nothing can be lost. Then run:

```
leanwiki init . --name "<project>" --domains <d1,d2,…> --owners <ab,cd> [--storage <path>]
```

If the user named an alert command or jobs, add them to `leanwiki.yaml` (`alert: "<command>"`, `jobs: {upkeep: {every_hours: 24}, review: {every_hours: 168}}`). Run `python3 .leanwiki/lw.py check`, then commit the setup on its own: the files init lists as written or changed, plus `.claude/settings.json`, `.gitattributes` and `CLAUDE.md`. Leave the user's unrelated uncommitted work out of it.

## 4. What comes next

Offer these, in this order, and do only what the user agrees to:

1. **The question set** before any migration (`python3 .leanwiki/lw.py prompt questions`, or the benchmark skill), so a migration can be measured.
2. **Migrate** the file every session loads first, then the long documents, one file at a time (the migrate skill).
3. **Existing task lists** (a TODO file, an action-items table) migrate as tasks with the same migrate skill; until then, tell agents which list is in force.
4. **Heavy files**: move the ones the scan listed into the storage folder and name them in records as `storage:<path>`. Moving files is the user's decision; propose it, do not do it unasked.
5. **What comes in later**: documents go into `inbox/` (the ingest skill turns them into sources and records), meeting transcripts through the meeting skill.
6. **Schedule the jobs**: `python3 .leanwiki/lw.py schedule launchd|cron|systemd|github` prints the schedule for the host the user chose. The upkeep needs only git and Python; the weekly review needs an agent; a laptop that sleeps delays every job.

For a team: every clone runs `python3 .leanwiki/lw.py init --hooks` once, so its gate and upkeep run too.
