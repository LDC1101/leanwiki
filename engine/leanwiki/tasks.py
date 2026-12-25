"""Tasks: one file each, written by one command, closed by evidence.

    lw.py task add --title T --owner ab --done-when "file: docs/price-list.md" [--due D] [--rank N]
    lw.py task note ID "text"              a dated note; it counts as movement
    lw.py task block ID --on "who or what" / task unblock ID
    lw.py task close ID --evidence S [--dropped]
    lw.py task reopen ID --evidence S
    lw.py task rank ID N | task rank ID --off
    lw.py task list [--all] / task find "words"

A task is tasks/<id>.md (a closed one tasks/closed/<id>.md). `done_when` names what closes it, and
is required: file:<path> (the file is committed), commit:<regex> (a commit since it opened says so),
decision:<id> <status> (the decision reached that status) are checked by the upkeep, which closes
the task by itself; said:<who> (a person confirms) and mail:<subject> (an agent checks) are not.
A ranked task with no note for RANK_WARN_DAYS is named at session start; RANK_GRACE_DAYS later it
loses its rank. A note the engine writes (marked "(bookkeeping)") is not movement.
"""

import re
from datetime import date, timedelta
from pathlib import Path
from typing import Optional

from . import config as C
from . import ledger as L
from . import records as R
from . import schema as S
from . import write as W

ORDER = ('id', 'title', 'status', 'owner', 'priority', 'due', 'done_when', 'waiting_on', 'opened',
         'closed_on', 'evidence')
DATES = ('due', 'opened', 'closed_on')
OPEN = ('open', 'blocked')
CLOSED_DIR = 'closed'
RANK_WARN_DAYS = 14
RANK_GRACE_DAYS = 7
NOTE = re.compile(r'^- (\d{4}-\d{2}-\d{2}): (.*)$')
BOOKKEEPING = '(bookkeeping)'
UNASSIGNED = 'unassigned'                       # nobody named yet: a meeting said what, not who
CLAUSE = re.compile(r'^(?P<kind>file|commit|decision|said|mail):\s*(?P<arg>\S.*)$')
MACHINE = ('file', 'commit', 'decision')


class Task(R.Record):
    def notes(self) -> list:
        """[(date, text)] from the `## Notes` section, oldest first."""
        out, inside = [], False
        for line in self.body.split('\n'):
            if line.strip() == '## Notes':
                inside = True
                continue
            if inside and line.startswith('## '):
                break
            m = NOTE.match(line) if inside else None
            if m:
                out.append((date.fromisoformat(m.group(1)), m.group(2)))
        return out

    def last_moved(self) -> Optional[date]:
        moved = [d for d, text in self.notes() if BOOKKEEPING not in text]
        return max(moved) if moved else self.day('opened')

    def text(self) -> str:
        return f'{self.title} {self.body}'


def load(root: Path):
    base = Path(root) / C.TASKS
    tasks, problems = [], []
    if not base.exists():
        return tasks, problems
    for path in sorted(base.rglob('*.md')):
        if not path.read_text(encoding='utf-8', errors='replace').startswith('---\n'):
            continue                    # the repo's own file, not a LeanWiki one: a document the search covers
        parts = path.relative_to(base).parts
        if path.name == 'TASKS.md' or path.name.startswith('.'):
            continue
        rel = path.relative_to(root).as_posix()
        if len(parts) > 2 or (len(parts) == 2 and parts[0] != CLOSED_DIR):
            problems.append(f'{rel} is not where a task can live: tasks/<id>.md, closed ones tasks/closed/<id>.md')
            continue
        try:
            meta, body = R.parse(path.read_text(encoding='utf-8'))
        except (OSError, UnicodeDecodeError, ValueError) as e:
            problems.append(f'{rel}: {e}')
            continue
        tasks.append(Task(path=path, rel=rel, meta=meta, body=body))
    return tasks, problems


def rel_for(meta: dict) -> str:
    rid = str(meta.get('id', ''))
    if not R.SAFE_ID.match(rid):
        raise ValueError(f'id {rid!r} is not a kebab-case slug')
    sub = f'{CLOSED_DIR}/' if meta.get('status') not in OPEN else ''
    return f'{C.TASKS}/{sub}{rid}.md'


def check(tasks: list, problems: list, cfg: C.Config) -> list:
    findings = list(problems)
    rule = S.load('task')
    seen = {}
    for t in tasks:
        findings += [f'{t.rel}: {e}' for e in S.validate(t.meta, rule)]
        if t.id != t.path.stem:
            findings.append(f'{t.rel}: id "{t.id}" is not the file name')
        if (t.path.parent.name == CLOSED_DIR) != (t.status not in OPEN):
            findings.append(f'{t.rel}: a {t.status} task lives in the wrong folder (closed ones in tasks/closed/)')
        owner = str(t.meta.get('owner') or '')
        if cfg.owners and owner and owner not in cfg.owners and owner != UNASSIGNED:
            findings.append(f'{t.rel}: owner "{owner}" is not one of the owners in leanwiki.yaml ({", ".join(cfg.owners)})')
        for clause in t.meta.get('done_when') or []:
            m = CLAUSE.match(str(clause))
            if m and m.group('kind') == 'decision' and len(m.group('arg').split()) != 2:
                findings.append(f'{t.rel}: done_when "{clause}" must be `decision: <id> <status>`')
            if m and m.group('kind') == 'commit':
                try:
                    re.compile(m.group('arg'))
                except re.error:
                    findings.append(f'{t.rel}: done_when "{clause}" is not a regular expression')
        seen.setdefault(t.id, []).append(t.rel)
    for tid, rels in seen.items():
        if len(rels) > 1:
            findings.append(f'task id "{tid}" is used by {len(rels)} files: {", ".join(rels)}')
    return findings


# ── writing ───────────────────────────────────────────────────────────────────

def _write(cfg: C.Config, task: Optional[Task], meta: dict, body: str, event: dict) -> str:
    problems = check([Task(path=cfg.path(rel_for(meta)), rel=rel_for(meta), meta=meta, body=body)], [], cfg)
    if problems:
        raise W.Refused('; '.join(problems))
    with W.lock(cfg):
        path = cfg.path(rel_for(meta))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(R.render_record(meta, body, ORDER, DATES), encoding='utf-8')
        if task is not None and task.path != path:
            task.path.unlink()
        L.append(cfg.root, [{'kind': 'task', 'record': meta['id'], **event}])
    from . import views as V
    V.write_all(cfg)
    return rel_for(meta)


def _with_note(body: str, text: str, on: Optional[date] = None) -> str:
    line = f'- {(on or R.today()).isoformat()}: {" ".join(text.split())}'
    if '## Notes' not in body:
        return body.rstrip('\n') + '\n\n## Notes\n\n' + line
    return body.rstrip('\n') + '\n' + line


def get(cfg: C.Config, tid: str) -> Task:
    tasks, _ = load(cfg.root)
    for t in tasks:
        if t.id == tid:
            return t
    raise W.Refused(f'no task "{tid}" (`lw.py task find "<words>"`)')


def clauses(values: list) -> list:
    out = []
    for v in values or []:
        for part in [p.strip() for p in str(v).split(';') if p.strip()]:
            if not CLAUSE.match(part):
                raise W.Refused(f'done_when "{part}" is not a clause: file:<path>, commit:<regex>, '
                                f'decision:<id> <status>, said:<who>, mail:<subject>. Free text is refused, so every '
                                f'task names what closes it')
            out.append(part)
    if not out:
        raise W.Refused('a task needs --done-when: what closes it (file:, commit:, decision:, said:, mail:)')
    return out


def add(cfg: C.Config, title: str, owner: str, done_when: list, due: Optional[str] = None,
        rank: Optional[int] = None, body: str = '', tid: Optional[str] = None) -> int:
    tasks, _ = load(cfg.root)
    given = tid
    tid = tid or W.slug(title)
    if any(t.id == tid for t in tasks):
        if given:
            raise W.Refused(f'task "{tid}" exists; pass --id with another one')
        tid = W.unique(tid, lambda i: any(t.id == i for t in tasks))
    meta = {'id': tid, 'title': title, 'status': 'open', 'owner': owner.lower(), 'done_when': clauses(done_when),
            'opened': R.today().isoformat()}
    if due:
        meta['due'] = date.fromisoformat(due).isoformat()
    if rank:
        meta['priority'] = int(rank)
    print(f'task added: {_write(cfg, None, meta, body or title, {"event": "add"})}')
    return 0


def note(cfg: C.Config, tid: str, text: str, bookkeeping: bool = False) -> int:
    t = get(cfg, tid)
    if t.status not in OPEN:
        raise W.Refused(f'{tid} is {t.status}; reopen it first')
    text = f'{text} {BOOKKEEPING}' if bookkeeping else text
    _write(cfg, t, dict(t.meta), _with_note(t.body, text), {'event': 'edit', 'note': text[:500]})
    return 0


def block(cfg: C.Config, tid: str, on: Optional[str]) -> int:
    t = get(cfg, tid)
    meta = dict(t.meta)
    if on:
        meta.update(status='blocked', waiting_on=on)
        text = f'waiting on {on}'
    else:
        meta['status'] = 'open'
        meta.pop('waiting_on', None)
        text = 'no longer waiting'
    _write(cfg, t, meta, _with_note(t.body, text), {'event': 'edit', 'note': text[:500]})
    return 0


def close(cfg: C.Config, tid: str, evidence: list, dropped: bool = False, why: str = '') -> int:
    t = get(cfg, tid)
    if t.status not in OPEN:
        raise W.Refused(f'{tid} is already {t.status}')
    meta = dict(t.meta)
    meta.update(status='dropped' if dropped else 'done', closed_on=R.today().isoformat(), evidence=list(evidence))
    meta.pop('priority', None)
    body = _with_note(t.body, f'{"dropped" if dropped else "done"}: {why or ", ".join(evidence)}')
    print(f'task closed: {_write(cfg, t, meta, body, {"event": "close", "evidence": list(evidence), **({"note": why[:500]} if why else {})})}')
    return 0


def reopen(cfg: C.Config, tid: str, evidence: list) -> int:
    t = get(cfg, tid)
    if t.status in OPEN:
        raise W.Refused(f'{tid} is open')
    meta = {k: v for k, v in t.meta.items() if k not in ('closed_on', 'evidence')}
    meta['status'] = 'open'
    _write(cfg, t, meta, _with_note(t.body, f'reopened: {", ".join(evidence)}'), {'event': 'reopen', 'evidence': list(evidence)})
    return 0


def rank(cfg: C.Config, tid: str, n: Optional[int], bookkeeping: bool = False) -> int:
    t = get(cfg, tid)
    if t.status not in OPEN:
        raise W.Refused(f'{tid} is {t.status}; only an open task has a rank')
    meta = dict(t.meta)
    if n:
        meta['priority'] = int(n)
        text = f'ranked {n}'
    else:
        meta.pop('priority', None)
        text = 'rank removed'
    if bookkeeping:
        text += f' {BOOKKEEPING}'
    _write(cfg, t, meta, _with_note(t.body, text), {'event': 'edit', 'note': text})
    return 0


# ── the exits ─────────────────────────────────────────────────────────────────

def evidence_for(cfg: C.Config, t: Task, decisions: dict, tracked: set) -> Optional[str]:
    """The evidence of the first machine clause that holds, or None."""
    for clause in t.meta.get('done_when') or []:
        m = CLAUSE.match(str(clause))
        if not m or m.group('kind') not in MACHINE:
            continue
        kind, arg = m.group('kind'), m.group('arg').strip()
        if kind == 'file' and arg.rstrip('/') in tracked:
            return arg
        if kind == 'decision':
            did, _, status = arg.partition(' ')
            if decisions.get(did) == status.strip():
                return f'{C.DECISIONS}/{did}.md'
        if kind == 'commit':
            since = t.meta.get('opened')
            out = R.git(cfg.root, 'log', f'--since={since}', '--format=%h %s', '-E', '-i', f'--grep={arg}', '-n', '1')
            line = out.stdout.decode('utf-8', 'replace').strip()
            if out.returncode == 0 and line:
                return f'commit: {line.split()[0]}'
    return None


def resolvable(cfg: C.Config) -> list:
    """(task, evidence) for every open task whose machine-checkable clause holds."""
    from . import decisions as D
    tasks, _ = load(cfg.root)
    decs, _ = D.load(cfg.root)
    status = {d.id: d.status for d in decs}
    tracked = R.tracked_paths(cfg.root) or set()
    out = []
    for t in tasks:
        if t.status in OPEN:
            ev = evidence_for(cfg, t, status, tracked)
            if ev:
                out.append((t, ev))
    return out


def stale_ranks(tasks: list, on: Optional[date] = None):
    """([(task, days idle)] to warn, [(task, days idle)] to unrank)."""
    on = on or R.today()
    warn, drop = [], []
    for t in tasks:
        if t.status not in OPEN or not t.meta.get('priority'):
            continue
        moved = t.last_moved()
        idle = (on - moved).days if moved else 0
        if idle >= RANK_WARN_DAYS + RANK_GRACE_DAYS:
            drop.append((t, idle))
        elif idle >= RANK_WARN_DAYS:
            warn.append((t, idle))
    return warn, drop


def overdue(tasks: list, on: Optional[date] = None) -> list:
    on = on or R.today()
    return [t for t in tasks if t.status in OPEN and t.day('due') and t.day('due') < on]


def recently_closed(tasks: list, days: int = 7) -> list:
    on = R.today()
    return [t for t in tasks if t.status not in OPEN and t.day('closed_on')
            and (on - t.day('closed_on')).days <= days]


def ordered_open(tasks: list) -> list:
    return sorted((t for t in tasks if t.status in OPEN),
                  key=lambda t: (t.meta.get('priority') or 999, t.meta.get('due') or '9999', t.id))


# ── the task list ─────────────────────────────────────────────────────────────

def render_view(cfg: C.Config) -> str:
    from . import views as V
    tasks, _ = load(cfg.root)
    open_ = ordered_open(tasks)
    out = [f'# {cfg.name}: tasks', '',
           f'> **Generated from `tasks/` by LeanWiki; do not edit.** Write through `{V.CMD} task add | note | close`. '
           f'A task closes on the evidence its `done_when` names.', '']
    if open_:
        out += ['| Rank | Task | Owner | Due | Closes when |', '|---|---|---|---|---|']
        for t in open_:
            state = f' (waiting on {t.meta.get("waiting_on")})' if t.status == 'blocked' else ''
            out.append(f'| {t.meta.get("priority") or ""} | {t.title}{state} `{t.id}` | {str(t.meta.get("owner", "")).upper()} '
                       f'| {t.meta.get("due") or ""} | {"; ".join(t.meta.get("done_when") or [])} |')
    else:
        out.append('_No open tasks._')
    done = sorted((t for t in tasks if t.status not in OPEN), key=lambda t: (str(t.meta.get('closed_on')), t.id),
                  reverse=True)[:10]
    if done:
        # The ten closed last, not "this week": a view holds no date of today, so it changes only
        # when a task does.
        out += ['', '## Closed last', '']
        out += [f'- {t.title} `{t.id}`: {t.status} {t.meta.get("closed_on")}' for t in done]
    return V.with_marker('\n'.join(out).rstrip('\n') + '\n')
