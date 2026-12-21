"""What a session sees first, and what `status` reports.

    lw.py brief      the session-start block (the SessionStart hook prints it)
    lw.py status     the wiki's health: records, load, exits, and whether the cleanup removes anything

The brief stays short, because every session pays for it: what a cleanup left for this session,
the records past their check-by day (not to be trusted until confirmed), and the load against its
budget when it is over.
"""

from collections import Counter

from . import check as K
from . import config as C
from . import records as R
from . import upkeep as U
from . import views as V

SHOW = 10


def hooks_installed(cfg: C.Config) -> bool:
    out = R.git(cfg.root, 'config', '--get', 'core.hooksPath')
    return out.stdout.decode().strip() == f'{C.ENGINE_DIR}/githooks'


def brief(cfg: C.Config) -> int:
    records, problems = R.load(cfg.root)
    out = []
    if not hooks_installed(cfg):
        out.append(f'! The git hooks are not installed in this clone, so neither the gate nor the upkeep runs. '
                   f'Install them: {V.CMD} init --hooks')
    pending = U.notes(cfg)
    if pending:
        out.append('LEFT FOR THIS SESSION (a cleanup was not certain; finish it):')
        for key, it in sorted(pending.items(), key=lambda kv: kv[1].get('since', '')):
            out.append(f'· {it.get("reason", key)} (since {it.get("since", "?")})')
            if it.get('fix'):
                out.append(f'  → {it["fix"]}')
    if problems:
        out.append(f'! {len(problems)} record file(s) do not parse: {problems[0]}')
    late = R.expired(records)
    if late:
        out.append(f'DO NOT TRUST until confirmed ({len(late)} past their check-by day; `{V.CMD} confirm <id>` '
                   f'if it still holds, `supersede` if it changed):')
        out += [f'· {r.id} ({days} day(s) over): {r.title}' for r, days in late[:SHOW]]
        if len(late) > SHOW:
            out.append(f'· … and {len(late) - SHOW} more: {V.CMD} status')
    rows = K.startup_load(cfg)
    total, cap = sum(kb for _, kb, _ in rows), cfg.budget('startup_total')
    if cap and total > cap:
        out.append(f'! A session loads {total:.1f} KB at its start, over its {cap:g} KB budget.')
    if out:
        print('=== LeanWiki ===')
        print('\n'.join(out))
    return 0


def status(cfg: C.Config) -> int:
    records, problems = R.load(cfg.root)
    current = [r for r in records if r.status == 'current']
    closed = [r for r in records if r.status != 'current']
    print(f'{cfg.name}: {len(current)} current record(s), {len(closed)} closed and searchable')
    by = Counter(r.domain for r in current)
    for d in cfg.domain_ids:
        if by.get(d):
            print(f'  {d:14} {by[d]:4} current')
    scopes = Counter(r.scope for r in current)
    print('  by scope: ' + ', '.join(f'{s} {scopes[s]}' for s in ('core', 'domain', 'reference', 'state') if scopes[s]))
    if problems:
        print(f'! {len(problems)} record file(s) do not parse')

    rows = K.startup_load(cfg, records)
    total, cap = sum(kb for _, kb, _ in rows), cfg.budget('startup_total')
    print(f'\nLoaded at session start: {total:.1f} KB' + (f' of {cap:g} KB' if cap else ''))
    for rel, kb, limit in rows:
        print(f'  {rel:28} {kb:6.1f} KB' + (f' (limit {limit:g})' if limit else ''))

    late = R.expired(records)
    due = U.state_due(records)
    print(f'\nExits: {len(late)} record(s) past their check-by day, {len(due)} state record(s) due to retire')

    history = U.runs(cfg)
    if history:
        removed = sum(len(x.get('retired') or []) for x in history)
        refused = sum(1 for x in history if x.get('refused'))
        print(f'Upkeep, last {len(history)} run(s): retired {removed} record(s), '
              f'{sum(1 for x in history if x.get("committed"))} commit(s)'
              + (f', {refused} refused' if refused else ''))
        if removed == 0 and len(history) >= 10 and len(late) + len(due) > 0:
            print('! The upkeep ran without removing anything while records are overdue: check its rules.')
    else:
        print('Upkeep: no run recorded in this clone yet')
    pending = U.notes(cfg)
    if pending:
        print(f'Left for a session: {len(pending)} note(s) ({V.CMD} brief)')
    print(f'Git hooks in this clone: {"installed" if hooks_installed(cfg) else f"missing ({V.CMD} init --hooks)"}')
    return 0
