"""The weekly review: scripts find, one agent proposes, a second checks, a script applies.

    lw.py review init [--day D]       find this week's candidates; write reviews/<day>.yaml
    lw.py review fp ID …              the fingerprint of a record or task (what a proposal is checked against)
    lw.py review check DAY            the review file is well formed and every fingerprint is current
    lw.py review apply DAY            apply every proposal the reviewer kept; flags become tasks ranked 1
    lw.py review run                  all of it as one job: init, curator, reviewer, apply, commit

What is applied: only proposals with `review.verdict` keep or revise, and only while each record's
fingerprint still matches (a record changed since the proposal was made is skipped). Nothing is
deleted: a merge or supersede closes the old records into the box, a retire moves one there.
Numbers are never retired here: a stale one is asked of its owner in one question task.
"""

import hashlib
import json
from datetime import date
from pathlib import Path
from typing import Optional

import yaml

from . import agents as A
from . import config as C
from . import facts as F
from . import prompts as P
from . import records as R
from . import tasks as T
from . import views as V
from . import write as W

ACTIONS = {'learning': ('confirm', 'supersede', 'merge', 'retire', 'rescope'), 'task': ('close', 'note')}
VERDICTS = ('keep', 'revise', 'drop')
DUPLICATE_AT = 0.45     # lexical similarity; the curator decides, so a candidate may be loose
CONFLICT_AT = 0.25


def path(cfg: C.Config, day: str) -> Path:
    return cfg.path(f'{C.REVIEWS}/{day}.yaml')


def fingerprint(file: Path) -> str:
    return hashlib.sha256(file.read_bytes()).hexdigest()[:12]


def _items(cfg: C.Config) -> dict:
    records, _ = R.load(cfg.root)
    tasks, _ = T.load(cfg.root)
    return {**{r.id: r for r in records}, **{t.id: t for t in tasks}}


def fps(cfg: C.Config, ids: list) -> dict:
    items = _items(cfg)
    return {i: fingerprint(items[i].path) for i in ids if i in items}


def candidates(cfg: C.Config) -> dict:
    records, _ = R.load(cfg.root)
    current = [r for r in records if r.status == 'current']
    tasks, _ = T.load(cfg.root)
    out = {'duplicates': [], 'figure_conflicts': [], 'same_subject': [], 'expired': [], 'source_changed': [], 'overdue_tasks': [],
           'idle_ranked_tasks': [], 'stale_numbers': []}
    seen = set()
    for r in current:
        for score, o in R.similar([x for x in current if x.id != r.id], f'{r.title} {r.body}', k=3):
            pair = tuple(sorted((r.id, o.id)))
            if pair in seen:
                continue
            figs_r, figs_o = R._figures(f'{r.title} {r.body}'), R._figures(f'{o.title} {o.body}')
            if score >= DUPLICATE_AT:
                seen.add(pair)
                out['duplicates'].append({'records': list(pair), 'score': score})
            elif score >= CONFLICT_AT and figs_r and figs_o and figs_r != figs_o:
                seen.add(pair)
                out['figure_conflicts'].append({'records': list(pair), 'score': score,
                                                'figures': {r.id: sorted(figs_r), o.id: sorted(figs_o)}})
    for i, r in enumerate(current):
        for o in current[i + 1:]:
            pair = tuple(sorted((r.id, o.id)))
            if pair not in seen and R.same_subject(r.title, o.title, loose=True):
                seen.add(pair)
                out['same_subject'].append({'records': list(pair), 'titles': [r.title, o.title]})
    out['expired'] = [{'records': [r.id], 'days_over': d} for r, d in R.expired(records) if r.scope != 'state']
    for r in current:
        conf = r.day('last_confirmed')
        for src in R.source_paths(r):
            day = R.git(cfg.root, 'log', '-1', '--format=%cs', '--', src).stdout.decode().strip()
            if day and conf and date.fromisoformat(day) > conf:
                out['source_changed'].append({'records': [r.id], 'source': src, 'changed': day})
    out['overdue_tasks'] = [{'records': [t.id], 'due': t.meta.get('due')} for t in T.overdue(tasks)]
    warn, _ = T.stale_ranks(tasks)
    out['idle_ranked_tasks'] = [{'records': [t.id], 'idle_days': d} for t, d in warn]
    facts, _ = F.load(cfg.root)
    out['stale_numbers'] = [{'key': k, 'days_over': d, 'value': (facts or {})[k].get('value')}
                            for k, d in F.stale(facts or {})]
    declined = declined_before(cfg)
    for name, group in out.items():
        for c in group:
            if 'records' in c:
                c['fingerprints'] = fps(cfg, c['records'])
        out[name] = [c for c in group if 'records' not in c
                     or json.dumps(c['fingerprints'], sort_keys=True) not in declined]
    return out


def declined_before(cfg: C.Config) -> set:
    """The fingerprints of every candidate an earlier review declined: it is not offered again
    until one of its records changes."""
    out = set()
    for p in sorted(cfg.path(C.REVIEWS).glob('*.yaml')) if cfg.path(C.REVIEWS).exists() else []:
        try:
            data = yaml.safe_load(p.read_text(encoding='utf-8')) or {}
        except yaml.YAMLError:
            continue
        for d in data.get('declined') or []:
            if isinstance(d, dict) and isinstance(d.get('fingerprints'), dict):
                out.add(json.dumps(d['fingerprints'], sort_keys=True))
    return out


def init(cfg: C.Config, day: Optional[str] = None) -> str:
    day = day or R.today().isoformat()
    p = path(cfg, day)
    if p.exists():
        print(f'{p.relative_to(cfg.root)} exists; it is this week\'s review')
        return day
    data = {'day': day, 'candidates': candidates(cfg), 'proposals': [], 'declined': [], 'flags': [], 'summary': ''}
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=120), encoding='utf-8')
    n = sum(len(v) for v in data['candidates'].values())
    print(f'{p.relative_to(cfg.root)}: {n} candidate(s)')
    return day


def load(cfg: C.Config, day: str) -> dict:
    p = path(cfg, day)
    if not p.exists():
        raise W.Refused(f'no review {p.relative_to(cfg.root)}; run `lw.py review init`')
    data = yaml.safe_load(p.read_text(encoding='utf-8')) or {}
    return R._jsonable(data)


def problems(cfg: C.Config, data: dict) -> list:
    out = []
    items = _items(cfg)
    ids = set()
    for i, prop in enumerate(data.get('proposals') or []):
        pid = prop.get('id') or f'#{i + 1}'
        if pid in ids:
            out.append(f'{pid}: the id is used twice')
        ids.add(pid)
        kind, action = prop.get('kind'), prop.get('action')
        if action not in ACTIONS.get(kind, ()):
            out.append(f'{pid}: action "{action}" is not one of {ACTIONS.get(kind) or "the kinds learning, task"}')
            continue
        recs = prop.get('records') or []
        if not recs:
            out.append(f'{pid}: names no records')
        for rid in recs:
            if rid not in items:
                out.append(f'{pid}: "{rid}" is not a record or a task')
            elif (prop.get('fingerprints') or {}).get(rid) != fingerprint(items[rid].path):
                out.append(f'{pid}: the fingerprint of {rid} does not match (it changed since the proposal); '
                           f'`lw.py review fp {rid}`')
        if not prop.get('evidence'):
            out.append(f'{pid}: no evidence')
        if action in ('supersede', 'merge'):
            new = prop.get('new') or {}
            if not new.get('title') or not new.get('body'):
                out.append(f'{pid}: {action} needs new.title and new.body')
        if action == 'merge' and len(recs) < 2:
            out.append(f'{pid}: a merge names two or more records')
        if action == 'rescope' and prop.get('scope') not in ('core', 'domain', 'reference', 'state'):
            out.append(f'{pid}: rescope needs scope')
        if action == 'close' and prop.get('status') not in ('done', 'dropped'):
            out.append(f'{pid}: close needs status done or dropped')
        if action == 'note' and not prop.get('text'):
            out.append(f'{pid}: note needs text')
        verdict = (prop.get('review') or {}).get('verdict')
        if verdict is not None and verdict not in VERDICTS:
            out.append(f'{pid}: review.verdict must be keep, revise or drop')
    for i, f in enumerate(data.get('flags') or []):
        fid = f.get('id') or f'flag #{i + 1}'
        if not f.get('question') or not f.get('owner'):
            out.append(f'{fid}: a flag needs a question and an owner')
        elif cfg.owners and str(f['owner']).lower() not in cfg.owners:
            out.append(f'{fid}: owner "{f["owner"]}" is not one of {", ".join(cfg.owners)}')
    return out


def check(cfg: C.Config, day: str) -> int:
    found = problems(cfg, load(cfg, day))
    for p in found:
        print(f'✗ {p}')
    print('ok' if not found else f'{len(found)} problem(s)')
    return 1 if found else 0


def _apply_one(cfg: C.Config, prop: dict) -> int:
    recs, ev, new = prop['records'], list(prop.get('evidence') or []), prop.get('new') or {}
    note = f'weekly review {prop.get("id")}: {prop.get("why", "")}'[:500]
    extra = {k: new.get(k) for k in ('scope', 'authority', 'governs', 'review_after_days') if new.get(k)}
    if prop['kind'] == 'task':
        if prop['action'] == 'close':
            return T.close(cfg, recs[0], ev, dropped=prop['status'] == 'dropped', why=prop.get('why', ''))
        return T.note(cfg, recs[0], prop['text'])
    a = prop['action']
    if a == 'confirm':
        return W.confirm(cfg, recs, ev)
    if a == 'retire':
        return W.retire(cfg, recs[0], prop.get('why') or 'weekly review', ev)
    if a == 'rescope':
        return W.rescope(cfg, recs[0], prop['scope'], prop.get('why') or 'weekly review', ev)
    fields = dict(domains=new.get('domains') or [], source=ev, scope=extra.get('scope'),
                  authority=extra.get('authority'), governs=extra.get('governs'),
                  review_after_days=extra.get('review_after_days'), first_seen=None, rid=new.get('id'))
    if a == 'supersede':
        return W.supersede(cfg, recs[0], title=new['title'], body=new['body'], note=note, **fields)
    return W.merge(cfg, recs, title=new['title'], body=new['body'], note=note, **fields)


def apply(cfg: C.Config, day: str) -> int:
    data = load(cfg, day)
    applied, skipped, flags = 0, 0, 0
    for prop in data.get('proposals') or []:
        verdict = (prop.get('review') or {}).get('verdict')
        if verdict not in ('keep', 'revise'):
            prop['outcome'] = 'not applied: ' + ('dropped by the reviewer' if verdict == 'drop' else 'not reviewed')
            continue
        own = problems(cfg, {'proposals': [prop]})
        if own:
            prop['outcome'] = 'skipped: ' + own[0]
            skipped += 1
            continue
        try:
            code = _apply_one(cfg, prop)
        except W.Refused as e:
            code, prop['outcome'] = 1, f'refused: {e}'
        if code == 0:
            prop['outcome'] = 'applied'
            applied += 1
        else:
            prop.setdefault('outcome', 'refused by the write path')
            skipped += 1
    failed = 0
    for f in data.get('flags') or []:
        if f.get('task') and not str(f['task']).startswith('not created'):
            continue
        tid = f'decide-{W.slug(f["question"])[:60]}'.strip('-')
        title = short(f['question'])
        try:
            T.add(cfg, title, str(f['owner']).lower(), [f'said: {str(f["owner"]).upper()}'], rank=1,
                  body=f'{f["question"]}\n\n{f.get("why", "")}\n\nSources: {", ".join(f.get("sources") or [])}', tid=tid)
            f['task'] = tid
            flags += 1
        except W.Refused as e:
            f['task'] = f'not created: {e}'
            failed += 1
            print(f'! flag {f.get("id")} could not become a task ({e}); it stays in the review file')
    data['applied'] = {'applied': applied, 'skipped': skipped, 'flags': flags, **({'flags_failed': failed} if failed else {})}
    path(cfg, day).write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=120), encoding='utf-8')
    print(f'review {day}: {applied} applied, {skipped} skipped, {flags} flag(s) as tasks'
          + (f', {failed} flag(s) NOT turned into tasks' if failed else ''))
    return 0


def short(question: str, limit: int = 120) -> str:
    """A task title from a flag's question: the question itself when it fits, else cut at a word."""
    q = ' '.join(str(question).split())
    if len(q) <= limit:
        return q
    return q[:limit - 1].rsplit(' ', 1)[0].rstrip(',;:') + '…'


def ask_numbers(cfg: C.Config) -> Optional[str]:
    """One question task for the numbers past their check that no open task names yet."""
    facts, _ = F.load(cfg.root)
    tasks, _ = T.load(cfg.root)
    asked = ' '.join(t.body for t in tasks if t.status in T.OPEN)
    keys = [k for k, _ in F.stale(facts or {}) if f'`{k}`' not in asked]
    if not keys or not cfg.owners:
        return None
    owner = cfg.owners[0]
    lines = '\n'.join(f'- `{k}` = {facts[k].get("value")} (as of {facts[k].get("as_of")})' for k in keys)
    body = (f'These numbers are past their check. For each, one of five answers:\n\n{lines}\n\n'
            f'1. Still right: `lw.py fact set <key> <same value> --source "said: <who>, <date>"`.\n'
            f'2. Wrong: set the right value with the source that says so.\n'
            f'3. Two values that both hold: one key per scenario, then `lw.py fact retire <key> --why split --by …`.\n'
            f'4. Meaningless now: `lw.py fact retire <key> --why obsolete --source "said: <who>, <date>"`.\n'
            f'5. Unclear: leave it, and say what would settle it.\n\nNo number is removed because it is old.')
    tid = f'check-the-numbers-{R.today().isoformat()}'
    T.add(cfg, f'Check {len(keys)} number(s) nobody updated', owner, [f'said: {owner.upper()}'], rank=1, body=body, tid=tid)
    return tid


def run(cfg: C.Config) -> int:
    """The weekly job. Each agent works with an allowlist: read, its review file, the named commands."""
    day = init(cfg)
    rel = f'{C.REVIEWS}/{day}.yaml'
    allow = A.READ_TOOLS + ['Bash(python3 .leanwiki/lw.py similar:*)', 'Bash(python3 .leanwiki/lw.py search:*)',
                            'Bash(python3 .leanwiki/lw.py review fp:*)', 'Bash(python3 .leanwiki/lw.py review check:*)',
                            'Bash(git log:*)', 'Bash(git show:*)']
    settings = A.settings(cfg, 'review', allow, edit=[rel])
    for step in ('curator', 'reviewer'):
        res = A.run(cfg, P.render(step, cfg, day=day, review=rel), settings)
        if res['code'] != 0:
            print(f'review: the {step} failed (exit {res["code"]}): {res["error"][-300:]}')
            return 1
        if check(cfg, day) != 0:
            print(f'review: the {step} left the review file malformed')
            return 1
    apply(cfg, day)
    asked = ask_numbers(cfg)
    data = load(cfg, day)
    counts = data.get('applied') or {}
    paths = [p for p in (C.REVIEWS, C.KNOWLEDGE, C.TASKS, C.STATE) if cfg.path(p).exists()]
    R.git(cfg.root, 'add', '-A', '--', *paths)
    message = (f'Weekly review {day}: {counts.get("applied", 0)} applied, {counts.get("skipped", 0)} skipped, '
               f'{counts.get("flags", 0)} flag(s)' + (f', {counts["flags_failed"]} flag(s) left in the review file'
                                                    if counts.get('flags_failed') else '')
               + (', numbers asked' if asked else ''))
    done = R.git(cfg.root, 'commit', '-q', '-m', message)
    if done.returncode != 0:
        print('review: the commit was refused:\n' + (done.stdout + done.stderr).decode('utf-8', 'replace')[-800:])
        return 1
    print(message)
    return 0
