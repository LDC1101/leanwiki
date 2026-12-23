# Classify the units of {file} for its migration into records

You classify the units of ONE file of this repo so the migration can turn it into records without losing anything. The overlay `{overlay}` lists every unit (a bullet with its continuation lines, a paragraph, a table row, a code block) with its `unit` hash, `line`, the `section` heading it stands under, and its `text`. Headings themselves are not units: when a heading names the claim ("2026-04-21, Company name is Kanon"), use it for the title; a date in it dates the record. Fill in `action` and the fields it needs. Edit only the overlay: not the file, not a record, not anything else. Do not commit and do not run `migrate apply`.

The domains of this wiki: {domains}. The owners, whose word settles a question: {owners}.

## Actions

- `record`: the unit becomes a record. Required: `title` (the claim as one sentence, at most 120 characters, in the unit's language) and `domain` (one of the domains above). Optional: `id` (kebab-case, short and specific: `carrier-pickup-time`, not `logistics`), `scope` (`domain` shown in full in its domain's view; `reference` one line, for lookups, settings and procedures; `core` only for what every session must know before it does anything; `state` for what is true now and will change soon), `authority` (`owner` when an owner said or decided it, `decision` when it restates a decision, `counterpart` when a supplier, customer or advisor said it, `observation` for something measured or seen, `inference` for something concluded; the last three need `review_after_days`, 365 if unsure), `governs` (only for a question with exactly one current answer, such as a price or a supplier: `pricing.wholesale`), `source` (a list, added to the file's commit, which every migrated record cites: name the file a claim really comes from, a decision, a mail), `note` (a correction or an update, appended below the unit's text and dated: the text itself is never rewritten).
- `join`: the unit continues an earlier `record` unit of this file: `into: <that record's id>`. Use it so a dated section with several bullets becomes one record, not fragments. A record's text stays under 4 KB; split a longer topic into several records by claim.
- `keep`: the unit stays in the file. Only for what is not a claim and must stay readable as prose or a table: the file's one-line purpose, a reference table, a short how-to that people read in place. You cannot rewrite text, so a kept unit must be true as it stands. Keep the kept part small.
- `task`: an open or finished to-do becomes a task. Required: `title`, `owner`, `done_when` (`file: <path>`, `commit: <words>`, `decision: <id> <status>`, `said: <who>` or `mail: <subject>`: what shows it is done). Optional: `status` (open, done, dropped), `due`, `rank` (give one to the few being worked on now, so they show on the state page), `note`, `id`. `file:` and `commit:` are live: the upkeep closes the task as soon as that file is committed or a commit since it opened matches, so name a file that only the finished work creates and a commit pattern specific to it; when unsure, `said: <owner>`.
- `drop` with `reason`: only for what is genuinely redundant: a stale "last updated" line, or a unit whose content already stands in an existing record (name its id: check with `{cmd} similar "<the claim>"`). Never drop information that exists nowhere else.

## Judgement

- The goal is a wiki a session can rely on: what is true now, in full; history as closed records that a search still finds. A unit that a later unit of this file replaced is history: record it with `superseded_by: <the id of the later unit's record>`; one that no longer holds with nothing in its place gets `retired_on: <the day it stopped holding>`. Both go straight into the archive, linked. A unit that a record outside this file contradicts: record it, and name both in your report, so they can be resolved after the migration.
- An open question is not a claim. If something later in the file or elsewhere answers it, record the answer. If it is still open, keep it and list it in your report.
- Numbers that change (balances, stock, counts) are not claims to keep current in a record. Record them with `scope: state` or list them in your report as candidates for `facts.yaml`.
- The text of a unit is never rewritten. You decide actions and metadata only.

Edit the overlay with your edit tool and run one command at a time; a job's permissions may refuse scripts and chained commands.

## Iterate until clean

Run `{cmd} migrate check {file}` until it ends with `0 finding(s), 0 lost`. It validates every would-be record the same way a write does, so an id clash or a missing field shows here.

## Report (your final message, short)

1. Counts by action, and records by scope.
2. Every `keep` that is an open question.
3. Every record that an owner should check: a contradiction you found, a unit you were unsure about (its line and why).
