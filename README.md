# LeanWiki

A method for LLM wikis that maintain themselves. The knowledge grows with the project, an agent loads only what its task needs, and outdated knowledge is archived where a search still finds it.

This repo is the method and a working kit: an engine that runs in any git repo, a Claude Code plugin that sets it up and drives it, and a lab that tested it on fictional companies and personal projects.

## Install and start

In Claude Code:

```
claude plugin marketplace add LDC1101/leanwiki
claude plugin install leanwiki@leanwiki
```

Then, in the repo you want to turn into a LeanWiki, ask Claude to set it up (the `setup` skill). It surveys the repo, asks for the domains, the people whose word settles a question, and an optional folder for heavy files, and runs the setup. Before it changes anything, setup copies the whole repo, git history and uncommitted files included, to a folder beside it.

Without Claude Code, with any agent or none:

```
git clone https://github.com/LDC1101/leanwiki
python3 leanwiki/engine/lw.py init path/to/your-repo --domains product,sales --owners ab,cd
```

Requirements: git, Python 3.9 or newer, PyYAML. Setup copies the engine into the repo (`.leanwiki/`), so the gate and the upkeep run for everyone who commits, with or without the plugin. A colleague's fresh clone runs `python3 .leanwiki/lw.py init --hooks` once.

The commands, all as `python3 .leanwiki/lw.py <command>`:

| | |
|---|---|
| `similar`, `add`, `supersede`, `confirm`, `retire` | write a record; `search` finds anything, current or closed |
| `task`, `decide`, `fact` | tasks that close on their evidence, decisions, numbers |
| `migrate skeleton \| check \| apply` | turn a prose file into records, losslessly |
| `eval check \| run \| compare` | the question set every change is measured against |
| `review run` | the weekly review with two agents |
| `status`, `brief`, `scan` | the wiki's health, what a session sees first, a survey of any repo |
| `schedule launchd \| cron \| systemd \| github` | a schedule for the unattended jobs |

## The problem

The [LLM wiki](https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f) pattern lets an agent keep a wiki of Markdown files, so knowledge accumulates instead of being rediscovered on every question. After some months of daily use it produces a second problem: the wiki grows, and so does what every session has to read.

We run our company from such a repo: a lean founding team, a physical product, agents that read and write all day. One session loaded 145 KB before doing anything. The memory file had grown to 85 KB of appended paragraphs. Facts were restated in five places and contradicted each other. Closed tasks read as open, superseded decisions read as live, and the agents trusted all of it equally.

The pattern's answer is a periodic lint pass: ask the agent to look for contradictions and stale claims. That depends on someone asking, and on the agent finding what it was not told to look for. LeanWiki replaces the request with mechanics.

## Three rules

1. **Records are the truth. Every file an agent reads at length is generated from them.** A learning, a task, a decision, a number is one small file with a schema. The long documents are views, rebuilt from the records and never edited by hand.
2. **Every write goes through one command that checks it.** A check that fails refuses the write.
3. **What is loaded has a budget, what is old leaves the views, and both happen without a person.**

## Architecture

**Records.** One file per claim, Markdown with a YAML header:

```markdown
---
id: roastery-ships-wholesale-on-tuesdays
title: The roastery ships wholesale orders on Tuesdays only
domains: [logistics]
status: current
governs: wholesale.shipping-day
authority: counterpart
source:
  - "mail: wholesale terms, 2026-11-03"
first_seen: 2026-11-03
last_confirmed: 2026-11-20
review_after_days: 90
scope: domain
---

Wholesale orders ship on Tuesdays only. An order placed after Monday noon goes out a week later.
```

The title is the claim as a sentence. `source` is required: a file in the repo, or a typed reference such as `said:`, `mail:`, `commit:` or `url:`. `authority` says who stands behind the claim, and a weak one (an inference, an observation) must carry a review interval. `governs` names the question the record answers. `scope` decides where the record is shown: in full in every session, in full in its domain's document, as one line, or on the state page with an expiry.

**The ledger.** An append-only log of every write: when, who (a person, an agent, a job), what, and the evidence.

**Views.** Files generated from the records, each between markers that carry a hash of their content, so a hand edit or a stale copy is detectable. A view fits its budget by construction: the newest records in full while they fit, the rest as one line each, the oldest left to the full index.

**The state page.** The one file every session reads first: the current numbers, the ranked tasks, what is blocked, the decisions waiting for a person, and what is true right now and will change. It is generated as a whole and shrinks its sections until it fits its budget.

## What an agent loads, and how it finds the rest

An agent loads what its task needs and nothing else.

- **Always.** The state page and the index. The index holds in full the few records every session must know, and the rest as one line each: the title and the id, which is the file name. Often the line answers the question. If not, the id is the path (`knowledge/<domain>/<id>.md`).
- **For the domain at hand.** That domain's document, with its newest records in full.
- **On demand.** The full index (every current record, one line each, where a domain's lines go when it outgrows the two above), a single record, a heavy file behind its pointer, and the archive.

The archive is a labelled box. A record that was replaced, that no longer holds, or that became a decision leaves every loaded file and goes into the box. The box costs no context, and it has a catalogue: every closed record with the date it closed, the reason, and the path of what replaced it. When we migrated, a third of our entries (462 of 1,345) went into the box. Until then they had been read as current.

One search command covers current and closed records, tasks, decisions and the ledger. Every hit says what it is and whether it still holds, and a date option returns what was in force on a given day. The search works on keywords, not on embeddings. It needs no model and no second data store: its index is built in memory on every call, so a record written a second ago is found.

## Operations

**Write.** The agent first searches for what is already known, then takes one of four paths: `add` when nothing says this yet, `confirm` when a current record says the same, `supersede` when the new fact replaces a record (the old one stays as history), `retire` when a record no longer holds and nothing replaces it. Every write is validated, logged, and regenerates the views. A second current record for the same `governs` key is refused, so a contradiction cannot be written: it has to be a `supersede`.

**Migrate.** An existing prose file becomes records without losing a line. A script splits the file into units (a bullet, a table row, a paragraph). An agent gives every unit one of four actions: `record`, `join` into another record, `keep` in the hand-written part, or `drop` with a reason that names where the content already lives. A second agent, which sees only the file, checks the result. A dry run proves coverage, and only at zero lost units does the script write the records and replace the file with its generated version.

**Upkeep.** At the end of every turn and after every commit, scripts regenerate the views, expire what has an expiry, close tasks whose evidence exists, move closed records out of the views, and commit what they changed when nobody else has work in progress. What they cannot do with certainty they leave as a note that the next session sees first.

**Tasks, decisions, numbers.** A task names the evidence that closes it (a file, a commit, a decision's status, or a person's word). A decision is one file with a status, one in force per question. A number lives once in `facts.yaml` with the day it was true and how long it may be trusted.

**Review.** Once a week a script lists candidates: duplicates, conflicting figures, expired records, records whose source changed. One agent proposes what to do with each. A second agent checks every proposal against its sources and keeps, revises or drops it. What it keeps is applied. What no source settles becomes a task for a person.

## Every list needs an exit

Our first version had entries and no exits. A cleanup job ran 145 times without an error and moved nothing. Sixteen of eighteen ranked tasks had not moved in a week. The state page grew by 0.6 KB a week.

Now a rank lapses when its task does not move. A state line expires unless someone confirms it, and is retired a week later. A task names the evidence that closes it when it is created. A cleanup reports what it removed, and a rule that removes nothing is flagged.

Numbers do not expire. A number is never removed without a replacement from a source or an owner's word. One that nobody updates becomes a question to an owner, and two disputed values that answer different scenarios stay as two facts.

## The gate

A check runs before every commit and refuses what no cleanup can repair: an invalid record, a view that differs from its source, a ledger that shrank, a number removed without a replacement, a hand-written file that every session loads and that has passed its limit. Size is the generators' job: a generated file that can exceed its budget will one day stop an unattended job's commit.

A rule that a script can check belongs in the gate. The instructions file that every session loads keeps only what no script can check.

## What it takes to maintain itself

Five conditions, found when we asked whether our cleanup worked:

1. The weekly review can finish its own work. When a record closes, every record citing it is repointed in the same write, so the review's own commit passes the gate.
2. A job problem reaches a person the same day: a failed run, a silent job, a run that takes too long.
3. Tasks close and ranks expire without a person.
4. The file every session reads first is generated as a whole and has a total budget.
5. A host that stays awake.

Four are software. The fifth is a machine. On a laptop, two of our daily jobs ran in one to five minutes on three days of one week and took between 15 and 215 minutes on the other four, because the laptop slept. Decide where unattended jobs run before you rely on them. A job that needs only git and a script runs on any scheduled runner. One that needs a connector on a single machine needs that machine awake.

## Measured

Before changing anything, write a fixed set of questions with the answers the repo should give and the files that hold them. A fresh agent session answers them against a given commit, and every change has to keep every question. We wrote 44 and scored 44 of 44 after each step.

Our rebuild took six days in a separate checkout, while the repo stayed in use:

| | Before | After |
|---|---|---|
| Loaded at session start | 145 KB | 59.5 KB |
| Memory file | 85 KB, hand-written | 13 KB, generated |
| Domain documents | 684 KB | 370 KB |
| Learnings as records | 0 | 1,345, of which 883 current |

The kit was then tested in a lab (`lab/`): three fictional companies with two or three people on a shared remote, and two personal projects with one person and no remote, each run for 30 to 60 simulated days, starting from a messy memory file, with a share of careless writes and forgotten pulls. Every day was graded against the truth the simulation knows. Over four random seeds:

| | |
|---|---|
| Gate findings, records lost, failed pushes | 0 |
| The current answer exists as a record | 100 % |
| The search puts it first | 85 to 100 % |
| The search puts it in the top three | 92 to 100 % |
| An earlier answer is found for its day | 100 % |
| The weekly review flags every contradiction | 100 % |

Building the lab found what single tests did not: conflicts when two people work on the same day, a gate that one merge could lock for everyone, a write path that took 1.6 seconds at 400 records (now about 0.05). The worked example in `examples/roastery/` shows one small repo before and after, step by step.

## Where it lives

**On your machine.** A LeanWiki is a folder of Markdown files and scripts in a git repo. It runs locally, with no server and no account: an agent, git and a script interpreter are enough.

**Shared through version control.** To work with others, mirror the repo on a platform with version control, GitHub for example. Everyone works in their own clone and shares through pull and push, people and agents alike. Two people's work merges without a conflict: the ledger keeps both sides' lines, records and numbers merge field by field, and generated files are rendered again. When two people answered the same question at the same time, the newer answer stays, the older one goes into the archive linked to it, and the next session is told so it can check.

**Heavy files apart.** Once the repo grows, keep heavy files out of it: spreadsheets, slide decks, images, video (`.xlsx`, `.pptx`, `.png`, `.mp4` and the like). Git keeps every version of a binary, and clones get slow. Put them in a folder beside the repo, shared through any synced drive when you work as a team. The repo keeps the link: a record or a document names a file by its path in that folder (`storage:finance/unit-costs.xlsx`), and a check confirms that every pointer resolves. The agent follows the pointer and opens the file only when a task needs it, so until then it costs no context.

## Build on top

The records are an interface. A wiki becomes an assistant or a company's operating system by adding readers and writers. Anything that reads records and writes through the same commands inherits the checks, the ledger and the budgets:

- a mail review that turns threads into learnings and sets a decision's status when the evidence states the outcome,
- verifiers that compare each number with its source (a bank, a shop, a stock count),
- resolvers that close a task when its evidence exists (a commit, a payment, an order),
- a chat bridge, so the team reads and writes from a phone,
- scheduled jobs that run on an allowlist,
- one skill per domain, fed by that domain's generated document,
- dashboards rendered from records.

## Where to start

With the kit, the setup skill leads. To build your own version of the method instead: copy the project first, so that whatever goes wrong, the project as it was is one folder away. The order that worked for us: the question set first, then the file every session loads (as the go or no-go), then the single write path and the weekly review, then the long documents, then the budgets, then the upkeep and its exits. Start with one file and its questions. If the generated version answers everything the hand-written one did, continue.

## What is in this repo

| | |
|---|---|
| `engine/` | The engine a wiki runs: `lw.py` and the `leanwiki` package, with the schemas and the agent instructions |
| `skills/`, `agents/`, `.claude-plugin/`, `bin/` | The Claude Code plugin |
| `examples/roastery/` | A small repo before and after, rebuilt by `examples/build.py` |
| `lab/` | The simulation that tested it |
| `tests/` | The engine's tests: `python3 -m unittest discover -s tests` |

## Licence

© 2026 Levi Dal-Canton. The text is licensed under [CC BY 4.0](LICENSE-CC-BY-4.0): use and adapt it, with attribution. Code in this repo is under the [MIT licence](LICENSE).
