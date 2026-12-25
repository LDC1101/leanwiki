"""Decisions: one file each, named after what they decide, with a lifecycle the gate asserts.

    lw.py decide add --title T --owner ab [--status proposed|accepted] [--governs K] [--decided-on D] [--body …]
    lw.py decide status ID accepted|implemented|overtaken|rejected --evidence S
    lw.py decide supersede OLD --title T --owner ab --evidence S [--body …]
    lw.py decide list

A decision is decisions/<id>.md and stays there whatever its status, so whatever cites it keeps
working. The body holds the decision, why, and what it accepts; dated updates go below. The gate
asserts: one decision in force per `governs` question, supersession linked both ways, a successor
named for every superseded one. The status command refuses what evidence alone cannot settle:
`superseded` (use supersede, which names the successor), reopening a closed decision (a person
does that, with --reopen), and `overtaken` or `rejected` while a current record cites it.
"""

from pathlib import Path
from typing import Optional

from . import config as C
from . import ledger as L
from . import records as R
from . import schema as S
from . import write as W

ORDER = ('id', 'title', 'status', 'owner', 'governs', 'supersedes', 'superseded_by', 'decided_on', 'closed_on')
DATES = ('decided_on', 'closed_on')
IN_FORCE = ('accepted', 'implemented')
LIVE = ('proposed',) + IN_FORCE
CLOSED = ('superseded', 'overtaken', 'rejected')
SIZE_KB = 8


def load(root: Path):
    base = Path(root) / C.DECISIONS
    out, problems = [], []
    if not base.exists():
        return out, problems
    for path in sorted(base.glob('*.md')):
        if not path.read_text(encoding='utf-8', errors='replace').startswith('---\n'):
            continue                    # the repo's own file, not a LeanWiki one: a document the search covers
        if path.name == 'INDEX.md' or path.name.startswith('.') or R.SENTINEL.match(path.name):
            continue
        rel = path.relative_to(root).as_posix()
        try:
            meta, body = R.parse(path.read_text(encoding='utf-8'))
        except (OSError, UnicodeDecodeError, ValueError) as e:
            problems.append(f'{rel}: {e}')
            continue
        out.append(R.Record(path=path, rel=rel, meta=meta, body=body))
    return out, problems


def check(decs: list, problems: list, cfg: C.Config) -> list:
    findings = list(problems)
    rule = S.load('decision')
    byid = {d.id: d for d in decs}
    governs = {}
    for d in decs:
        findings += [f'{d.rel}: {e}' for e in S.validate(d.meta, rule)]
        if d.id != d.path.stem:
            findings.append(f'{d.rel}: id "{d.id}" is not the file name')
        if not d.body.strip():
            findings.append(f'{d.rel}: the body is empty; a decision says what was decided and why')
        owner = str(d.meta.get('owner') or '')
        if cfg.owners and owner and owner not in cfg.owners:
            findings.append(f'{d.rel}: owner "{owner}" is not one of the owners in leanwiki.yaml')
        sb = d.meta.get('superseded_by')
        if sb and (sb not in byid or d.id not in (byid[sb].meta.get('supersedes') or [])):
            findings.append(f'{d.rel}: superseded_by "{sb}", which does not list it under supersedes')
        for old in d.meta.get('supersedes') or []:
            if old not in byid or byid[old].meta.get('superseded_by') != d.id:
                findings.append(f'{d.rel}: supersedes "{old}", which does not name it as superseded_by')
        if d.status in LIVE and d.meta.get('governs'):
            governs.setdefault(d.meta['governs'], []).append(d.id)
    for key, ids in sorted(governs.items()):
        if len(ids) > 1:
            findings.append(f'{len(ids)} decisions are live for "{key}" at once: {", ".join(ids)}; supersede all but one')
    return findings


def _write(cfg: C.Config, metas: list, events: list) -> None:
    decs, _ = load(cfg.root)
    by = {d.id: d for d in decs}
    for meta, body in metas:
        by[meta['id']] = R.Record(path=cfg.path(f'{C.DECISIONS}/{meta["id"]}.md'), rel=f'{C.DECISIONS}/{meta["id"]}.md',
                                  meta=meta, body=body)
    problems = check(list(by.values()), [], cfg)
    touched = {m['id'] for m, _ in metas}
    problems = [p for p in problems if any(t in p for t in touched)]
    if problems:
        raise W.Refused('; '.join(problems))
    with W.lock(cfg):
        for meta, body in metas:
            if not R.SAFE_ID.match(meta['id']):
                raise W.Refused(f'id {meta["id"]!r} is not a kebab-case slug')
            path = cfg.path(f'{C.DECISIONS}/{meta["id"]}.md')
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(R.render_record(meta, body, ORDER, DATES), encoding='utf-8')
        L.append(cfg.root, [{'kind': 'decision', **e} for e in events])
    from . import views as V
    V.write_all(cfg)


def get(cfg: C.Config, did: str) -> R.Record:
    decs, _ = load(cfg.root)
    for d in decs:
        if d.id == did:
            return d
    raise W.Refused(f'no decision "{did}"')


def _day(on: Optional[str]) -> str:
    """The day a decision was taken: today, or an earlier day given as YYYY-MM-DD (a meeting's)."""
    if not on:
        return R.today().isoformat()
    from datetime import date
    try:
        day = date.fromisoformat(on)
    except ValueError:
        raise W.Refused(f'--decided-on must be YYYY-MM-DD, not "{on}"')
    if day > R.today():
        raise W.Refused(f'--decided-on {on} is in the future')
    return on


def add(cfg: C.Config, title: str, owner: str, body: str, status: str = 'proposed', governs: Optional[str] = None,
        did: Optional[str] = None, decided_on: Optional[str] = None) -> int:
    on = _day(decided_on)
    given = did
    did = did or W.slug(title)
    if cfg.path(f'{C.DECISIONS}/{did}.md').exists():
        if given:
            raise W.Refused(f'decision "{did}" exists; pass --id with another one')
        did = W.unique(did, lambda i: cfg.path(f'{C.DECISIONS}/{i}.md').exists())
    meta = {'id': did, 'title': title, 'status': status, 'owner': owner.lower(), 'decided_on': on}
    if governs:
        meta['governs'] = governs
    _write(cfg, [(meta, body)], [{'event': 'add', 'record': did}])
    print(f'decision added: {C.DECISIONS}/{did}.md ({status})')
    return 0


def citing(cfg: C.Config, did: str) -> list:
    records, _ = R.load(cfg.root)
    path = f'{C.DECISIONS}/{did}.md'
    return [r for r in records if r.status == 'current' and path in R.source_paths(r)]


def set_status(cfg: C.Config, did: str, status: str, evidence: list, reopen: bool = False) -> int:
    d = get(cfg, did)
    if status == 'superseded':
        raise W.Refused('a decision is superseded by naming its successor: `lw.py decide supersede`')
    if d.status in CLOSED and status in LIVE and not reopen:
        raise W.Refused(f'{did} is {d.status}; reopening a closed decision is a person\'s act (pass --reopen)')
    if status in ('overtaken', 'rejected'):
        deps = citing(cfg, did)
        if deps:
            raise W.Refused(f'{len(deps)} current record(s) cite {did}: {", ".join(r.id for r in deps)}. '
                            f'Supersede or retire them first, so nothing in force rests on a closed decision')
    meta = dict(d.meta, status=status)
    if status in CLOSED:
        meta['closed_on'] = R.today().isoformat()
    else:
        meta.pop('closed_on', None)
    body = d.body.rstrip('\n') + f'\n\n**{R.today().isoformat()}:** status {d.status} → {status} ({", ".join(evidence)}).'
    _write(cfg, [(meta, body)], [{'event': 'reopen' if reopen else 'edit', 'record': did, 'evidence': list(evidence),
                                  'note': f'status {d.status} -> {status}'}])
    print(f'{did}: {d.status} → {status}')
    return 0


def supersede(cfg: C.Config, old_id: str, title: str, owner: str, body: str, evidence: list,
              did: Optional[str] = None, decided_on: Optional[str] = None) -> int:
    old = get(cfg, old_id)
    if old.status not in LIVE:
        raise W.Refused(f'{old_id} is {old.status}; only a live decision can be superseded')
    did = did or W.slug(title)
    on = _day(decided_on)
    new = {'id': did, 'title': title, 'status': 'accepted', 'owner': owner.lower(), 'supersedes': [old_id],
           'decided_on': on}
    if old.meta.get('governs'):
        new['governs'] = old.meta['governs']
    om = dict(old.meta, status='superseded', superseded_by=did, closed_on=on)
    _write(cfg, [(om, old.body), (new, body)],
           [{'event': 'supersede', 'record': did, 'supersedes': [old_id], 'evidence': list(evidence)}])
    print(f'decision {old_id} superseded by {C.DECISIONS}/{did}.md')
    return 0


def render_view(cfg: C.Config) -> str:
    from . import views as V
    decs, _ = load(cfg.root)
    out = [f'# {cfg.name}: decisions', '',
           f'> **Generated from `decisions/` by LeanWiki; do not edit.** Write through `{V.CMD} decide add | status | supersede`.']
    for title, group in (('Waiting for a person', ('proposed',)), ('In force', IN_FORCE), ('History', CLOSED)):
        ds = sorted((d for d in decs if d.status in group), key=lambda d: (str(d.meta.get('decided_on')), d.id), reverse=True)
        if ds:
            out += ['', f'## {title}', '']
            for d in ds:
                extra = f' → `{d.meta["superseded_by"]}`' if d.meta.get('superseded_by') else ''
                out.append(f'- {d.title} `{d.id}` ({d.status}, {d.meta.get("decided_on")}, {str(d.meta.get("owner", "")).upper()}){extra}')
    if len(out) == 3:
        out += ['', '_No decisions recorded yet._']
    return V.with_marker('\n'.join(out).rstrip('\n') + '\n')
