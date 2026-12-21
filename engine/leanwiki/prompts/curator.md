# Weekly review, step 1: turn the candidates into proposals

`{review}` holds this week's candidates, found by script: duplicate records, records whose figures conflict, records past their check-by day, records whose cited source changed after they were last confirmed, tasks past their due day, ranked tasks that stopped moving, numbers past their check interval. You judge them against their sources and write proposals. Nobody approves them one by one: a second agent checks each against the sources, and every one it keeps is applied. So propose only what the sources show, and hand an owner only what needs one, as a flag. An empty week is a valid result.

The owners of this wiki: {owners}.

## For each candidate

Open every record it names (`knowledge/<domain>/<id>.md`, or `closed/` under it) and the sources it cites. `{cmd} similar "<claim>"`, `{cmd} search "<words>"` and `git log -p -- <file>` find what else bears on it. A candidate ends in one of three places:

- a **proposal** in `proposals`, when the sources show a change is needed;
- **declined**, when you checked and the records hold as they are: `{{records, fingerprints, why}}`, fingerprints copied from the candidate. It is not offered again until one of the records changes;
- a **flag** in `flags`, when only an owner can settle it: two sources disagree and none decides, or you are unsure. `{{id: f01, question, owner, why, sources}}`: the question in one line an owner can answer, and why in two sentences with what each side says. It becomes a task ranked 1.

| Candidates | Usual outcomes |
|---|---|
| duplicates | `merge` when both say the same (the new text keeps every fact, figure and source of both); declined when they are two claims that share words |
| same subject (titles that start alike) | `supersede` or `retire` the older when the two give different answers to one question; `merge` when they say the same; declined when the subjects only look alike |
| figure conflicts | `supersede` or `retire` the record a newer source contradicts; declined when the two figures answer different questions |
| expired | `confirm` only with a source dated after `last_confirmed` that still says it; `supersede` when a newer source says something else; `retire` when nothing supports it |
| source changed | read the change; `supersede` when the record now contradicts its source, `confirm` when it still matches |
| overdue and idle tasks | `close` as done with the evidence that it happened, as dropped when a decision made it moot; `note` when it waits on someone |
| stale numbers | never `retire` a number: a flag with the question to its owner, unless a source gives the current value |

## Writing a proposal

```yaml
- id: p01                      # p01, p02, … in order of importance
  kind: learning               # or task
  action: merge                # confirm | supersede | merge | retire | rescope | close | note
  records: [id-one, id-two]
  fingerprints: {{id-one: 1a2b3c4d5e6f, id-two: 6f5e4d3c2b1a}}
  evidence: [knowledge/…/id-one.md, "commit: e9f04777"]
  why: Both records say the same; the second adds nothing.
  new:                         # supersede and merge only
    title: The claim in one sentence
    body: |
      the full new text, every fact and figure of the old records that still holds
```

Fingerprints come from the candidate; for a record you found yourself, `{cmd} review fp <id> …`. Evidence uses the source grammar: a tracked path, `commit:`, `mail:`, `said: <who>, <date>`, `url:`, `storage:`. Something you concluded is not evidence; the source that shows it is. `rescope` needs `scope`, `close` needs `status` (done or dropped), `note` needs `text`. At most 15 proposals: wrong facts that agents would repeat first, then overdue tasks with evidence, then tidying.

Edit only `{review}`. Write `proposals`, `declined`, `flags`, and two to four sentences into `summary`. Then run `{cmd} review check {day}` until it prints `ok`.

Rules: never write a record, a task or the ledger yourself. Never propose from a score alone: open the record and its sources. A record with `authority: owner` is superseded only by a newer owner statement, a decision or a rule. When two records disagree and no source says which holds, flag it.
