"""The one way a record is written: add, supersede, confirm, retire, promote, rescope.

What every write does:
    1. shows the current records closest to the new text (the same `governs` key first) and
       refuses an `add` that looks like one of them unless the writer says it is new: the writer
       decides add, supersede, confirm or nothing
    2. validates the whole registry with the change applied (schema, supersession, one current
       record per `governs` key, sources); nothing is written on a finding
    3. writes the record(s), moves a record that closes into closed/ and repoints every record
       that cited its old path, appends one event per change to the ledger, regenerates the views

It holds a lock in the git folder, so two writers at the same moment queue instead of interleaving.
Exit codes: 0 written, 1 refused (nothing written), 3 similar records exist.
"""

import fcntl
import re
import shutil
import sys
import tempfile
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Optional

from . import config as C
from . import ledger as L
from . import records as R
from . import views as V

SIMILAR_AT = 0.35       # the score at which an `add` stops and asks


class Refused(Exception):
    """A write that cannot go ahead; the message says why. Nothing was written."""


def local_dir(cfg: C.Config) -> Path:
    """This clone's private folder inside .git: locks and notes that are never committed."""
    out = R.git(cfg.root, 'rev-parse', '--git-common-dir')
    if out.returncode != 0:
        raise Refused(f'{cfg.root} is not a git repo; a LeanWiki lives in one')
    path = Path(out.stdout.decode().strip())
    path = (path if path.is_absolute() else cfg.root / path) / 'leanwiki'
    path.mkdir(parents=True, exist_ok=True)
    return path


@contextmanager
def lock(cfg: C.Config):
    with open(local_dir(cfg) / 'write.lock', 'a') as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def slug(title: str) -> str:
    s = title.lower().translate(str.maketrans({'ä': 'ae', 'ö': 'oe', 'ü': 'ue', 'ß': 'ss'}))
    s = re.sub(r'[^a-z0-9]+', '-', s).strip('-')
    out = ''
    for w in s.split('-'):
        if len(out) + len(w) + 1 > 60:
            break
        out = f'{out}-{w}' if out else w
    return out or 'record'


class Store:
    """The registry with pending changes, validated as a whole before anything lands."""

    def __init__(self, cfg: C.Config):
        self.cfg = cfg
        records, problems = R.load(cfg.root)
        if problems:
            raise Refused('records that do not parse; fix them first:\n  ' + '\n  '.join(problems))
        self.records = {r.id: r for r in records}
        self.pending = {}           # id -> (meta, body)
        self.repointed = []

    def get(self, rid: str) -> R.Record:
        if rid in self.pending:
            meta, body = self.pending[rid]
            return R.Record(path=self.cfg.path(R.record_rel(meta)), rel=R.record_rel(meta), meta=meta, body=body)
        if rid not in self.records:
            raise Refused(f'no record "{rid}" (`{V.CMD} search "<words>"` finds it by its text)')
        return self.records[rid]

    def put(self, meta: dict, body: str):
        self.pending[meta['id']] = (meta, body)

    def moves(self) -> dict:
        """{old path: new path} for every pending record that closes and so moves into closed/."""
        out = {}
        for meta, _ in self.pending.values():
            old = self.records.get(meta['id'])
            if old is not None and old.rel != R.record_rel(meta):
                out[old.rel] = R.record_rel(meta)
        return out

    def repoint(self):
        """Records whose `source` cites a record that closes now cite its new path in closed/,
        where the text they relied on still stands. Without this the write passes (the old path is
        still in git's index) and the commit gate refuses afterwards."""
        moves = self.moves()
        if not moves:
            return
        before = set(self.pending)
        candidates = [(rid, m, b) for rid, (m, b) in self.pending.items()] + \
                     [(r.id, r.meta, r.body) for r in self.records.values() if r.id not in before]
        for rid, meta, body in candidates:
            src = list(meta.get('source') or [])
            new = []
            for s in src:
                m = R.PATH_SOURCE.match(str(s)) if not R.TYPED_SOURCE.match(str(s)) else None
                path = m.group('path').rstrip('/') if m else None
                new.append(str(s).replace(path, moves[path], 1) if path in moves else s)
            if new != src:
                self.pending[rid] = (dict(meta, source=new), body)
                if rid not in before:
                    self.repointed.append(rid)

    def findings(self) -> list:
        """Findings for the registry as it would stand after the pending writes, checked in memory:
        each pending record is rendered and parsed back, so what is checked is what will be written."""
        self.repoint()
        gone = set(self.moves())
        records = [r for r in self.records.values() if r.id not in self.pending]
        for meta, body in self.pending.values():
            try:
                rel = R.record_rel(meta)
            except ValueError as e:
                return [str(e)]
            m, b = R.parse(R.render_record(meta, body))
            records.append(R.Record(path=self.cfg.path(rel), rel=rel, meta=m, body=b))
        tracked = R.tracked_paths(self.cfg.root, untracked=True)
        if tracked is not None:
            tracked = (tracked | {R.record_rel(m) for m, _ in self.pending.values()}) - gone
        return R.check_records(records, [], self.cfg, tracked=tracked)

    def baseline(self) -> set:
        """Findings the registry already has before this write (left by a merge, say): a write is
        refused only for what it adds, so one broken record never blocks every other write."""
        records = list(self.records.values())
        self._tracked = R.tracked_paths(self.cfg.root, untracked=True)
        return set(R.check_records(records, [], self.cfg, tracked=self._tracked))

    def commit(self, events: list) -> int:
        before = self.baseline()
        findings = [f for f in self.findings() if f not in before]
        touched = set(self.pending) - set(self.repointed)
        relevant = [f for f in findings if any(i in f for i in touched)] or findings
        if findings:
            print('refused, nothing written:')
            for f in relevant[:12]:
                print(f'  ✗ {f}')
            return 1
        with lock(self.cfg):
            moved = []
            for meta, body in self.pending.values():
                old = self.records.get(meta['id'])
                path = self.cfg.path(R.record_rel(meta))
                if old is not None and old.path != path:
                    if not (old.path.parent.name != R.CLOSED_DIR and path.parent.name == R.CLOSED_DIR
                            and path.parent.parent == old.path.parent):
                        raise Refused(f'{meta["id"]} would move from {old.rel}: a record never changes its '
                                      f'first domain, and a closed one never reopens by moving')
                    moved.append(old.path)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(R.render_record(meta, body), encoding='utf-8')
            for gone in moved:
                gone.unlink()
            L.append(self.cfg.root, events)
            V.write_all(self.cfg)
        first = events[0]
        for rid in sorted(touched):
            m = self.pending[rid][0]
            print(f'{first["event"]}: {R.record_rel(m)} ({m["status"]}, {m.get("scope")})')
        for rid in sorted(self.repointed):
            print(f'source repointed: {R.record_rel(self.pending[rid][0])} now cites the closed record')
        closed = [rid for rid in touched if self.pending[rid][0]['status'] != 'current']
        for rid in closed:
            deps = [r for r in R.mentions(list(self.records.values()), rid) if r.id not in touched]
            if deps:
                print(f'\n{len(deps)} current record(s) may lean on `{rid}`, which no longer holds. '
                      f'Check each now (supersede, retire, or confirm if it still holds):')
                for r in deps:
                    print(f'  {r.id}: {r.title} ({r.rel})')
        return 0


def _meta(store: Store, *, title: str, domains: list, source: list, scope: Optional[str],
          authority: Optional[str], governs: Optional[str], review_after_days: Optional[int],
          first_seen: Optional[str], rid: Optional[str], base: Optional[dict] = None) -> dict:
    base = base or {}
    domains = domains or base.get('domains')
    if not domains:
        raise Refused('a record needs --domain (the first one is its folder)')
    on = R.today().isoformat()
    meta = {
        'id': rid or slug(title),
        'title': title,
        'domains': list(domains),
        'status': 'current',
        'authority': authority or base.get('authority') or 'owner',
        'source': list(source or []),
        'first_seen': first_seen or on,
        'last_confirmed': on,
        'scope': scope or base.get('scope') or 'domain',
    }
    if governs or base.get('governs'):
        meta['governs'] = governs or base.get('governs')
    days = review_after_days or base.get('review_after_days')
    if meta['scope'] == 'state':
        days = min(int(days or R.STATE_DAYS), R.STATE_MAX_DAYS)
    if days:
        meta['review_after_days'] = int(days)
    taken = lambda i: i in store.records or i in store.pending  # noqa: E731
    if taken(meta['id']):
        if rid:
            raise Refused(f'id "{meta["id"]}" exists; pass --id with another one')
        meta['id'] = unique(meta['id'], taken)
    return meta


def unique(base: str, taken) -> str:
    """An id made from a title that is already taken (a price back at an earlier value, a lesson
    learned twice) gets the day, then a number: ids are never reused."""
    day = R.today().isoformat()
    candidate = f'{base[:69]}-{day}'
    n = 2
    while taken(candidate):
        candidate = f'{base[:66]}-{day}-{n}'
        n += 1
    return candidate


def show_similar(store: Store, text: str, governs: Optional[str] = None, k: int = 5) -> list:
    hits = R.similar(list(store.records.values()), text, k=k, governs=governs)
    for score, r in hits:
        print(f'  {score:4.2f}  {r.id} ({r.domain}, {r.scope}): {r.title}')
    return hits


def similar(cfg: C.Config, text: str, governs: Optional[str] = None, k: int = 5) -> int:
    if not show_similar(Store(cfg), text, governs=governs, k=k):
        print('  nothing similar among the current records')
    return 0


def add(cfg: C.Config, *, title: str, body: str, new: bool = False, note: Optional[str] = None, **kw) -> int:
    store = Store(cfg)
    hits = R.similar(list(store.records.values()), f'{title} {body}', governs=kw.get('governs'))
    if [h for h in hits if h[0] >= SIMILAR_AT] and not new:
        print('similar current records exist; nothing written:')
        show_similar(store, f'{title} {body}', governs=kw.get('governs'))
        print('decide: `supersede <id>` if this replaces one, `confirm <id>` if it restates one, '
              'or rerun with --new if it is a different claim')
        return 3
    meta = _meta(store, title=title, **kw)
    store.put(meta, body)
    return store.commit([{'event': 'add', 'record': meta['id'],
                          **({'evidence': meta['source']} if meta['source'] else {}),
                          **({'note': note} if note else {})}])


def supersede(cfg: C.Config, old_id: str, *, title: str, body: str, note: Optional[str] = None, **kw) -> int:
    store = Store(cfg)
    old = store.get(old_id)
    if old.status != 'current':
        raise Refused(f'{old.id} is {old.status}; only a current record can be superseded')
    if not kw.get('source'):
        raise Refused('a superseding record needs --source: what says the old one no longer holds')
    meta = _meta(store, title=title, base=old.meta, **kw)
    meta['supersedes'] = [old.id]
    store.put(dict(old.meta, status='superseded', superseded_by=meta['id'], closed_on=R.today().isoformat()),
              old.body)
    store.put(meta, body)
    return store.commit([{'event': 'supersede', 'record': meta['id'], 'supersedes': [old.id],
                          'evidence': meta['source'], **({'note': note} if note else {})}])


def merge(cfg: C.Config, ids: list, *, title: str, body: str, source: list, note: Optional[str] = None,
          **kw) -> int:
    """Several records that say the same become one new record, which supersedes all of them."""
    store = Store(cfg)
    olds = [store.get(i) for i in ids]
    for o in olds:
        if o.status != 'current':
            raise Refused(f'{o.id} is {o.status}; only current records can be merged')
    if not source:
        raise Refused('a merge needs a source')
    meta = _meta(store, title=title, base=olds[0].meta, source=source, **kw)
    meta['supersedes'] = [o.id for o in olds]
    for o in olds:
        store.put(dict(o.meta, status='superseded', superseded_by=meta['id'], closed_on=R.today().isoformat()), o.body)
    store.put(meta, body)
    return store.commit([{'event': 'supersede', 'record': meta['id'], 'supersedes': meta['supersedes'],
                          'evidence': list(source), **({'note': note[:500]} if note else {})}])


def confirm(cfg: C.Config, ids: list, source: Optional[list] = None) -> int:
    """One or more records still hold. Several ids are one change: records that fail the check
    together are confirmed together."""
    store = Store(cfg)
    events = []
    for rid in ids:
        r = store.get(rid)
        if r.status != 'current':
            raise Refused(f'{r.id} is {r.status}; a closed record cannot be confirmed')
        m = dict(r.meta, last_confirmed=R.today().isoformat())
        m['source'] = list(dict.fromkeys(list(m.get('source') or []) + list(source or [])))
        store.put(m, r.body)
        events.append({'event': 'confirm', 'record': r.id, **({'evidence': list(source)} if source else {})})
    return store.commit(events)


def retire(cfg: C.Config, rid: str, why: str, evidence: list) -> int:
    store = Store(cfg)
    r = store.get(rid)
    if r.status != 'current':
        raise Refused(f'{r.id} is already {r.status}')
    store.put(dict(r.meta, status='retired', closed_on=R.today().isoformat()), r.body)
    return store.commit([{'event': 'retire', 'record': r.id, 'evidence': list(evidence), 'note': why[:500]}])


def promote(cfg: C.Config, rid: str, to: str) -> int:
    store = Store(cfg)
    r = store.get(rid)
    if r.status != 'current':
        raise Refused(f'{r.id} is {r.status}; only a current record can be promoted')
    store.put(dict(r.meta, status='promoted', promoted_to=to, closed_on=R.today().isoformat()), r.body)
    return store.commit([{'event': 'promote', 'record': r.id, 'target': to}])


def rescope(cfg: C.Config, rid: str, scope: str, why: str, evidence: list) -> int:
    store = Store(cfg)
    r = store.get(rid)
    if r.status != 'current':
        raise Refused(f'{r.id} is {r.status}; only a current record has a scope that shows')
    if r.scope == scope:
        raise Refused(f'{r.id} is already scope {scope}')
    m = dict(r.meta, scope=scope)
    if scope == 'state':
        m['review_after_days'] = min(int(m.get('review_after_days') or R.STATE_DAYS), R.STATE_MAX_DAYS)
    store.put(m, r.body)
    return store.commit([{'event': 'edit', 'record': r.id, 'evidence': list(evidence),
                          'note': f'scope {r.scope} → {scope}: {why}'[:500]}])


def body_of(body: Optional[str], body_file: Optional[str]) -> str:
    if body_file:
        return Path(body_file).read_text(encoding='utf-8')
    if body:
        return body
    raise Refused('a record needs its text: --body "…" or --body-file FILE')


def run(fn, *args, **kw) -> int:
    """Call a write and turn a refusal into exit code 1 with its reason."""
    try:
        return fn(*args, **kw)
    except Refused as e:
        print(f'refused, nothing written: {e}', file=sys.stderr)
        return 1
