"""One search over everything the wiki knows, current and closed: what holds, what held, and when it closed.

    lw.py search "wholesale shipping day"               the best hits, current and closed
    lw.py search "wholesale price" --as-of 2026-08-01   what was in force on that day
    lw.py search "supplier" --history                   only what is closed or archived
    lw.py search "supplier" --live                      only what holds now

What it covers: every record (current ones as `live`, closed ones as `history`), the ledger, and
the Markdown files leanwiki.yaml names under `search` (the generated views are left out, since
they repeat the records, and so is the generated block of every domain document). Every hit is
labelled with what it is and whether it still holds, and a closed record names what replaced it.

Keyword search with BM25 ranking (SQLite FTS5): no model and no second data store. The index is
built in memory on every call, so a record written a second ago is found and nothing goes stale.
"""

import fnmatch
import json
import re
import sqlite3
from datetime import date
from pathlib import Path
from typing import Optional

from . import config as C
from . import ledger as L
from . import records as R
from . import views as V

DATE = re.compile(r'\b(20\d\d-\d\d-\d\d)\b')
HEADING = re.compile(r'^(#{1,4}) (.*)$')
WORD = re.compile(r'[^\W_]+', re.UNICODE)
BLOCK = re.compile(r'<!-- generated:current.*?<!-- /generated:current -->', re.S)


def units_of_markdown(rel: str, text: str, where: str):
    """A Markdown file as sections by heading; every table row is a unit of its own."""
    heading, start, buf = '', 1, []

    def flush():
        body = '\n'.join(buf).strip()
        if body:
            m = DATE.search(heading + ' ' + body)
            yield {'path': rel, 'line': start, 'where': where, 'title': heading or rel,
                   'text': f'{heading}\n{body}', 'date': m.group(1) if m else ''}

    for n, line in enumerate(text.split('\n'), 1):
        h = HEADING.match(line)
        if h:
            yield from flush()
            heading, start, buf = h.group(2).strip(), n, []
        elif line.startswith('|') and not set(line.replace('|', '').strip()) <= set('-: '):
            m = DATE.search(line)
            yield {'path': rel, 'line': n, 'where': where, 'title': heading or rel,
                   'text': f'{heading}\n{line}', 'date': m.group(1) if m else ''}
        else:
            if not buf:
                start = n
            buf.append(line)
    yield from flush()


def units_of_records(root: Path):
    records, _ = R.load(root)
    for r in records:
        succ = r.meta.get('superseded_by') or r.meta.get('promoted_to') or ''
        yield {'path': r.rel, 'line': 1, 'where': 'live' if r.status == 'current' else 'history', 'id': r.id,
               'title': r.title, 'date': str(r.meta.get('closed_on') or r.meta.get('last_confirmed') or ''),
               'status': r.status + (f' → {succ}' if succ else ''),
               'first_seen': str(r.meta.get('first_seen') or ''), 'closed_on': str(r.meta.get('closed_on') or ''),
               'text': f'{r.title}\n{r.id}\n{r.body}'}


def units_of_ledger(root: Path):
    events, _ = L.read(root)
    for n, ev in enumerate(events, 1):
        yield {'path': C.LEDGER, 'line': n, 'where': 'ledger', 'id': ev.get('record', ''),
               'title': f'{ev.get("event")} {ev.get("record")}', 'date': str(ev.get('ts', ''))[:10],
               'text': ' '.join(str(ev.get(k, '')) for k in ('event', 'record', 'actor', 'note'))
               + ' ' + ' '.join(ev.get('evidence') or [])}


def units_of_tasks_and_decisions(root: Path):
    from . import decisions as D
    from . import tasks as T
    tasks, _ = T.load(root)
    for t in tasks:
        live = t.status in T.OPEN
        yield {'path': t.rel, 'line': 1, 'where': 'live' if live else 'history', 'id': t.id,
               'title': f'task: {t.title}', 'status': f'task {t.status}',
               'date': str(t.meta.get('closed_on') or t.meta.get('opened') or ''),
               'first_seen': str(t.meta.get('opened') or ''), 'closed_on': str(t.meta.get('closed_on') or ''),
               'text': f'{t.title}\n{t.id}\n{t.body}'}
    decs, _ = D.load(root)
    for d in decs:
        succ = f' → {d.meta["superseded_by"]}' if d.meta.get('superseded_by') else ''
        yield {'path': d.rel, 'line': 1, 'where': 'live' if d.status in D.LIVE else 'history', 'id': d.id,
               'title': f'decision: {d.title}', 'status': f'decision {d.status}{succ}',
               'date': str(d.meta.get('closed_on') or d.meta.get('decided_on') or ''),
               'first_seen': str(d.meta.get('decided_on') or ''), 'closed_on': str(d.meta.get('closed_on') or ''),
               'text': f'{d.title}\n{d.id}\n{d.body}'}


def units_of_facts(root: Path):
    from . import facts as F
    facts, _ = F.load(root)
    for key, f in sorted((facts or {}).items()):
        if not isinstance(f, dict):
            continue
        yield {'path': C.FACTS, 'line': 1, 'where': 'live', 'id': key, 'title': f'number: {f.get("label") or key}',
               'status': 'fact', 'date': str(f.get('as_of') or ''),
               'text': f'{key.replace(".", " ").replace("_", " ")} {f.get("label", "")} {f.get("value")} '
                       f'{f.get("unit", "")} {f.get("scenario", "")} {f.get("source", "")}'}


def _matches(rel: str, globs: list) -> bool:
    return any(fnmatch.fnmatch(rel, g) or (g.startswith('**/') and fnmatch.fnmatch(rel, g[3:])) for g in globs)


def own(cfg: C.Config, rel: str) -> bool:
    """A task or decision file LeanWiki wrote (it starts with frontmatter), not the repo's own."""
    try:
        return cfg.path(rel).read_text(encoding='utf-8', errors='replace').startswith('---\n')
    except OSError:
        return False


def documents(cfg: C.Config):
    """(rel, where) for the Markdown files the search covers: tracked or new, never ignored ones."""
    out = R.git(cfg.root, 'ls-files', '-z', '--cached', '--others', '--exclude-standard')
    files = [p for p in out.stdout.decode('utf-8', 'replace').split('\0') if p] if out.returncode == 0 else []
    skip = set(C.GENERATED)
    for rel in sorted(set(files)):
        if rel in skip or rel.startswith((C.KNOWLEDGE + '/', C.ENGINE_DIR + '/')) or not rel.endswith('.md'):
            continue
        if rel.startswith((C.TASKS + '/', C.DECISIONS + '/')) and own(cfg, rel):
            continue                                    # a LeanWiki task or decision: indexed as one, below
        if _matches(rel, cfg.search['history']):
            yield rel, 'history'
        elif _matches(rel, cfg.search['live']):
            yield rel, 'live'


def corpus(cfg: C.Config):
    for rel, where in documents(cfg):
        try:
            text = cfg.path(rel).read_text(encoding='utf-8')
        except (OSError, UnicodeDecodeError):
            continue
        yield from units_of_markdown(rel, BLOCK.sub('', text), where)
    yield from units_of_records(cfg.root)
    yield from units_of_tasks_and_decisions(cfg.root)
    yield from units_of_facts(cfg.root)
    yield from units_of_ledger(cfg.root)


def query_of(text: str) -> str:
    words = [w.lower() for w in WORD.findall(text) if len(w) > 2 and w.lower() not in R.STOP]
    return ' OR '.join(f'"{w}"' for w in dict.fromkeys(words))


def search(cfg: C.Config, text: str, k: int = 8, where: Optional[set] = None,
           as_of: Optional[date] = None) -> list:
    db = sqlite3.connect(':memory:')
    db.execute('CREATE VIRTUAL TABLE u USING fts5(title, text, path UNINDEXED, line UNINDEXED, '
               'kind UNINDEXED, status UNINDEXED, day UNINDEXED, id UNINDEXED, first UNINDEXED, '
               'closed UNINDEXED, tokenize="porter unicode61 remove_diacritics 2")')
    db.executemany('INSERT INTO u VALUES (?,?,?,?,?,?,?,?,?,?)',
                   [(u['title'], u['text'], u['path'], u['line'], u['where'], u.get('status', ''),
                     u.get('date', ''), u.get('id', ''), u.get('first_seen', ''), u.get('closed_on', ''))
                    for u in corpus(cfg)])
    q = query_of(text)
    if not q:
        return []
    rows = db.execute('SELECT path, line, kind, status, day, title, id, first, closed, '
                      'snippet(u, 1, "", "", " … ", 18), bm25(u, 4.0, 1.0) AS s '
                      'FROM u WHERE u MATCH ? ORDER BY s LIMIT 400', (q,)).fetchall()
    on = as_of.isoformat() if as_of else None
    rows = sorted(rows, key=lambda row: row[2] == 'ledger')     # the ledger backs a hit up; it comes last
    rows = newer_first(rows)
    out, seen = [], set()
    for path, line, kind, status, day, title, rid, first, closed, snip, score in rows:
        if path in seen:
            continue                    # a long file's other sections would crowd out every other file
        if where and kind not in where:
            continue
        if on:
            if path.startswith((C.KNOWLEDGE + '/', C.TASKS + '/', C.DECISIONS + '/')) and path != C.LEDGER:
                if not first or first > on or (closed and closed <= on):
                    continue
            elif day and day > on:
                continue
        seen.add(path)
        out.append({'path': path, 'line': line, 'kind': kind, 'status': status, 'date': day,
                    'title': title, 'id': rid, 'snippet': re.sub(r'\s+', ' ', snip), 'score': round(score, 3)})
        if len(out) >= k:
            break
    return out


def newer_first(rows: list) -> list:
    """Two current records on the same subject (their titles start alike) are a contradiction the
    weekly review has not resolved yet. Until then the newer one is shown first and the older one is
    labelled, so a reader takes the newer answer and knows the other may be outdated."""
    rows = [list(r) for r in rows]
    live = [r for r in rows if r[2] == 'live' and r[0].startswith(C.KNOWLEDGE + '/')]
    for i, a in enumerate(live):
        for b in live[i + 1:]:
            if a[6] != b[6] and R.same_subject(a[5], b[5]):
                older, newer = (a, b) if (a[7], a[4]) < (b[7], b[4]) else (b, a)
                if 'possibly outdated' not in older[3]:
                    older[3] = f'{older[3]}, possibly outdated: same subject as {newer[6]}'
                if rows.index(older) < rows.index(newer):
                    rows.remove(newer)
                    rows.insert(rows.index(older), newer)
    return [tuple(r) for r in rows]


def label(h: dict) -> str:
    if h['kind'] == 'ledger':
        return f"ledger {h['date']}"
    return ' · '.join([h['kind']] + [b for b in (h['status'], h['date']) if b])


def main(cfg: C.Config, text: str, k: int = 8, live: bool = False, history: bool = False,
         as_of: Optional[date] = None, as_json: bool = False) -> int:
    where = {'live'} if live else {'history', 'ledger'} if history else None
    hits = search(cfg, text, k=k, where=where, as_of=as_of)
    if as_json:
        print(json.dumps(hits, ensure_ascii=False, indent=1))
        return 0 if hits else 1
    if not hits:
        print(f'nothing found, current or closed. Say so; if a connected source can answer, check '
              f'there and record what you find with `{V.CMD} add`.')
        return 1
    for h in hits:
        print(f"[{label(h)}] {h['path']}:{h['line']}  {h['title'][:90]}")
        print(f"    {h['snippet'][:220]}")
    return 0
