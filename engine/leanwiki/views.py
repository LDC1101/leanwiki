"""The views: every file an agent reads at length, generated from the records.

    knowledge/MEMORY.md    loaded by every session: core records in full, one line per other one
    STATE.md               loaded by every session: what is true now and will change
    <domain doc>           a hand-written head plus a generated block of the domain's records
    knowledge/INDEX.md     every current record, one line each; loaded by nobody, opened on demand
    knowledge/HISTORY.md   every closed record with what replaced it; loaded by nobody

Each view carries a marker with the sha256 of its content, and the gate renders every view again
and compares it byte for byte, so a hand edit or a stale copy fails whatever the marker says. A
loaded view fits its budget by construction: records in full while they fit, the rest one line
each, the oldest counted and left to the full index. Nothing is dropped from every view: each
current record keeps a line in INDEX.md, and the search finds all of them, closed ones included.
"""

import hashlib
import re
from datetime import date, timedelta
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from . import config as C
from . import records as R

CMD = 'python3 .leanwiki/lw.py'
MARKER = '<!-- generated:{kind} sha256:{digest} -->'
MARKER_RE = re.compile(r'^<!-- generated:(knowledge|state) sha256:[0-9a-f]{64} -->$', re.M)
BLOCK_START = '<!-- generated:current domain={} sha256:{} -->'
BLOCK_START_RE = re.compile(r'^<!-- generated:current domain=([a-z][a-z0-9]*) sha256:[0-9a-f]{64} -->$', re.M)
BLOCK_END = '<!-- /generated:current -->'
OVERFLOW_AT = 0.85       # of MEMORY.md's budget: above it, the longest domain indexes fold into INDEX.md
SLACK = 200              # bytes kept free for the marker lines when a view is fitted to its budget


def with_marker(text: str, kind: str = 'knowledge') -> str:
    return MARKER.format(kind=kind, digest=hashlib.sha256(text.encode('utf-8')).hexdigest()) + '\n' + text


def _kb(text: str) -> float:
    return len(text.encode('utf-8')) / 1024


def _key(cfg: C.Config):
    return lambda r: (cfg.order(r.domain), str(r.meta.get('first_seen', '')), r.id)


def _newest(rs: list) -> list:
    return sorted(rs, key=lambda r: (str(r.meta.get('first_seen', '')), r.id), reverse=True)


def _entry(r: R.Record) -> str:
    """A record as it reads in a view: its title, its own text, then its id."""
    body = r.body.strip('\n')
    if body.startswith((r.title, f'**{r.title}')):
        return f'{body} <!--{r.id}-->'
    if '\n' in body or re.match(r'^([-*]|\d+\.)\s|^\*\*', body):
        return f'**{r.title}**\n{body} <!--{r.id}-->'
    return f'**{r.title}.** {body} <!--{r.id}-->'


def _line(r: R.Record) -> str:
    return f'- {r.title} `{r.id}`'


def fit(head: list, full: list, ref: list, room: int, *, entry: Callable, line: Callable,
        tail_title: str, pointer: Callable, empty: str) -> list:
    """The parts of a view inside `room` bytes. The one-line list of everything not shown in full
    is reserved first: a record that gets neither its text nor its line is invisible, so full text
    goes only to what fits beside the complete list. If even the lines do not fit, the newest keep
    their line and the rest are counted, with a pointer to where every one of them is listed."""
    def size(parts):
        return len('\n'.join(parts).encode('utf-8')) + SLACK

    def tail_of(rs):
        return [tail_title] + [line(r) for r in rs] if rs else []

    parts, listed = list(head), []
    for n, r in enumerate(full):
        e = entry(r)
        if not listed and size(parts + [e] + tail_of(full[n + 1:] + ref)) <= room:
            parts.append(e)
        else:
            listed.append(r)
    rest = listed + ref
    if rest:
        if size(parts + tail_of(rest)) <= room:
            parts += tail_of(rest)
        else:
            keep = []
            for r in _newest(rest):
                if size(parts + tail_of(keep + [r]) + [pointer(len(rest) - len(keep) - 1)]) <= room:
                    keep.append(r)
                else:
                    break
            parts += tail_of(keep) + [pointer(len(rest) - len(keep))]
    if not full and not ref:
        parts.append(empty)
    return parts


# ── knowledge/MEMORY.md ───────────────────────────────────────────────────────

def memory_header(cfg: C.Config) -> str:
    return (f'# {cfg.name}: what every session knows\n\n'
            f'> Generated from `knowledge/` by LeanWiki; do not edit. Core records in full, the rest one line each '
            f'(`knowledge/<domain>/<id>.md`); every current record is in `knowledge/INDEX.md`, closed ones in '
            f'`knowledge/HISTORY.md`.\n')


def render_memory(records: list, cfg: C.Config) -> str:
    """Core records in full, then one index line per other current record. When the file would
    pass OVERFLOW_AT of its budget, the domains with the longest index fold, largest first, into
    one pointer line each to knowledge/INDEX.md, which always lists every current record."""
    budget = cfg.budget(C.MEMORY)
    current = sorted((r for r in records if r.status == 'current' and r.scope != 'state'), key=_key(cfg))
    core = [r for r in current if r.scope == 'core']
    rest = [r for r in current if r.scope != 'core']
    docs = {d.id: d.doc for d in cfg.domains if d.doc}
    known = cfg.domain_ids + sorted({r.domain for r in current} - set(cfg.domain_ids))
    by = {d: [r for r in rest if r.domain == d] for d in known}
    folded = set()

    def build():
        out = [memory_header(cfg).rstrip('\n')]
        for d in known:
            rs = [r for r in core if r.domain == d]
            if rs:
                out.append(f'\n## {cfg.title(d)}\n')
                out += [_entry(r) for r in rs]
        if rest:
            out.append('\n## Every other record')
            for d in known:
                rs = by[d]
                if not rs:
                    continue
                out.append(f'\n**{cfg.title(d)}**\n')
                if d in docs:
                    out.append(f'- {len(rs)} record(s), every one listed in `{docs[d]}` § Current')
                elif d in folded:
                    out.append(f'- {len(rs)} record(s), listed in `{C.INDEX}` § {cfg.title(d)}')
                else:
                    out += [_line(r) for r in rs]
        return with_marker('\n'.join(out).rstrip('\n') + '\n')

    text = build()
    if budget is None:
        return text
    limit = budget * 1024 * OVERFLOW_AT
    for d in sorted(by, key=lambda d: -len('\n'.join(_line(r) for r in by[d]))):
        if len(text.encode('utf-8')) <= limit or not by[d]:
            break
        if d in docs:
            continue
        folded.add(d)
        text = build()
    return text


# ── knowledge/INDEX.md and knowledge/HISTORY.md ───────────────────────────────

def render_index(records: list, cfg: C.Config) -> str:
    current = sorted((r for r in records if r.status == 'current'), key=_key(cfg))
    out = [f"""# {cfg.name}: every current record

> **Generated by LeanWiki; do not edit.** One line per current record, by domain, with its scope. Loaded by nobody: `knowledge/MEMORY.md` points here when a domain outgrows it. A record is `knowledge/<domain>/<id>.md`; closed ones are in `knowledge/HISTORY.md`."""]
    for d in dict.fromkeys(cfg.domain_ids + [r.domain for r in current]):
        rs = [r for r in current if r.domain == d]
        if rs:
            out.append(f'\n## {cfg.title(d)}\n')
            out += [f'- {r.title} `{r.id}` ({r.scope})' for r in rs]
    return with_marker('\n'.join(out).rstrip('\n') + '\n')


def render_history(records: list, cfg: C.Config) -> str:
    closed = sorted((r for r in records if r.status != 'current'), key=_key(cfg))
    home = {r.id: r.rel for r in records}
    out = [f"""# {cfg.name}: closed records

> **Generated by LeanWiki; do not edit.** Every record that no longer holds, with when it closed and what replaced it. Loaded by nobody; `{CMD} search "<words>"` finds these too, and `{CMD} list --as-of YYYY-MM-DD` shows what held on a day.
"""]
    for d in dict.fromkeys(cfg.domain_ids + [r.domain for r in closed]):
        rs = [r for r in closed if r.domain == d]
        if not rs:
            continue
        out.append(f'\n## {cfg.title(d)}\n')
        for r in rs:
            m = r.meta
            if r.status == 'superseded':
                nxt = m.get('superseded_by')
                why = f'superseded {m.get("closed_on")} by `{home.get(nxt, nxt)}`'
            elif r.status == 'promoted':
                why = f'promoted {m.get("closed_on")} to `{m.get("promoted_to")}`'
            else:
                why = f'retired {m.get("closed_on")}'
            out.append(f'### {r.title} `{r.id}`\n')
            out.append(f'_{why}; held from {m.get("first_seen")}_\n')
            out.append(r.body.strip('\n') + '\n')
    return with_marker('\n'.join(out).rstrip('\n') + '\n')


# ── STATE.md ──────────────────────────────────────────────────────────────────

def state_header(cfg: C.Config) -> str:
    return (f'# {cfg.name}: current state\n\n'
            f'> Generated by LeanWiki from `facts.yaml`, `tasks/`, `decisions/` and the records with scope `state`; '
            f'do not edit. A state line is retired a week after its check-by day unless confirmed.\n')


def render_state(records: list, cfg: C.Config) -> str:
    """The state page, generated as a whole from the facts, the tasks, the decisions and the state
    records. No date of today in it, so it changes only when one of those does. Tighter caps are
    tried in turn until the page fits its budget; each section counts what it leaves out."""
    from . import decisions as D
    from . import facts as F
    from . import tasks as T
    facts, _ = F.load(cfg.root)
    tasks, _ = T.load(cfg.root)
    decs, _ = D.load(cfg.root)
    numbers = sorted((facts or {}).items())
    ranked = [t for t in T.ordered_open(tasks) if t.meta.get('priority') and t.status == 'open']
    waiting = [t for t in T.ordered_open(tasks) if t.status == 'blocked']
    pending = sorted((d for d in decs if d.status == 'proposed'), key=lambda d: (str(d.meta.get('decided_on')), d.id))
    state = sorted((r for r in records if r.status == 'current' and r.scope == 'state'),
                   key=lambda r: (str(r.meta.get('last_confirmed', '')), r.id), reverse=True)
    budget = cfg.budget(C.STATE)
    room = int(budget * 1024) - SLACK if budget else 10 ** 9

    def more(n, cmd):
        return [f'- … {n} more: `{CMD} {cmd}`'] if n > 0 else []

    def number(key, f):
        unit = f' {f["unit"]}' if f.get('unit') else ''
        try:
            due = (date.fromisoformat(str(f.get('as_of'))) + timedelta(days=int(f.get('ttl_days')))).isoformat()
        except (TypeError, ValueError):
            due = '?'
        scen = f' ({f["scenario"]})' if f.get('scenario') else ''
        return f'- **{f.get("label") or key}**{scen}: {f.get("value")}{unit} _(as of {f.get("as_of")}, check by {due})_ `{key}`'

    def task(t):
        due = f', due {t.meta["due"]}' if t.meta.get('due') else ''
        return f'{t.meta.get("priority")}. {t.title} ({str(t.meta.get("owner", "")).upper()}{due}) `{t.id}`'

    def due(r):
        d = r.check_by()
        return f' _(check by {d.isoformat()})_' if d else ''

    def build(cap, full):
        out = [state_header(cfg).rstrip('\n')]
        if numbers:
            out += ['', '## Numbers', ''] + [number(k, f) for k, f in numbers[:cap]] + more(len(numbers) - cap, 'fact list')
        if ranked:
            out += ['', "## What's next", ''] + [task(t) for t in ranked[:cap]] + more(len(ranked) - cap, 'task list')
        open_all = [t for t in tasks if t.status in T.OPEN]
        if open_all:
            per = {}
            for t in open_all:
                per[str(t.meta.get('owner', '')).upper()] = per.get(str(t.meta.get('owner', '')).upper(), 0) + 1
            dated = sum(1 for t in open_all if t.meta.get('due'))
            out += ['', f'Open tasks: {len(open_all)} ({", ".join(f"{o} {n}" for o, n in sorted(per.items()))})'
                    + (f', {dated} with a due date' if dated else '') + f'. All of them: `{C.TASKS_VIEW}`; '
                    f'rank the ones being worked on (`{CMD} task rank <id> <n>`) so they show here.']
        if waiting:
            out += ['', '## Waiting on', ''] + [f'- {t.title}: waiting on {t.meta.get("waiting_on")} '
                                                f'({str(t.meta.get("owner", "")).upper()}) `{t.id}`' for t in waiting[:cap]] \
                + more(len(waiting) - cap, 'task list')
        if pending:
            out += ['', '## Decisions waiting for a person', ''] + [
                f'- {d.title} ({str(d.meta.get("owner", "")).upper()}) `{d.id}`' for d in pending[:cap]] \
                + more(len(pending) - cap, 'decide list')
        out += ['', '## Current state', '']
        if state:
            shown = state[:cap]
            if full:
                out += [f'- **{r.title}** {" ".join(r.body.split())}{due(r)} <!--{r.id}-->' for r in shown]
            else:
                out += [f'- {r.title}{due(r)} <!--{r.id}-->' for r in shown]
            out += more(len(state) - cap, 'list --scope state')
        else:
            out.append('_No state recorded yet._')
        return '\n'.join(out).rstrip('\n') + '\n'

    text = ''
    for cap, full in ((10 ** 6, True), (15, True), (10, False), (6, False), (3, False), (1, False)):
        text = build(cap, full)
        if len(text.encode('utf-8')) <= room:
            break
    return with_marker(text, kind='state')


# ── the generated block of a domain document ──────────────────────────────────

def block_header(cfg: C.Config, did: str) -> str:
    return (f'## Current\n\n> **Generated from the records of domain `{did}` by LeanWiki; do not edit between '
            f'the markers.** Each entry ends with its id; the record is `knowledge/<domain>/<id>.md`. Older and '
            f'closed records: `{CMD} search "<words>"`. Everything above the block is hand-written.\n')


def render_block(records: list, cfg: C.Config, did: str, room: int) -> str:
    cur = [r for r in records if r.status == 'current' and r.scope != 'state'
           and did in (r.meta.get('domains') or [])]
    full = _newest([r for r in cur if r.scope != 'reference'])
    ref = sorted((r for r in cur if r.scope == 'reference'), key=lambda r: r.title)
    parts = fit([block_header(cfg, did)], full, ref, room,
                entry=lambda r: f'### {r.title}\n\n{r.body.strip(chr(10))} <!--{r.id}-->\n',
                line=lambda r: f'- {r.title} <!--{r.id}-->',
                tail_title='### Also in force, one line each (open the record for the text)\n',
                pointer=lambda n: f'\n{n} older current record(s) of this domain are listed in `{C.INDEX}`.',
                empty='_No current records in this domain yet._')
    body = '\n'.join(parts).rstrip('\n') + '\n'
    return BLOCK_START.format(did, hashlib.sha256(body.encode('utf-8')).hexdigest()) + '\n' + body + BLOCK_END


def split_block(text: str):
    """(before, domain, after) around the block, or None when the file has none."""
    m = BLOCK_START_RE.search(text)
    if not m:
        return None
    end = text.find(BLOCK_END, m.end())
    if end == -1:
        return None
    return text[:m.start()], m.group(1), text[end + len(BLOCK_END):]


def doc_skeleton(cfg: C.Config, did: str) -> str:
    return (f'# {cfg.title(did)}\n\nWhat this domain covers and what a session working on it should know first. '
            f'This part is hand-written; the block below is generated from the records.\n\n')


def render_doc(cfg: C.Config, did: str, rel: str):
    def render(records):
        path = cfg.path(rel)
        text = path.read_text(encoding='utf-8') if path.exists() else doc_skeleton(cfg, did)
        parts = split_block(text)
        if parts is None:
            before, after = text.rstrip('\n') + '\n\n', '\n'
        else:
            before, _, after = parts
        room = int(cfg.budget(rel) * 1024) - len((before + after).encode('utf-8'))
        return before + render_block(records, cfg, did, room) + after
    return render


# ── the registry of views ─────────────────────────────────────────────────────

@dataclass(frozen=True)
class View:
    path: str
    render: Callable = field(compare=False)
    loaded: bool = True             # read by sessions, so it has a budget
    whole: bool = True              # generated as a whole (else: a block inside a hand-written file)


def views(cfg: C.Config) -> list:
    out = [View(C.MEMORY, lambda rs: render_memory(rs, cfg)),
           View(C.STATE, lambda rs: render_state(rs, cfg)),
           View(C.INDEX, lambda rs: render_index(rs, cfg), loaded=False),
           View(C.HISTORY, lambda rs: render_history(rs, cfg), loaded=False)]
    out += [View(d.doc, render_doc(cfg, d.id, d.doc), whole=False) for d in cfg.domains if d.doc]
    from . import decisions as D
    from . import tasks as T
    out += [View(C.TASKS_VIEW, lambda rs: T.render_view(cfg), loaded=False),
            View(C.DECISIONS_VIEW, lambda rs: D.render_view(cfg), loaded=False)]
    return out


def check(records: list, cfg: C.Config) -> list:
    """Findings for views that differ from their records or pass their budget."""
    findings = []
    for v in views(cfg):
        try:
            expected = v.render(records)
        except Exception as e:  # noqa: BLE001 - a renderer that fails is a finding, not a crash
            findings.append(f'{v.path}: its renderer failed ({e}); it cannot be compared with its records')
            continue
        path = cfg.path(v.path)
        actual = path.read_text(encoding='utf-8') if path.exists() else None
        if actual != expected:
            state = 'missing' if actual is None else 'differs from its records'
            findings.append(f'{v.path} is generated and {state}: a hand edit or a skipped regeneration. '
                            f'Change the records, never the view; `{CMD} generate` rewrites it')
        if not v.loaded:
            continue
        budget = cfg.budget(v.path)
        if budget is not None and _kb(expected) > budget:
            what = ('its core records alone' if v.path == C.MEMORY
                    else 'its hand-written part' if not v.whole else 'it')
            findings.append(f'{v.path} renders to {_kb(expected):.1f} KB against a {budget:g} KB budget, '
                            f'because {what} does not fit; move records to scope reference, merge or retire them')
    return findings


def write_all(cfg: C.Config, records: Optional[list] = None) -> list:
    """Render every view and write the ones that changed. Returns their paths."""
    if records is None:
        records, problems = R.load(cfg.root)
        if problems:
            raise ValueError('records that do not parse:\n  ' + '\n  '.join(problems))
    changed = []
    for v in views(cfg):
        text = v.render(records)
        path = cfg.path(v.path)
        if not path.exists() or path.read_text(encoding='utf-8') != text:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding='utf-8')
            changed.append(v.path)
    return changed
