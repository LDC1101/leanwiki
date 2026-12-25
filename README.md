# LeanWiki

A method for keeping an agent's working knowledge as a wiki that indexes and maintains itself. Knowledge is written as small records, the files an agent reads are generated from them, and outdated knowledge is moved to a labelled archive where a search still finds it. The wiki grows with the project, an agent loads only what its task needs, and the cleanup runs without a person.

This repo explains the method and ships it as a kit: an engine that runs in any git repo, a Claude Code plugin that sets it up, and a lab that tested it.

## The method

### From a notebook to a library

The [LLM wiki](https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f) pattern lets an agent keep a wiki of Markdown files, so knowledge accumulates instead of being rediscovered on every question. An index page lists what the wiki holds, a log records what changed, and from time to time the agent is asked to lint the wiki for contradictions and stale claims.

We run our company from such a repo: a lean founding team, a physical product, agents that read and write all day. After some months the wiki behaved like a notebook that every session read from the first page. One session loaded 145 KB before doing anything. The memory file had grown to 85 KB of appended paragraphs. Facts stood in five places and contradicted each other. Closed tasks read as open, superseded decisions read as live, and the agents trusted all of it equally.

The cause sat in the index. In the earlier designs the index is prose that an agent writes and has to keep true by hand, the same way it keeps everything else. Once nobody asks for the lint pass, the index drifts from the pages, and old and new claims sit side by side with nothing to tell them apart.

LeanWiki turns the notebook into a library. Every claim is a card, and the catalogue, the reading rooms and the archive are printed from the cards by a script, so none of them can drift.

### How an agent finds what it needs

- **The card.** One record per claim: a Markdown file with a short header. Its title is the claim as a sentence ("Wholesale orders ship on Tuesdays only"), its id is its place on the shelf (`knowledge/logistics/<id>.md`), and the header names the source, who stands behind it, and when it was last confirmed.
- **The noticeboard at the entrance.** The state page, read first by every session: the current numbers, the ranked tasks, what is blocked, the decisions waiting for a person, and what is true right now and will change.
- **The catalogue.** The index, also read by every session. The few cards everyone must know are printed in full, every other card as one line: its title and its id. Because the title is the claim, the catalogue line often answers the question. When it does not, the id leads straight to the shelf.
- **The reading rooms.** One document per domain (sales, logistics, product). An agent enters only the room its task needs, where the newest cards lie on the table in full and the older ones as one line each.
- **The archive.** A labelled carton box in the basement. A card that was replaced, that no longer holds, or that became a decision leaves every room and goes into the box with a label: the day it closed, why, and which card replaced it. The box costs no context. When we migrated, 462 of our 1,345 entries went into it; until then they had been read as current.
- **The warehouse.** Spreadsheets, decks, images and video stay outside the library, in a folder beside the repo. The shelf holds a slip with the path (`storage:finance/unit-costs.xlsx`), and the agent fetches the file only when a task needs it.

One search reaches every shelf and the archive: records, tasks, decisions, numbers, documents and the log of every write. Every hit is labelled with what it is and whether it still holds ("history, replaced by …"), and a date option returns what was in force on a given day. The search is keyword-based (SQLite full-text with BM25 ranking). It needs no model and no second data store, and its index is built in memory on every call, so a record written a second ago is found.

### What is new about this index

1. **It is printed, not written.** Every file an agent reads at length is generated from the records and carries a hash of its content, so a hand edit or a stale copy is detected before it is committed.
2. **Every entry is an answer and an address.** A catalogue line is a full sentence plus the path to the card behind it.
3. **One question, one current card.** A record can name the question it answers (`governs: wholesale.shipping-day`). A second current card for the same question is refused; it has to replace the first, and the first goes into the box.
4. **Every room has a size.** Each loaded file has a budget and fits it by construction: newest cards in full while they fit, the rest as one line, the oldest left to the full catalogue. Nothing blocks and nothing disappears without a trace.
5. **Old knowledge leaves the context, not the memory.** The archive keeps every closed card with its date, reason and successor, so "what did we believe in June" has an answer.

### Compared with retrieval and a hand-kept wiki

| | Retrieval (RAG) | A hand-kept LLM wiki | LeanWiki |
|---|---|---|---|
| Unit | text chunks | pages per source or topic | one record per claim |
| Index | none; chunks are matched per question | a page the agent updates when told to | printed from the records, checked by hash |
| What a session reads first | the chunks a question retrieves | the index and an overview, both growing | the state page and the index, within a budget |
| Outdated knowledge | retrieved like current | stays on its page until a lint pass finds it | moved to the archive with date, reason and successor |
| Two answers to one question | both retrieved | both on their pages | the second is refused; it has to replace the first |
| Upkeep | re-indexing | when someone asks | after every commit, with a gate before it |

In our repo, the rebuild took six days in a separate checkout while the repo stayed in use. A fixed set of 44 questions, answered by a fresh agent session, scored 44 of 44 after every step.

| | Before | After |
|---|---|---|
| Loaded at session start | 145 KB | 59.5 KB |
| Memory file | 85 KB, hand-written | 13 KB, generated |
| Domain documents | 684 KB | 370 KB |
| Claims as records | 0 | 1,345, of which 883 current |

## It stays lean by itself

A library that only takes in cards fills up. LeanWiki has a librarian who works after every commit and at the end of every agent turn: it reprints the catalogue and the rooms, takes expired notices off the board, closes tasks whose evidence exists, and moves closed cards into the box. It commits what it changed when nobody else has work in progress. What it cannot do with certainty it leaves as a note that the next session sees first.

**Every write passes the desk.** An agent searches before it writes, then takes one of four paths: `add` when nothing says this yet, `confirm` when a current card says the same, `supersede` when the new fact replaces a card, `retire` when a card no longer holds and nothing replaces it. Every write is validated, logged with who wrote it and the evidence, and reprints the views. Before every commit a gate refuses what no cleanup can repair: an invalid card, a view that differs from its cards, a log that shrank, a number removed without a replacement.

**Every list has an exit.** Our first version had entries and no exits: a cleanup job ran 145 times without an error and moved nothing, and sixteen of eighteen ranked tasks had not moved in a week. Now a task names the evidence that closes it when it is created (a file, a commit, a decision's status, a person's word) and closes when the evidence exists. A rank lapses when its task does not move. A line on the noticeboard expires unless someone confirms it. Numbers are the exception: a number is never removed without a replacement from a source or an owner's word.

**Once a week, two agents review.** A script lists candidates: duplicates, conflicting figures, expired cards, cards whose source changed. One agent proposes what to do with each, a second checks every proposal against its sources, and what it keeps is applied. What no source settles becomes a task for a person.

**The unattended jobs need a host that stays awake.** On a laptop, two of our daily jobs took one to five minutes on three days of a week and 15 to 215 minutes on the other four, because the laptop slept. A job that needs only git and a script runs on any scheduled runner; one that needs a connector on a single machine needs that machine awake. Job failures and silent jobs reach a person the same day.

## Build on top

The records are an interface. A wiki becomes an assistant or a company's operating system by connecting readers and writers to it: MCP servers, command-line tools, APIs, scheduled jobs, skills. Anything that reads the views or the search and writes through the same commands inherits the checks, the log and the budgets. The engine gives them these points to plug into:

| | |
|---|---|
| `add`, `supersede`, `task close --evidence`, `decide status` | write what a connector learned, with its source |
| `fact set`, and a `verify` command per number | any command that prints a value checks a number against its source |
| `alert` in `leanwiki.yaml` | any command that sends a message carries job problems to the team |
| `job run`, `schedule` | a connector runs unattended, logged, on an allowlist |
| `LEANWIKI_ACTOR` | the log names the person, agent or job that wrote |

What we connected in our own operating system, all working through the knowledge layer:

- **Mail, through an MCP server.** A daily review reads new threads, writes what was learned as records with a `mail:` source, and sets a decision's status when a mail states the outcome. What a mail leaves open it flags.
- **The business bank account, through its API.** The cash balance is a number with a verifier. A daily job matches the invoices in the mail with the payments and attaches the receipts, and a task such as "pay the supplier's invoice" closes when the payment appears.
- **The online shop, through its API.** A daily sync verifies orders and revenue, and a shipped order closes the task waiting for it.
- **The team chat, through a bridge.** The weekly review's summary and every job alert arrive there, and the team asks and writes the wiki from a phone; the bridge's agent writes through the same commands as everyone else.
- **An image generation pipeline as one CLI and a skill.** What the founders say about generated images becomes records, and the next generation reads them.
- **Brand rules.** Quoted from the binding brand document and checked on every commit.
- **One skill per domain.** Eleven skills, each fed by its domain's generated document, so a skill always reads the current state.

These connectors belong to our company and are not part of this repo.

## Where it fits

LeanWiki fits knowledge that changes: a price, a rule, a supplier, a deadline, a decision that gets revisited. The lab ran each of these for 30 to 60 simulated days.

| | What changes | What the wiki keeps |
|---|---|---|
| **A lean company** | prices, suppliers, terms, who decided what | one current answer per question, the numbers with their source, tasks that close on a payment or a commit |
| **A software project** | architecture decisions, conventions, open issues | decisions with their status, the conventions every session must know, the history of what was tried |
| **A thesis or research project** | the question, the method, which sources hold | the current state of the argument, replaced hypotheses in the archive with their reason |
| **A personal knowledge base** | goals, routines, what worked and what did not | the rules you live by now, the earlier ones dated in the archive |
| **A private project, a renovation for example** | quotes, deadlines, who does what | the agreed quote, the open tasks per person, every earlier quote searchable |

For reading sources once and summarising them (papers, a book), a wiki without records serves as well: an older paper is not replaced by a newer one. LeanWiki is built for answers that can stop being true.

## The kit

### Install

In Claude Code:

```
claude plugin marketplace add LDC1101/leanwiki
claude plugin install leanwiki@leanwiki
```

Then, in the repo you want to turn into a LeanWiki, ask Claude to set it up (the `setup` skill). Before it changes anything, setup copies the whole repo, git history and uncommitted files included, to a folder beside it. It surveys what the agents read, asks for the domains, the people whose word settles a question, and an optional storage folder, and runs the setup. The `migrate` skill then turns existing prose files into records: an agent classifies every unit, a second agent checks the result, and nothing is written until a dry run proves that zero units are lost. The `ingest` and `meeting` skills handle what comes in later (below), and the `review` skill runs the weekly review.

Without Claude Code, with any agent or none:

```
git clone https://github.com/LDC1101/leanwiki
python3 leanwiki/engine/lw.py init path/to/your-repo --domains product,sales --owners ab,cd
```

Requirements: git and Python 3.9 or newer, nothing to install (a Mac with git has both). The engine ships with its one dependency, PyYAML, and uses an installed copy when there is one. Setup copies the engine into the repo (`.leanwiki/`), so the gate and the upkeep run for everyone who commits, with or without the plugin. A colleague's fresh clone runs `python3 .leanwiki/lw.py init --hooks` once.

The commands, all as `python3 .leanwiki/lw.py <command>`:

| | |
|---|---|
| `similar`, `add`, `supersede`, `confirm`, `retire` | write a record; `search` finds anything, current or closed |
| `task`, `decide`, `fact` | tasks that close on their evidence, decisions, numbers |
| `migrate skeleton \| check \| apply` | turn a prose file into records, losslessly |
| `ingest` | turn what is in `inbox/` into searchable Markdown, the originals into the storage folder |
| `eval check \| run \| compare` | the question set every change is measured against |
| `review run` | the weekly review with two agents |
| `status`, `brief`, `scan` | the wiki's health, what a session sees first, a survey of any repo |
| `schedule launchd \| cron \| systemd \| github` | a schedule for the unattended jobs |

### What comes in: documents and meetings

**Documents.** Drop a file into `inbox/`: PDF, Word, PowerPoint, Excel, HTML, CSV, text or an image. The next session start turns it into a Markdown source in `sources/`, with a header naming the original, and moves the original to the storage folder. Word, PowerPoint and Excel are read with Python's standard library, a PDF with `pdftotext` when it is installed, and [markitdown](https://github.com/microsoft/markitdown) is used for everything when it is installed. What no reader can open (a scan, a photo) is marked for the agent, which reads PDFs and images itself. The `ingest` skill then has the agent write what in the source should outlive it as records, each citing the source, and marks the source as extracted.

**Meetings.** A transcript goes to `meetings/raw/`, and the `meeting` skill runs two agents. The first writes clean notes to `meetings/`, separates what was decided from what was only discussed, writes the new decisions, records and tasks through the usual commands (an owner nobody named stays `unassigned`), and lists in a table every item that replaces or contradicts something the wiki holds. The second reads the notes and the wiki, not the first agent's report, and returns `APPROVED`, `APPROVED_WITH_NOTES` or `BLOCKED`: a decision that silently contradicts a live one, or a claimed replacement of a decision on another subject, blocks. A decision the meeting replaced is replaced only after that verdict.

The folders a LeanWiki adds to a repo:

```
leanwiki.yaml        domains, owners, storage folder, budgets
CLAUDE.md, STATE.md  what every session loads: the rules no script checks, the state page
knowledge/           one record per claim, closed ones in closed/; MEMORY.md, INDEX.md, HISTORY.md generated
tasks/, decisions/   one file each; TASKS.md and INDEX.md generated
sources/             documents as Markdown, the originals in the storage folder
meetings/            clean notes; raw/ holds the transcripts
inbox/               what has come in and not been converted (git ignores it)
.leanwiki/           the engine, its git hooks and the migrations
```

### Where it lives

A LeanWiki is a folder of Markdown files and scripts in a git repo. It runs on your machine, with no server and no account. To work with others, mirror the repo on a platform with version control, GitHub for example, and share through pull and push, people and agents alike. Two people's work merges without a conflict: the log keeps both sides' lines, records and numbers merge field by field, and generated files are printed again. When two people answered the same question at the same time, the newer answer stays, the older one goes into the archive linked to it, and the next session is told.

Keep heavy files out of the repo once it grows (`.xlsx`, `.pptx`, `.png`, `.mp4` and the like): git keeps every version of a binary, and clones get slow. Put them in the storage folder, shared through any synced drive when you work as a team. A check confirms that every pointer resolves.

### Tested

**In a lab** (`lab/`): three fictional companies with two or three people on a shared remote, and two personal projects with one person and no remote, each run for 30 to 60 simulated days from a messy memory file, with a share of careless writes and forgotten pulls. Every day was graded against the truth the simulation knows. Over four random seeds: no gate findings, no records lost, no failed pushes; the current answer existed as a record every day; the search put it first in 85 to 100 % of cases and in the top three in 92 to 100 %; every earlier answer was found for its day; the weekly review flagged every contradiction.

**On a copy of a real repo:** one person's knowledge repo of notes, decisions and tasks. Twenty questions with the answers the repo should give, each answered by a fresh Claude Code session before and after the setup. The figures are averages per question:

| | Before | After | Change |
|---|---|---|---|
| Correct answers | 19 of 20 | 20 of 20 | +1 |
| Loaded at session start | 71.6 KB | 37.2 KB | −48 % |
| Tokens read | 166,052 | 121,356 | −27 % |
| Tool calls | 3.6 | 2.5 | −31 % |
| Time | 26 s | 20 s | −22 % |
| Cost | 0.42 USD | 0.38 USD | −9 % |

Every measure improved. On average, a question cost 22 % less across tokens, tool calls, time and money. The answer gained was a rule that had been replaced: before, the session found the old rule beside the new one and gave the old one; after, the old rule was in the archive.

This is one test: one repo, twenty questions, one run on each side, so the exact percentages will move by a few points when it is repeated. The direction comes from the structure, so it should hold as the repo grows. The load at session start is capped by budgets, replaced knowledge leaves the loaded files, and the index points to the right file instead of a search through many. The lab ran the same mechanics for 30 to 60 simulated days without the results degrading. Cost falls less than tokens because a large part of every session is Claude Code's own system prompt, which is cached and cheap.

The worked example in `examples/roastery/` shows one small repo before and after, step by step.

### Without the kit

To build your own version of the method, copy the project first, so the project as it was is one folder away. The order that worked for us: the question set first, then the file every session loads (as the go or no-go), then the single write path and the weekly review, then the long documents, then the budgets, then the upkeep and its exits. Start with one file and its questions. If the generated version answers everything the hand-written one did, continue.

### What is in this repo

| | |
|---|---|
| `engine/` | The engine a wiki runs: `lw.py` and the `leanwiki` package, with the schemas and the agent instructions |
| `skills/`, `agents/`, `.claude-plugin/`, `bin/` | The Claude Code plugin |
| `examples/roastery/` | A small repo before and after, rebuilt by `examples/build.py` |
| `lab/` | The simulation that tested it |
| `tests/` | The engine's tests: `python3 -m unittest discover -s tests` |

## Licence

© 2026 Levi Dal-Canton. The text is licensed under [CC BY 4.0](LICENSE-CC-BY-4.0): use and adapt it, with attribution. Code in this repo is under the [MIT licence](LICENSE), except the bundled copy of PyYAML in `engine/leanwiki/_vendor/`, which keeps its own MIT licence and authors.
