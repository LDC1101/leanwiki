"""The gate: run before every commit, it refuses what no cleanup can repair.

    lw.py check              every finding; exit 1 if there is one
    lw.py check --staged     the same against what is staged (the pre-commit hook runs this)

What it refuses:
    a record that breaks its schema, its place, its dates, its supersession or a source
    a view that differs from what its records render (a hand edit, a skipped regeneration)
    a loaded view whose hand-written or core part has passed its budget
    a ledger that no longer starts with what the last commit held, or names a record that is gone
    a file every session loads that is over its own limit, or a session start over the total
    a `storage:` pointer in a document that does not resolve (when the storage folder is here)
    a task or a decision that breaks its schema; two decisions live for one question
    a number removed from facts.yaml without a replacement recorded in facts-retired.yaml

Size is the generators' job: a generated view fits its budget by construction, so the size check
fires only on what a person or an agent wrote by hand. A check that cannot run fails; it never
approves.
"""

import re

from . import config as C
from . import ledger as L
from . import records as R
from . import views as V

POINTER = re.compile(r'`storage:([^`\s<>]+)`')    # a `<placeholder>` is an instruction, not a pointer


def startup_load(cfg: C.Config, records=None) -> list:
    """(path, KB, limit or None) for every file a session loads at its start. A generated view is
    measured as it renders, so the number is right even before the views are regenerated."""
    rendered = {}
    if records is not None:
        rendered = {v.path: v.render(records) for v in V.views(cfg) if v.path in cfg.startup}
    out = []
    for rel in cfg.startup:
        if rel in rendered:
            size = len(rendered[rel].encode('utf-8'))
        else:
            path = cfg.path(rel)
            size = path.stat().st_size if path.is_file() else 0
        out.append((rel, size / 1024, cfg.budget(rel) if rel in cfg.budgets else None))
    return out


def check_startup(cfg: C.Config, records: list) -> list:
    findings = []
    rows = startup_load(cfg, records)
    generated = {v.path for v in V.views(cfg)}
    for rel, kb, limit in rows:
        if limit is not None and kb > limit and rel not in generated:
            findings.append(f'{rel} is {kb:.1f} KB, over its {limit:g} KB limit; every session loads it. '
                            f'Move what only some tasks need into records or a domain document')
    total, cap = sum(kb for _, kb, _ in rows), cfg.budget('startup_total')
    if cap and total > cap:
        findings.append(f'a session loads {total:.1f} KB at its start, over the {cap:g} KB budget '
                        f'(leanwiki.yaml `startup_total`); shorten the largest hand-written file: '
                        + ', '.join(f'{rel} {kb:.1f} KB' for rel, kb, _ in sorted(rows, key=lambda x: -x[1])[:3]))
    return findings


def check_pointers(cfg: C.Config) -> list:
    """Every `storage:<path>` written in a tracked Markdown file resolves, while the storage folder
    is on this machine. Records are checked with their sources."""
    if cfg.storage is None or not cfg.storage.exists():
        return []
    tracked = R.tracked_paths(cfg.root, untracked=True) or set()
    findings = []
    for rel in sorted(p for p in tracked if p.endswith('.md') and not p.startswith(C.KNOWLEDGE + '/')):
        path = cfg.path(rel)
        if not path.is_file():
            continue
        for n, line in enumerate(path.read_text(encoding='utf-8', errors='replace').split('\n'), 1):
            for ref in POINTER.findall(line):
                target = R.storage_target(cfg, ref)
                if target is None or not target.exists():
                    findings.append(f'{rel}:{n}: `storage:{ref}` does not resolve in {cfg.storage}')
    return findings


def findings(cfg: C.Config, staged: bool = False) -> list:
    """Run before a commit (`staged`), a cited file must be in what is being committed; run by
    hand, a new file git would add counts too, since it goes into the same commit."""
    records, problems = R.load(cfg.root)
    tracked = R.tracked_paths(cfg.root, untracked=not staged)
    from . import decisions as D
    from . import facts as F
    from . import tasks as T
    tasks, tprobs = T.load(cfg.root)
    decs, dprobs = D.load(cfg.root)
    return (R.check_records(records, problems, cfg, tracked=tracked)
            + T.check(tasks, tprobs, cfg)
            + D.check(decs, dprobs, cfg)
            + F.check(cfg, use_staged=staged)
            + V.check(records, cfg)
            + L.check(records, cfg.root)
            + check_startup(cfg, records)
            + check_pointers(cfg))


def main(cfg: C.Config, quiet: bool = False, staged: bool = False) -> int:
    found = findings(cfg, staged=staged)
    for f in found:
        print(f'✗ {f}')
    if found:
        print(f'\nLeanWiki gate: {len(found)} finding(s), commit refused. Fix the records (never a '
              f'generated view), then commit again.')
        return 1
    if not quiet:
        print('LeanWiki gate: clean')
    return 0
