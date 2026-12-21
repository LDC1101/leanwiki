#!/usr/bin/env python3
"""Rebuild examples/roastery/after/ from examples/roastery/before/ with the real engine.

    python3 examples/build.py              rebuild after/ and storage/, write RESULTS.md
    python3 examples/build.py --check      rebuild in a temporary folder only; exit 1 if anything fails

Every step is what a person and their agents would do, scripted so the example can be checked:
set up, measure, migrate the memory file, turn the to-do list into tasks, migrate the wholesale
document into a domain document, record the numbers, a decision and the current state, move the
heavy file to the storage folder, write the question set, and measure again. The classification
an agent would write is in roastery/classify.yaml.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
EXAMPLE = HERE / 'roastery'
LW_SRC = HERE.parent / 'engine' / 'lw.py'
DAY = '2026-12-21'

sys.path.insert(0, str(HERE.parent / 'engine'))
from leanwiki import scan as SC  # noqa: E402

ENV = {k: v for k, v in os.environ.items() if not k.startswith(('GIT_', 'LEANWIKI_'))}
ENV.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1', LEANWIKI_TODAY=DAY,
           GIT_AUTHOR_NAME='Hillside Roasters', GIT_AUTHOR_EMAIL='team@hillside.example',
           GIT_COMMITTER_NAME='Hillside Roasters', GIT_COMMITTER_EMAIL='team@hillside.example',
           GIT_AUTHOR_DATE=f'{DAY}T10:00:00+01:00', GIT_COMMITTER_DATE=f'{DAY}T10:00:00+01:00')


class Failed(Exception):
    pass


def sh(repo: Path, *args, actor: str = 'person:ab', ok=(0,)) -> str:
    out = subprocess.run(list(args), cwd=repo, capture_output=True, text=True, env=dict(ENV, LEANWIKI_ACTOR=actor))
    if out.returncode not in ok:
        raise Failed(f'{" ".join(args[:6])}… exit {out.returncode}\n{out.stdout}{out.stderr}')
    return out.stdout


def lw(repo: Path, *args, **kw) -> str:
    return sh(repo, sys.executable, '.leanwiki/lw.py', *args, **kw)


def commit(repo: Path, message: str):
    sh(repo, 'git', 'add', '-A')
    sh(repo, 'git', 'commit', '-q', '-m', message)


def startup_kb(repo: Path) -> float:
    return sum((repo / f).stat().st_size for f in SC.loaded(repo) if (repo / f).is_file()) / 1024


def startup_files(repo: Path) -> list:
    return [(f, round((repo / f).stat().st_size / 1024, 1)) for f in SC.loaded(repo) if (repo / f).is_file()]


def migrate(repo: Path, rel: str, spec: list):
    lw(repo, 'migrate', 'skeleton', rel)
    overlay = repo / '.leanwiki' / 'migrations' / (rel.replace('/', '-').replace('.', '-').lower() + '.yaml')
    data = yaml.safe_load(overlay.read_text())
    for u in data['units']:
        match = [s for s in spec if u['text'].startswith(s['starts'])]
        if len(match) != 1:
            raise Failed(f'{rel}:{u["line"]}: {len(match)} classification(s) for "{u["text"][:50]}"')
        u.update({k: v for k, v in match[0].items() if k != 'starts'})
    overlay.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True))
    report = lw(repo, 'migrate', 'check', rel)
    lw(repo, 'migrate', 'apply', rel, actor='migration')
    commit(repo, f'Migrate {rel} into records')
    return report.strip().splitlines()[-1]


def build(out_dir: Path) -> dict:
    tmp = Path(tempfile.mkdtemp(prefix='leanwiki-example-'))
    repo, storage = tmp / 'hillside', tmp / 'storage'
    shutil.copytree(EXAMPLE / 'before', repo)
    sh(repo, 'git', 'init', '-q', '-b', 'main')
    commit(repo, 'Hillside Roasters before LeanWiki')
    before = {'startup_kb': round(startup_kb(repo), 1), 'files': startup_files(repo), 'scan': sh(repo, sys.executable, str(LW_SRC), 'scan')}

    # 1. Set up (the engine copies the repo aside first).
    sh(repo, sys.executable, str(LW_SRC), 'init', '.', '--name', 'Hillside Roasters', '--domains', 'sales,roastery,shop',
       '--owners', 'ab,cd,ef', '--storage', '../storage')
    claude = repo / 'CLAUDE.md'
    text = claude.read_text()
    text = text.replace('Read MEMORY.md and the wholesale doc before you do anything.\n\n@MEMORY.md\n@docs/wholesale.md\n\n', '')
    claude.write_text(text)
    commit(repo, 'Set up LeanWiki; CLAUDE.md loads the generated index instead of the memory file')
    spec = yaml.safe_load((EXAMPLE / 'classify.yaml').read_text())

    # 2. The memory file every session loaded.
    reports = {'MEMORY.md': migrate(repo, 'MEMORY.md', spec['MEMORY.md'])}

    # 3. The to-do list becomes tasks, then the list itself is migrated (every line names its task).
    lw(repo, 'task', 'add', '--title', 'Move to the new carrier', '--owner', 'cd', '--done-when', 'said: CD')
    lw(repo, 'task', 'close', 'move-to-the-new-carrier', '--evidence', 'TODO.md', '--why', 'done 2026-09-12')
    lw(repo, 'task', 'add', '--title', 'Publish the 2027 wholesale price list', '--owner', 'ab',
       '--done-when', 'file: docs/prices-2027.md', '--due', '2027-01-15', '--rank', '1')
    lw(repo, 'task', 'add', '--title', 'Find a third importer for washed Central American coffees', '--owner', 'cd',
       '--done-when', 'said: CD')
    lw(repo, 'task', 'add', '--title', 'Get the roaster serviced before the Christmas peak', '--owner', 'cd',
       '--done-when', 'said: CD', '--due', '2026-11-30', '--rank', '2')
    commit(repo, 'The to-do list as tasks')
    reports['TODO.md'] = migrate(repo, 'TODO.md', spec['TODO.md'])

    # 4. A decision for the open question, then the wholesale document becomes the sales document.
    lw(repo, 'decide', 'add', '--title', 'Wholesale prices for large office orders', '--owner', 'ab', '--body',
       'Should offices get wholesale prices if they order more than 10 kg a month? Open since the wholesale doc asked it.')
    commit(repo, 'The open question as a proposed decision')
    reports['docs/wholesale.md'] = migrate(repo, 'docs/wholesale.md', spec['docs/wholesale.md'])
    cfg = repo / 'leanwiki.yaml'
    cfg.write_text(cfg.read_text().replace('- id: sales\n  title: Sales\n', '- id: sales\n  title: Sales\n  doc: docs/wholesale.md\n'))
    lw(repo, 'generate', '--quiet')
    commit(repo, 'docs/wholesale.md carries the generated block of the sales records')

    # 5. Numbers, state, the decision that is already made, the heavy file.
    lw(repo, 'fact', 'set', 'pricing.house-blend-wholesale', '23', '--unit', 'EUR/kg', '--ttl', '90',
       '--as-of', '2026-10-01', '--source', 'said: AB, 2026-10-01', '--label', 'House blend, wholesale')
    lw(repo, 'fact', 'set', 'stock.green-kg', '640', '--unit', 'kg', '--ttl', '14', '--source', 'said: CD, 2026-12-21',
       '--label', 'Green coffee in stock')
    lw(repo, 'add', '--title', 'CD is on holiday until 7 January', '--domain', 'roastery', '--scope', 'state',
       '--source', 'said: CD, 2026-12-21', '--new', '--body', 'No roasting until then; the last roast day is 23 December.')
    storage.mkdir()
    shutil.move(str(repo / 'assets' / 'price-sheet.xlsx'), storage / 'price-sheet.xlsx')
    (repo / 'assets').rmdir()
    lw(repo, 'add', '--title', 'The wholesale price sheet lives in the storage folder', '--domain', 'sales',
       '--scope', 'reference', '--source', 'storage: price-sheet.xlsx', '--new',
       '--body', 'The spreadsheet behind the wholesale prices: `storage:price-sheet.xlsx`. Open it only to change prices.')
    commit(repo, 'Numbers, current state, and the price sheet moved to storage')

    # 6. The question set, checked against the wiki, and the search measured on it.
    (repo / 'eval').mkdir()
    shutil.copyfile(EXAMPLE / 'questions.yaml', repo / 'eval' / 'questions.yaml')
    lw(repo, 'eval', 'check')
    commit(repo, 'The question set')
    lw(repo, 'eval', 'run', '--retrieval-only')
    commit(repo, 'Retrieval measured')
    lw(repo, 'check')

    sys.path.insert(0, str(repo / '.leanwiki'))
    records = [p for p in (repo / 'knowledge').rglob('*.md') if p.parent.name != 'knowledge']
    closed = [p for p in records if p.parent.name == 'closed']
    result_file = sorted((repo / 'eval' / 'results').glob('*.json'))[-1]
    result = json.loads(result_file.read_text())
    after = {'startup_kb': round(startup_kb(repo), 1), 'files': startup_files(repo), 'records': len(records), 'closed': len(closed),
             'retrieval': f'{sum(1 for c in result["cases"] if c["retrieved"])}/{len(result["cases"])}',
             'status': lw(repo, 'status'), 'migrations': reports,
             'tasks': len(list((repo / 'tasks').rglob('*.md'))) - 1, 'commits': sh(repo, 'git', 'log', '--format=%s').splitlines()}

    if out_dir is not None:
        target = out_dir / 'after'
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(repo, target, ignore=shutil.ignore_patterns('.git', '.leanwiki', '__pycache__'))
        shutil.copytree(repo / '.leanwiki' / 'migrations', target / '.leanwiki' / 'migrations')
        if (out_dir / 'storage').exists():
            shutil.rmtree(out_dir / 'storage')
        shutil.copytree(storage, out_dir / 'storage')
        (out_dir / 'RESULTS.md').write_text(results(before, after))
    shutil.rmtree(tmp, ignore_errors=True)
    return {'before': before, 'after': after}


def results(before: dict, after: dict) -> str:
    log = '\n'.join(f'{n + 1}. {s}' for n, s in enumerate(reversed(after['commits'])))
    migrations = '\n'.join(f'- `{f}`: {r}' for f, r in after['migrations'].items())
    b, a = before['files'], after['files']
    rows = '\n'.join(f'| {"`" + b[i][0] + "`" if i < len(b) else ""} | {b[i][1] if i < len(b) else ""} '
                     f'| {"`" + a[i][0] + "`" if i < len(a) else ""} | {a[i][1] if i < len(a) else ""} |'
                     for i in range(max(len(b), len(a))))
    rows += f'\n| **total** | **{before["startup_kb"]}** | **total** | **{after["startup_kb"]}** |'
    return f"""# Hillside Roasters: before and after

Generated by `python3 examples/build.py` with the real engine. Do not edit; rebuild.

| | Before | After |
|---|---|---|
| Loaded at every session start | {before['startup_kb']} KB (CLAUDE.md with the memory file and the wholesale doc) | {after['startup_kb']} KB (CLAUDE.md, the generated index, the state page) |
| Records | 0 | {after['records']}, of which {after['closed']} closed and searchable |
| Tasks | a to-do list | {after['tasks']} task files with what closes each |
| Search finds the answer's file in its first five hits | | {after['retrieval']} questions |

What every session loads at its start:

| Before | KB | After | KB |
|---|---|---|---|
{rows}

At this size the after side is larger: the LeanWiki block in `CLAUDE.md` and the headers of the two generated files are a fixed cost, and the state page now carries what no session saw before (the ranked tasks, the numbers, the decision waiting for a person). What left the start-up load: the two outdated claims (shipping on Tuesdays, 21 EUR per kg), now closed and still found by the search, and the wholesale document, now a domain document opened when a task touches sales. The fixed cost stays the same while a wiki grows and the generated files keep to their budgets; in the repo this method comes from, the start-up load fell from 145 KB to 59.5 KB.

The migrations, each proved before it was applied:

{migrations}

The commits, in order:

{log}

`lw.py status` at the end:

```
{after['status'].rstrip()}
```
"""


def main() -> int:
    check_only = '--check' in sys.argv
    try:
        out = build(None if check_only else EXAMPLE)
    except Failed as e:
        print(f'example build failed: {e}')
        return 1
    print(f'example built: {out["before"]["startup_kb"]} KB → {out["after"]["startup_kb"]} KB at session start, '
          f'{out["after"]["records"]} records ({out["after"]["closed"]} closed), retrieval {out["after"]["retrieval"]}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
