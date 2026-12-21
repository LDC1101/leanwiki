# The lab

Fictional companies and personal projects run their LeanWiki for weeks, and every simulated day is graded against the truth the simulation knows. It finds what single tests miss: two people editing the same thing on the same day, contradictions that pile up, a wiki that outgrows its budgets.

```
python3 lab/sim.py                                  every scenario, 60 days
python3 lab/sim.py --company saas --days 30 --rate 6 --people 3     a large team, six times the writes
python3 lab/sim.py --migrate                        start from a messy memory file, migrated on day 0
python3 lab/sim.py --explain                        print the search misses of the last day
```

Scenarios (`companies.py`): a bakery, a software company, a bike shop (two or three people, one shared remote), a master thesis and a flat renovation (one person, no remote).

Each day every person pulls (or forgets to), learns things, changes prices and suppliers, restates what is known, notes where they are, opens tasks and later produces their evidence, updates numbers, commits and pushes. A share of writes is sloppy (`--sloppy`): it skips the similarity check and the governs key, as agents sometimes do. Weekly, the review runs with an oracle curator that knows the truth, so the review's mechanics and its candidate search are measured without a model.

Graded daily: the gate stays clean, nothing written is lost, every known question has a current record with today's answer, the search puts that answer first and in the top three, outdated answers are labelled when they show up, an as-of search finds earlier answers, the start-up load stays in budget, tasks close on their evidence, and pushes and pulls go through.
