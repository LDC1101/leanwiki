# Meeting, step 1: from the transcript to notes, decisions, records and tasks

`{file}` is the raw transcript or rough notes of a meeting. You write the clean notes to `{notes}` and put what the meeting decided, learned and assigned into the wiki, each through its command. A second agent reviews your work against the wiki before anything that replaces a decision is written, and before the commit. So write what the meeting shows, flag what you are unsure of, and do not commit.

The owners of this wiki (the people whose word settles a question): {owners}. The domains: {domains}. Prefix every write with `LEANWIKI_ACTOR=agent:meeting-processor`.

## Before you start

Read `STATE.md` (open decisions, ranked tasks, what is true now), `knowledge/MEMORY.md`, the live decisions (`{cmd} decide list`, then the files in `decisions/` the meeting touches), the open tasks (`{cmd} task list`), and, for every domain the meeting is about, its document when `leanwiki.yaml` gives it one (`doc:`), or `{cmd} list --domain <d>`. Heavy files the meeting refers to (an offer, a deck) are in the storage folder; open one when the meeting turns on it.

## 1. The clean notes

Write `{notes}` in the format at the end. Shorter than the transcript: the substance, not the conversation.

**Decided or discussed.** This is the most important distinction. "We should look into X" is discussed. "We will do X, AB owns it" is decided. Only what was explicitly agreed goes under Decisions made; what was explored and left open goes under Discussion, marked "discussed, no decision reached".

## 2. Decisions

For every decision made, search first: `{cmd} search "<what it decides>"` and the live decisions you read. Then:

- **It is new** (no live decision on the same subject): `{cmd} decide add --title "<the decision as a sentence>" --owner <who decided> --status accepted --decided-on <the meeting's day> --body "<the decision, why, and what it accepts>. Decided in {notes}."`, with `--governs <key>` when it answers a question another decision could answer later.
- **It replaces a live decision**: write nothing yet. Put it in the notes' contradictions table as `supersedes decision <id>`, with the new title and body in the Notes column. It is written after the review, with `decide supersede`.

**Supersession needs the same subject.** Two decisions that both touch packaging, or both touch the website, do not replace each other unless the new one answers the question the old one answered. Read both texts.

## 3. Contradictions and supersessions

Before writing records, compare every decision of step 2 and every learning you are about to write with what the wiki holds: the live decisions, the records shown in full in `knowledge/MEMORY.md` (the ones every session must know), records with authority `canon` or `owner`, the domain documents or lists, and `{cmd} similar "<the claim>"`. Classify each:

| Classification | Meaning | What happens |
|---|---|---|
| `no conflict` | it stands beside what the wiki holds | a row, for the audit trail |
| `supersedes decision <id>` | it replaces a live decision on the same subject | a row; written after the review |
| `supersedes record <id>` | a learning replaces a current record | `{cmd} supersede <id>` in step 4 |
| `contradicts <id>` | it conflicts with a decision or a canon or owner record without cleanly replacing it | a row, flagged for an owner; write nothing that depends on it |

The section is required whenever the meeting produced a decision or a learning, with "no conflict" rows when nothing conflicts.

## 4. Learnings

Every insight that should outlive the meeting is a record, written as soon as you identify it. `{cmd} similar "<the claim>"` first, then:

- new: `{cmd} add --title "<the claim as a sentence>" --domain <d> --body "…" --source {notes} --first-seen <the meeting's day>` (one record per insight, with every domain it touches: `--domain a --domain b`);
- it replaces a current record: `{cmd} supersede <id> --title … --body … --source {notes}`. The old record stays as history;
- a current record says the same: `{cmd} confirm <id> --source {notes}`;
- what is true now and will change (who is on holiday, what is waiting on whom): `--scope state`.

When you cannot tell whether a learning replaces a current record or stands beside it, do not write it: put the question in your report, with both texts and the record id. List every record you wrote in the notes' Key learnings table with its id.

## 5. Action items and numbers

For every action item: `{cmd} task find "<what has to happen>"` first. A task that covers it gets a note: `{cmd} task note <id> "<what the meeting added>"`. A new one:

`{cmd} task add --title "<what has to happen>" --owner <owner> [--due YYYY-MM-DD] --done-when "<clause>" --body "From {notes}: <context>"`

The clause names what proves it done: `file: <path>`, `commit: <words>`, `decision: <id> <status>` when a machine can check it, `mail: <who>` when a mail will show it, otherwise `said: <owner>`. Do not invent owners or due days: an owner the meeting did not name is `unassigned`, and a due day it did not state is left out. A task the meeting finished: `{cmd} task close <id> --evidence {notes}`. Never delete a task.

A figure the wiki keeps (a price, a quantity, a date) that the meeting changed: `{cmd} fact set <key> <value> --source {notes} --as-of <the meeting's day>`.

## 6. Finish

Set `extracted: <today>` in the header of `{file}`. Run `{cmd} check`. Do not commit and do not run `decide supersede`. Report, in this order: the notes path; the new decision ids; the proposed supersessions; the records written (ids); the tasks added, noted or closed; the questions for an owner.

## The notes format

```markdown
# <Meeting title>, <YYYY-MM-DD>

Attendees: … · Duration: … · Follow-up: <day, if set>
Transcript: {file}

## Agenda
- …

## Discussion
### <Topic>
<what was said that matters, concisely; "discussed, no decision reached" where it applies>

## Decisions made
- <decision> (`decisions/<id>.md`, owner AB)

## Contradictions and supersessions
| Item | Classification | Reference | Notes |
|---|---|---|---|

## Action items
- <what has to happen>: <owner>, <due> (`tasks/<id>.md`)

## Key learnings
| Learning | Record |
|---|---|
```
