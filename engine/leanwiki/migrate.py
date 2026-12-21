"""Turn an existing prose file into records without losing a line.

    lw.py migrate skeleton FILE     split the committed file into units; write the overlay to classify
    lw.py migrate check FILE        dry run: every unit classified, every record valid, coverage proven
    lw.py migrate apply FILE        write the records, then rewrite the file to what it keeps

Two halves, kept apart on purpose. The split is deterministic: the file is cut into units (a bullet
with its continuation lines, a table row, a paragraph; headings are structure), each identified by a
hash of its exact text. The judgement lives in an overlay, .leanwiki/migrations/<file>.yaml, keyed by
those hashes. An agent fills it in, unit by unit, with one of four actions:

    record   the unit becomes a record: give it a title (the claim in one sentence) and a domain,
             optionally scope, authority, governs, review_after_days, id; for history,
             `superseded_by: <id of a later unit's record>` or `retired_on: <date>`
    join     its text is added to the record another unit of this file becomes (`into: <id>`)
    keep     it stays in the file, which keeps a hand-written part
    drop     it goes, with a `reason` that names where its content already lives

Lossless: a record's body is its units' text, verbatim. `check` requires every unit to be
classified and every record to pass the same validation as any write (0 lost, 0 findings) before
`apply` writes anything. A unit edited after the skeleton has a hash the overlay does not know, and
`apply` refuses until it is classified, instead of guessing. The overlay stays in the repo as the
proof of where every unit went.
"""

import hashlib
import os
import re
from datetime import date
from pathlib import Path
from typing import Optional

import yaml

from . import config as C
from . import records as R
from . import views as V
from . import write as W

DIR = f'{C.ENGINE_DIR}/migrations'
HEADING = re.compile(r'^#{1,6} ')
BULLET = re.compile(r'^(\s*)([-*+]|\d+[.)])\s')
RULE = re.compile(r'^\s*([-*_]\s*){3,}$')
TABLE_RULE = re.compile(r'^\|[\s:|-]+\|?\s*$')
DATE = re.compile(r'\b(20\d\d-\d\d-\d\d)\b')
ACTIONS = ('record', 'join', 'keep', 'drop')


def unit_hash(text: str) -> str:
    return hashlib.sha256(text.encode('utf-8')).hexdigest()[:12]


def split(text: str) -> list:
    """[(kind, first line, text)] in file order. kind is 'unit' or 'structure' (headings, rules,
    table headers and separators, which the rewritten file rebuilds)."""
    lines = text.split('\n')
    out, buf, start, mode = [], [], 0, None

    def flush():
        nonlocal buf, mode
        if buf and '\n'.join(buf).strip():
            out.append(('unit', start, '\n'.join(buf).rstrip()))
        buf, mode = [], None

    table_head = False
    for n, line in enumerate(lines, 1):
        if not line.strip():
            flush()
            table_head = False
            continue
        if HEADING.match(line) or RULE.match(line):
            flush()
            out.append(('structure', n, line))
            continue
        if line.lstrip().startswith('|'):
            flush()
            if TABLE_RULE.match(line):
                out.append(('structure', n, line))
                table_head = False
            elif not table_head and n < len(lines) and TABLE_RULE.match(lines[n] if n < len(lines) else ''):
                out.append(('structure', n, line))          # the header row, above the separator
            else:
                out.append(('unit', n, line))
            continue
        b = BULLET.match(line)
        if b and not b.group(1):
            flush()
            buf, start, mode = [line], n, 'bullet'
            continue
        if mode == 'bullet' or (mode == 'para' and buf):
            buf.append(line)
            continue
        flush()
        buf, start, mode = [line], n, 'para'
    flush()
    return out


def units(text: str) -> list:
    return [(n, t) for kind, n, t in split(text) if kind == 'unit']


def overlay_path(cfg: C.Config, rel: str) -> Path:
    return cfg.path(DIR) / (re.sub(r'[^A-Za-z0-9]+', '-', rel).strip('-').lower() + '.yaml')


def committed_text(cfg: C.Config, rel: str) -> str:
    out = R.git(cfg.root, 'show', f'HEAD:{rel}')
    if out.returncode != 0:
        raise W.Refused(f'{rel} is not in the last commit; commit it first, so the migration has a fixed text to prove against')
    text = out.stdout.decode('utf-8', 'replace')
    if cfg.path(rel).read_text(encoding='utf-8') != text:
        raise W.Refused(f'{rel} has uncommitted changes; commit or discard them first')
    return text


def head_sha(cfg: C.Config) -> str:
    return R.git(cfg.root, 'rev-parse', 'HEAD').stdout.decode().strip()


def blame_days(cfg: C.Config, rel: str) -> dict:
    """{line number: date} of the commit that last touched each line (moves and copies followed)."""
    out = R.git(cfg.root, 'blame', '-M', '-C', '--line-porcelain', 'HEAD', '--', rel)
    days, line, current = {}, None, None
    for raw in out.stdout.decode('utf-8', 'replace').split('\n'):
        head = re.match(r'^[0-9a-f]{40} \d+ (\d+)', raw)
        if head:
            line = int(head.group(1))
        elif raw.startswith('author-time '):
            current = date.fromtimestamp(int(raw.split()[1]))
        elif raw.startswith('\t') and line is not None:
            days[line] = current
    return days


# ── skeleton ──────────────────────────────────────────────────────────────────

def skeleton(cfg: C.Config, rel: str) -> int:
    text = committed_text(cfg, rel)
    path = overlay_path(cfg, rel)
    old = {}
    if path.exists():
        data = yaml.safe_load(path.read_text(encoding='utf-8')) or {}
        old = {u.get('unit'): u for u in data.get('units') or [] if isinstance(u, dict)}
    entries = []
    for n, t in units(text):
        h = unit_hash(t)
        keep = {k: v for k, v in old.get(h, {}).items() if k not in ('unit', 'line', 'text')}
        entries.append({'unit': h, 'line': n, 'text': t, **(keep or {'action': ''})})
    data = {'file': rel, 'commit': head_sha(cfg)[:12],
            'note': 'Give every unit an action: record (title, domain), join (into), keep, drop (reason). '
                    f'Then `{V.CMD} migrate check {rel}` until it reports 0 lost, 0 findings.',
            'units': entries}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=120), encoding='utf-8')
    done = sum(1 for e in entries if e.get('action'))
    print(f'{path.relative_to(cfg.root)}: {len(entries)} unit(s), {done} already classified')
    return 0


# ── the plan an overlay describes ─────────────────────────────────────────────

def plan(cfg: C.Config, rel: str):
    """(records [(meta, body)], kept units, dropped units, problems) for a file and its overlay."""
    text = committed_text(cfg, rel)
    path = overlay_path(cfg, rel)
    if not path.exists():
        raise W.Refused(f'no overlay for {rel}; run `{V.CMD} migrate skeleton {rel}` first')
    data = yaml.safe_load(path.read_text(encoding='utf-8')) or {}
    by = {u.get('unit'): u for u in data.get('units') or [] if isinstance(u, dict)}
    problems, recs, order, kept, dropped = [], {}, [], [], []
    days = blame_days(cfg, rel)
    sha = head_sha(cfg)
    joins, by_id = [], {}
    for n, t in units(text):
        u = by.get(unit_hash(t))
        where = f'{rel}:{n}'
        if u is None:
            problems.append(f'{where}: this unit is not in the overlay (changed since the skeleton); run skeleton again')
            continue
        act = u.get('action') or ''
        if act not in ACTIONS:
            problems.append(f'{where}: no action (record, join, keep or drop)')
            continue
        if act == 'keep':
            kept.append((n, t))
        elif act == 'drop':
            if not str(u.get('reason') or '').strip():
                problems.append(f'{where}: a drop needs a reason that names where the content already lives')
            dropped.append((n, t))
        elif act == 'join':
            joins.append((where, u.get('into'), t, n))
        else:
            if not u.get('title') or not u.get('domain'):
                problems.append(f'{where}: a record needs a title (the claim in one sentence) and a domain')
                continue
            rid = u.get('id') or W.slug(u['title'])
            if rid in recs:
                problems.append(f'{where}: id "{rid}" is given to two units; set `id:` on one of them')
                continue
            lines = range(n, n + t.count('\n') + 1)
            seen = sorted(d for d in (days.get(i) for i in lines) if d)
            stamp = DATE.search(t)
            first = stamp.group(1) if stamp else (seen[0].isoformat() if seen else R.today().isoformat())
            on = R.today().isoformat()
            first = min(first, on)                    # a clock behind git's never dates a record ahead
            last = max(first, min(seen[-1].isoformat(), on)) if seen else first
            meta = {'id': rid, 'title': str(u['title']).strip(), 'domains': [str(u['domain'])], 'status': 'current',
                    'authority': u.get('authority') or 'owner',
                    'source': list(u.get('source') or []) or [f'commit: {sha[:12]}'],
                    'first_seen': first, 'last_confirmed': last,
                    'scope': u.get('scope') or 'domain', 'migrated_from': f'{rel}:{n}'}
            for key in ('governs', 'review_after_days'):
                if u.get(key):
                    meta[key] = u[key]
            if meta['scope'] == 'state':
                meta['review_after_days'] = min(int(meta.get('review_after_days') or R.STATE_DAYS), R.STATE_MAX_DAYS)
            recs[rid] = [meta, t]
            by_id[rid] = dict(u, _stamped=bool(stamp))
            order.append(rid)
    for where, into, t, n in joins:
        if into not in recs:
            problems.append(f'{where}: joins "{into}", which no unit of this file becomes')
        else:
            recs[into][1] += '\n\n' + t
    # History: a unit a later unit of the same file replaced, or one that no longer holds, goes
    # straight into the box, linked to its successor.
    for rid in order:
        meta = recs[rid][0]
        u = by_id.get(rid, {})
        succ, retired_on = u.get('superseded_by'), u.get('retired_on')
        if not succ and not retired_on:
            continue
        if succ:
            if succ not in recs or succ == rid:
                problems.append(f'{meta["migrated_from"]}: superseded_by "{succ}", which no other unit of this file becomes')
                continue
            closed = recs[succ][0]['first_seen']
            meta.update(status='superseded', superseded_by=succ, closed_on=closed)
            recs[succ][0].setdefault('supersedes', []).append(rid)
        else:
            closed = str(retired_on)
            meta.update(status='retired', closed_on=closed)
        if meta['first_seen'] > closed:
            if u.get('_stamped'):
                problems.append(f'{meta["migrated_from"]}: dated {meta["first_seen"]} in the text, after it closed '
                                f'({closed}); check the order of the two units')
            else:
                # No date in the text: git only knows when the file was committed. It held at
                # least until its successor; nothing says since when.
                meta['first_seen'] = closed
        meta['last_confirmed'] = min(meta['last_confirmed'], closed)
        meta.pop('governs', None)
    return [tuple(recs[i]) for i in order], kept, dropped, problems


def coverage(text: str, records: list, kept: list, dropped: list) -> list:
    """Units whose text is in no record, not kept and not dropped: what the migration would lose."""
    bodies = '\n\n'.join(b for _, b in records)
    held = {t for _, t in kept} | {t for _, t in dropped}
    return [(n, t) for n, t in units(text) if t not in held and t not in bodies]


def check(cfg: C.Config, rel: str, quiet: bool = False) -> int:
    records, kept, dropped, problems = plan(cfg, rel)
    store = W.Store(cfg)
    for meta, body in records:
        if meta['id'] in store.records:
            problems.append(f'{meta["migrated_from"]}: id "{meta["id"]}" is already a record; set another `id:`')
        store.put(meta, body)
    if not problems:
        problems += store.findings()
    lost = coverage(committed_text(cfg, rel), records, kept, dropped)
    for p in problems[:40]:
        print(f'✗ {p}')
    if len(problems) > 40:
        print(f'… and {len(problems) - 40} more')
    for n, t in lost[:10]:
        print(f'✗ lost: {rel}:{n}: {t[:80]}')
    print(f'{rel}: {len(records)} record(s), {len(kept)} kept, {len(dropped)} dropped; '
          f'{len(problems)} finding(s), {len(lost)} lost')
    return 1 if problems or lost else 0


def rewrite(text: str, kept: list, moved: int, day: str) -> str:
    """The file with only its kept units, each under the headings (and table header) it stood under,
    and a note after the title on where the rest went."""
    keep = {n for n, _ in kept}
    note = (f'> {moved} entr{"y" if moved == 1 else "ies"} of this file moved to records on {day}; '
            f'find any of them with `{V.CMD} search "<words>"`.')
    out, heads, table_head, titled = [], {}, [], False
    for kind, n, t in split(text):
        if kind == 'structure':
            if HEADING.match(t):
                level = len(t) - len(t.lstrip('#'))
                if level == 1 and not titled:
                    out += [t, '', note]
                    titled = True
                    continue
                heads = {lv: h for lv, h in heads.items() if lv < level}
                heads[level] = t
                table_head = []
            elif t.lstrip().startswith('|'):
                table_head.append(t)
            continue
        if not t.startswith('|'):
            table_head = []
        if n not in keep:
            continue
        for lv in sorted(heads):
            out += ['', heads[lv]]
        heads = {}
        if t.startswith('|'):
            if table_head:
                out += [''] + table_head
                table_head = []
            out.append(t)
        else:
            out += ['', t]
    if not titled:
        out = [note] + out
    return '\n'.join(out).strip('\n') + '\n'


def apply(cfg: C.Config, rel: str) -> int:
    if check(cfg, rel) != 0:
        print('nothing written: fix the overlay until check reports 0 findings, 0 lost')
        return 1
    records, kept, _, _ = plan(cfg, rel)
    text = committed_text(cfg, rel)
    store = W.Store(cfg)
    for meta, body in records:
        store.put(meta, body)
    events = [{'event': 'add', 'record': m['id'], 'evidence': [f'commit: {head_sha(cfg)[:12]}'],
               'note': f'migrated from {m["migrated_from"]}'} for m, _ in records]
    actor = os.environ.get('LEANWIKI_ACTOR')
    os.environ['LEANWIKI_ACTOR'] = 'migration'
    try:
        code = store.commit(events) if events else 0
    finally:
        if actor is None:
            os.environ.pop('LEANWIKI_ACTOR', None)
        else:
            os.environ['LEANWIKI_ACTOR'] = actor
    if code != 0:
        return code
    cfg.path(rel).write_text(rewrite(text, kept, len(records), R.today().isoformat()), encoding='utf-8')
    V.write_all(cfg)
    print(f'{rel}: {len(records)} record(s) written, {len(kept)} unit(s) kept in the file. '
          f'Review, then commit the records, the ledger, the views, the file and the overlay together.\n'
          f'Nothing is committed yet. To undo all of it: git checkout -- . && git clean -fd knowledge/ '
          f'(the last commit, {head_sha(cfg)[:12]}, holds the file as it was)')
    return 0


def main(cfg: C.Config, action: str, rel: str) -> int:
    rel = Path(rel).as_posix().lstrip('./')
    if rel in C.GENERATED or rel.startswith(C.KNOWLEDGE + '/'):
        print(f'{rel} is a LeanWiki file; migrate a hand-written one')
        return 1
    if not cfg.path(rel).is_file():
        print(f'{rel} is not a file in this repo')
        return 1
    fn = {'skeleton': skeleton, 'check': check, 'apply': apply}[action]
    return W.run(fn, cfg, rel)
