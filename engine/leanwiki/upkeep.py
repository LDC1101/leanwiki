"""Upkeep that runs without a person, and says what it removed.

    lw.py upkeep              what it would do (writes nothing)
    lw.py upkeep --apply      expire, regenerate; leave the result in the working tree
    lw.py upkeep --commit     the same, then commit what it changed (the post-commit hook runs this)

What it does:
    1. retires every state record nobody confirmed within a week of its check-by day (the record
       moves to closed/ and stays searchable)
    2. regenerates every view
    3. with --commit: commits its own changes and the views and ledger lines a commit left behind,
       in a commit of its own

Certain, or it does nothing: it stands down while a record has someone's uncommitted change, while
a merge, rebase or cherry-pick is in progress, and leaves a domain document alone when its
hand-written part is being edited. Each stand-down is written to a note that the next session
start shows first, with the command that finishes it; a run that goes through clears the note.
Every run appends what it removed to a local log, so `lw.py status` can show whether the cleanup
works and not only whether it runs.
"""

import json
import os
from datetime import timedelta
from pathlib import Path

from . import config as C
from . import records as R
from . import views as V
from . import write as W

KEY = 'upkeep'


# ── notes for the next session, and the run log ───────────────────────────────

def _notes_path(cfg: C.Config) -> Path:
    return W.local_dir(cfg) / 'pending.json'


def notes(cfg: C.Config) -> dict:
    try:
        return json.loads(_notes_path(cfg).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def set_note(cfg: C.Config, key: str, reason: str, fix: str) -> None:
    items = notes(cfg)
    since = items.get(key, {}).get('since') or R.today().isoformat()
    items[key] = {'reason': reason, 'fix': fix, 'since': since}
    _notes_path(cfg).write_text(json.dumps(items, indent=1, ensure_ascii=False), encoding='utf-8')


def clear_note(cfg: C.Config, key: str) -> None:
    items = notes(cfg)
    if key in items:
        del items[key]
        _notes_path(cfg).write_text(json.dumps(items, indent=1, ensure_ascii=False), encoding='utf-8')


def log_run(cfg: C.Config, entry: dict) -> None:
    with (W.local_dir(cfg) / 'upkeep-log.jsonl').open('a', encoding='utf-8') as fh:
        fh.write(json.dumps({'day': R.today().isoformat(), **entry}, ensure_ascii=False) + '\n')


def runs(cfg: C.Config, n: int = 10) -> list:
    path = W.local_dir(cfg) / 'upkeep-log.jsonl'
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding='utf-8').splitlines()[-n:]:
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


# ── what is due ───────────────────────────────────────────────────────────────

def state_due(records: list) -> list:
    """(record, check_by) for state records not confirmed within the grace after their check-by day."""
    on = R.today()
    out = []
    for r in records:
        if r.status != 'current' or r.scope != 'state':
            continue
        due = r.check_by()
        if due and on >= due + timedelta(days=R.STATE_GRACE_DAYS):
            out.append((r, due))
    return out


# ── safety ────────────────────────────────────────────────────────────────────

def _git_dir(cfg: C.Config) -> Path:
    out = R.git(cfg.root, 'rev-parse', '--git-dir')
    p = Path(out.stdout.decode().strip())
    return p if p.is_absolute() else cfg.root / p


def busy(cfg: C.Config) -> str:
    """Why git is in the middle of something, or ''."""
    gd = _git_dir(cfg)
    for name, what in (('rebase-merge', 'a rebase'), ('rebase-apply', 'a rebase'), ('MERGE_HEAD', 'a merge'),
                       ('CHERRY_PICK_HEAD', 'a cherry-pick'), ('REVERT_HEAD', 'a revert')):
        if (gd / name).exists():
            return what
    return ''


def dirty(cfg: C.Config) -> list:
    """Paths with uncommitted changes (staged, unstaged or new), relative to the root."""
    out = R.git(cfg.root, 'status', '--porcelain', '-z', '--untracked-files=all')
    items, entries = [], out.stdout.decode('utf-8', 'replace').split('\0')
    i = 0
    while i < len(entries):
        e = entries[i]
        if len(e) > 3:
            items.append(e[3:])
            if e[0] in 'RC':        # a rename carries its old path in the next entry
                i += 1
        i += 1
    return items


def _head(cfg: C.Config, rel: str):
    out = R.git(cfg.root, 'show', f'HEAD:{rel}')
    return out.stdout.decode('utf-8', 'replace') if out.returncode == 0 else None


def source_edits(cfg: C.Config) -> list:
    """Records, tasks, decisions and facts with someone's uncommitted change: the upkeep must not
    commit work in progress, nor views that show it."""
    out = []
    for p in dirty(cfg):
        if p in C.GENERATED:
            continue
        if (p.startswith((C.KNOWLEDGE + '/', C.TASKS + '/', C.DECISIONS + '/')) and p.endswith('.md')) \
                or p in (C.FACTS, C.FACTS_RETIRED):
            out.append(p)
    return out


def ledger_only_grew(cfg: C.Config) -> bool:
    head = _head(cfg, C.LEDGER)
    path = cfg.path(C.LEDGER)
    return head is None or (path.exists() and path.read_text(encoding='utf-8').startswith(head))


def doc_edit_outside_block(cfg: C.Config, rel: str) -> bool:
    """Does a domain document differ from the last commit outside its generated block? Then a
    person is writing its hand-written part, and the upkeep leaves the file to them."""
    path = cfg.path(rel)
    now = path.read_text(encoding='utf-8') if path.exists() else ''

    def outside(text):
        parts = V.split_block(text)
        return text if parts is None else parts[0] + parts[2]
    head = _head(cfg, rel)
    if head is None:            # a new document: certain only while it is the skeleton the engine wrote
        did = next((d.id for d in cfg.domains if d.doc == rel), '')
        return outside(now) != V.doc_skeleton(cfg, did).rstrip('\n') + '\n\n\n'
    return outside(head) != outside(now)


# ── the run ───────────────────────────────────────────────────────────────────

def main(cfg: C.Config, apply: bool = False, commit: bool = False, quiet: bool = False) -> int:
    from . import tasks as T
    apply = apply or commit
    if commit:
        if busy(cfg):
            return 0        # the commit belongs to a merge or rebase; its last commit runs the upkeep
        edits = source_edits(cfg)
        if edits:
            set_note(cfg, KEY, f'uncommitted changes in {", ".join(edits[:3])}{" …" if len(edits) > 3 else ""}, '
                               f'so the upkeep did not commit',
                     'commit or discard them, then: python3 .leanwiki/lw.py upkeep --commit')
            if not quiet:
                print('upkeep: stood down, records have uncommitted changes (noted for the next session)')
            return 0
        if not ledger_only_grew(cfg):
            set_note(cfg, KEY, 'knowledge/ledger.jsonl was rewritten, not only appended to',
                     'restore the committed lines (git diff knowledge/ledger.jsonl), then: '
                     'python3 .leanwiki/lw.py upkeep --commit')
            return 0

    records, problems = R.load(cfg.root)
    if problems:
        if commit:
            set_note(cfg, KEY, 'records do not parse: ' + '; '.join(problems[:2]),
                     'fix them, then: python3 .leanwiki/lw.py upkeep --commit')
        print('upkeep: records do not parse:\n  ' + '\n  '.join(problems))
        return 1

    due = state_due(records)
    resolved = T.resolvable(cfg)
    tasks, _ = T.load(cfg.root)
    _, lapse = T.stale_ranks(tasks)
    if not apply:
        for r, check_by in due:
            print(f'would retire {r.id}: "{r.title}", check by {check_by}, not confirmed')
        for t, ev in resolved:
            print(f'would close task {t.id}: its evidence exists ({ev})')
        for t, idle in lapse:
            print(f'would unrank task {t.id}: no movement for {idle} days')
        if not (due or resolved or lapse):
            print('upkeep: nothing to retire, close or unrank')
        return 0

    retired, closed, unranked = [], [], []
    for r, check_by in due:
        if W.run(W.retire, cfg, r.id, why=f'state not confirmed {R.STATE_GRACE_DAYS} days after its check-by day {check_by}',
                 evidence=[r.rel]) == 0:
            retired.append(r.id)
    for t, ev in resolved:
        if W.run(T.close, cfg, t.id, [ev], why=f'its done_when holds: {ev}') == 0:
            closed.append(t.id)
    for t, idle in lapse:
        if W.run(T.rank, cfg, t.id, None, bookkeeping=True) == 0:
            unranked.append(t.id)

    regenerated = V.write_all(cfg)
    sha = ''
    if commit:
        changed = dirty(cfg)
        paths = [p for p in changed if p.startswith((C.KNOWLEDGE + '/', C.TASKS + '/', C.DECISIONS + '/'))
                 or p in C.GENERATED or p in (C.FACTS, C.FACTS_RETIRED)]
        for d in cfg.domains:
            if d.doc and d.doc in changed:
                if doc_edit_outside_block(cfg, d.doc):
                    set_note(cfg, f'{KEY}:{d.doc}', f'{d.doc} has a hand-written change in progress, so its '
                                                    f'regenerated block was not committed',
                             f'commit {d.doc} with your change; its block is already current')
                else:
                    paths.append(d.doc)
                    clear_note(cfg, f'{KEY}:{d.doc}')
        if paths:
            R.git(cfg.root, 'add', '-A', '--', *paths)
            what = ', '.join(x for x in (
                f'retire {len(retired)} unconfirmed state record(s)' if retired else '',
                f'close {len(closed)} task(s) on their evidence' if closed else '',
                f'unrank {len(unranked)} idle task(s)' if unranked else '')
                if x)
            message = f'LeanWiki upkeep: {what + "; " if what else ""}views and ledger'
            previous = os.environ.get('LEANWIKI_POSTCOMMIT')
            os.environ['LEANWIKI_POSTCOMMIT'] = '1'
            try:
                done = R.git(cfg.root, 'commit', '-q', '-m', message, '--', *paths)
            finally:
                if previous is None:
                    os.environ.pop('LEANWIKI_POSTCOMMIT', None)
            if done.returncode != 0:
                msg = (done.stdout + done.stderr).decode('utf-8', 'replace').strip().splitlines()
                set_note(cfg, KEY, 'the upkeep commit was refused: ' + (msg[-1] if msg else 'no reason given'),
                         'python3 .leanwiki/lw.py check, fix what it names, then: python3 .leanwiki/lw.py upkeep --commit')
                log_run(cfg, {'retired': retired, 'closed': closed, 'unranked': unranked, 'regenerated': regenerated,
                              'committed': '', 'refused': True})
                return 1
            sha = R.git(cfg.root, 'rev-parse', '--short', 'HEAD').stdout.decode().strip()
        clear_note(cfg, KEY)
    log_run(cfg, {'retired': retired, 'closed': closed, 'unranked': unranked, 'regenerated': regenerated,
                  'committed': sha})
    if not quiet or retired or closed or unranked:
        print(f'upkeep: retired {len(retired)} state record(s), closed {len(closed)} task(s), unranked {len(unranked)}, '
              f'regenerated {len(regenerated)} view(s)' + (f', committed {sha}' if sha else ''))
    return 0
