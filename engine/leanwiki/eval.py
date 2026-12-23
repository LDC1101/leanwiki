"""The benchmark: a fixed set of questions with known answers, asked again after every change.

    lw.py eval check                       the question file parses; ids, gold files and regexes hold
    lw.py eval run [--ref REF]             a fresh agent answers every question at a commit; graded
    lw.py eval run --retrieval-only        no agent: is a gold file among the search's first five hits
    lw.py eval grade RESULT                grade a stored run again against the current key
    lw.py eval compare BEFORE AFTER        the cases AFTER lost; exit 1 if it lost any

The questions live in eval/questions.yaml (prompt: `lw.py prompt questions`). A run is stored in
eval/results/<day>-<commit>.json with every answer, so a pattern fixed for precision can be
re-graded without asking again. Each run records the hash of the question file: `compare`
refuses two runs graded against different keys unless told, so a key changed to fit an answer
cannot pass as progress.

The answers come from a fresh headless session in a temporary worktree at the commit, with
read-only permissions: Read, Grep, Glob and the wiki's search.
"""

import hashlib
import json
import re
import shutil
import tempfile
import time
from datetime import date
from pathlib import Path
from typing import Optional

import yaml

from . import agents as A
from . import config as C
from . import prompts as P
from . import records as R
from . import search as S
from . import views as V

RESULTS = 'eval/results'
PLAIN = ('Answer this question about the project in this repository, from the repository only.\n\n{question}\n\n'
         'Answer in two or three sentences and name the file the answer comes from. If the repository does not say, '
         'answer "not in the repo".')
KINDS = ('fact', 'decision', 'learning', 'task', 'history')


def load_key(cfg: C.Config):
    """(cases, sha256 of the file, problems)."""
    path = cfg.path(C.EVAL)
    if not path.exists():
        return [], '', [f'{C.EVAL} does not exist; write it first (`{V.CMD} prompt questions`)']
    raw = path.read_bytes()
    try:
        data = yaml.safe_load(raw) or {}
    except yaml.YAMLError as e:
        return [], '', [f'{C.EVAL} is not valid YAML ({e})']
    cases, problems, seen = data.get('cases') or [], [], set()
    if not isinstance(cases, list) or not cases:
        problems.append(f'{C.EVAL} holds no `cases`')
        cases = []
    for i, c in enumerate(cases):
        where = f'case {i + 1}'
        if not isinstance(c, dict):
            problems.append(f'{where} is not a mapping')
            continue
        cid = c.get('id')
        where = f'case {cid or i + 1}'
        if not cid or not re.match(r'^[a-z0-9]+(-[a-z0-9]+)*$', str(cid)):
            problems.append(f'{where}: `id` must be kebab-case')
        elif cid in seen:
            problems.append(f'{where}: the id is used twice')
        seen.add(cid)
        if c.get('kind') not in KINDS:
            problems.append(f'{where}: `kind` must be one of {", ".join(KINDS)}')
        if not str(c.get('q') or '').strip():
            problems.append(f'{where}: no question `q`')
        if not c.get('expect'):
            problems.append(f'{where}: `expect` needs at least one regex')
        for key in ('expect', 'forbid'):
            for pat in c.get(key) or []:
                try:
                    re.compile(pat, re.I)
                except re.error as e:
                    problems.append(f'{where}: {key} {pat!r} is not a regex ({e})')
        for g in c.get('gold') or []:
            if not cfg.path(g).exists():
                problems.append(f'{where}: gold file {g} does not exist')
        quote = c.get('quote')
        if quote:
            for pat in c.get('expect') or []:
                try:
                    if not re.search(pat, quote, re.I):
                        problems.append(f'{where}: expect {pat!r} does not match its own quote')
                except re.error:
                    pass
    return cases, hashlib.sha256(raw).hexdigest()[:16], problems


def grade_one(case: dict, answer: str) -> dict:
    missed = [p for p in case.get('expect') or [] if not re.search(p, answer or '', re.I)]
    wrong = [p for p in case.get('forbid') or [] if re.search(p, answer or '', re.I)]
    return {'pass': not missed and not wrong, 'missed': missed, 'forbidden': wrong}


def retrieval(cfg: C.Config, case: dict, k: int = 5) -> Optional[bool]:
    gold = set(case.get('gold') or [])
    if not gold:
        return None
    hits = S.search(cfg, case['q'], k=k)
    return any(h['path'] in gold for h in hits)


def check(cfg: C.Config) -> int:
    cases, _, problems = load_key(cfg)
    for p in problems:
        print(f'✗ {p}')
    print(f'{C.EVAL}: {len(cases)} case(s), {len(problems)} problem(s)')
    return 1 if problems else 0


def _worktree(cfg: C.Config, ref: str):
    tmp = Path(tempfile.mkdtemp(prefix='leanwiki-eval-'))
    tree = tmp / 'tree'
    out = R.git(cfg.root, 'worktree', 'add', '--detach', str(tree), ref)
    if out.returncode != 0:
        shutil.rmtree(tmp, ignore_errors=True)
        raise ValueError(f'cannot check out {ref}: {out.stderr.decode().strip()}')
    return tmp, tree


def run(cfg: C.Config, ref: str = 'HEAD', retrieval_only: bool = False, only: Optional[list] = None) -> int:
    cases, key_hash, problems = load_key(cfg)
    if problems:
        for p in problems:
            print(f'✗ {p}')
        print('fix the question file first (lw.py eval check)')
        return 1
    if only:
        cases = [c for c in cases if c['id'] in only]
    sha = R.git(cfg.root, 'rev-parse', ref).stdout.decode().strip()
    if not sha:
        print(f'{ref} is not a commit')
        return 1
    tmp, tree = _worktree(cfg, sha)
    try:
        # A commit from before the setup has no LeanWiki: the same question, asked of the repo as it was.
        plain = not (tree / C.CONFIG_NAME).exists()
        tcfg = cfg if plain else C.load(tree)
        settings = A.settings(cfg, 'eval', A.READ_TOOLS + ['Bash(python3 .leanwiki/lw.py search:*)'])
        rows = []
        for c in cases:
            row = {'id': c['id'], 'kind': c['kind'], 'retrieved': None if plain else retrieval(tcfg, c)}
            if not retrieval_only:
                prompt = PLAIN.format(question=c['q']) if plain else P.render('answer', tcfg, question=c['q'])
                res = A.run(cfg, prompt, settings, cwd=tree, timeout=900, measure=True)
                row.update(answer=res['output'], seconds=res['seconds'], agent_code=res['code'],
                           **{k: res[k] for k in ('turns', 'cost_usd', 'tokens_in', 'tokens_out') if k in res},
                           **({'agent_error': res['error']} if res['code'] else {}))
                row.update(grade_one(c, res['output']))
            rows.append(row)
            mark = '' if retrieval_only else ('✓' if row['pass'] else '✗')
            print(f'{mark:1} {c["id"]:40} retrieval {"hit" if row["retrieved"] else "miss" if row["retrieved"] is False else "-"}')
    finally:
        R.git(cfg.root, 'worktree', 'remove', '--force', str(tree))
        shutil.rmtree(tmp, ignore_errors=True)
    result = {'commit': sha, 'day': R.today().isoformat(), 'key': key_hash, 'retrieval_only': retrieval_only,
              'plain': plain, 'cases': rows}
    path = cfg.path(RESULTS) / f'{R.today().isoformat()}-{sha[:8]}{"-retrieval" if retrieval_only else ""}.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
    print(summary(result) + f'\nstored: {path.relative_to(cfg.root)}')
    if not retrieval_only and any(r.get('agent_code') for r in rows):
        print('! the agent failed on some questions (see agent_error in the result); rerun before you trust the score')
    return 0


def summary(result: dict) -> str:
    rows = result['cases']
    hit = sum(1 for r in rows if r.get('retrieved'))
    out = f'{result["commit"][:8]}: retrieval {hit}/{sum(1 for r in rows if r.get("retrieved") is not None)}'
    if not result.get('retrieval_only'):
        out += f', answers {sum(1 for r in rows if r.get("pass"))}/{len(rows)}'
        cost = costs(result)
        if cost:
            out += (f'; per question: {cost["tokens_in"]:,.0f} tokens read, {cost["turns"]:.1f} turns, '
                    f'{cost["seconds"]:.0f} s, {cost["cost_usd"]:.3f} USD')
    return out


def costs(result: dict) -> dict:
    """The average cost of one question in a run, where the agent reported it."""
    rows = [r for r in result['cases'] if r.get('tokens_in') is not None and not r.get('agent_code')]
    if not rows:
        return {}
    avg = lambda k: sum(float(r.get(k) or 0) for r in rows) / len(rows)  # noqa: E731
    return {k: avg(k) for k in ('tokens_in', 'tokens_out', 'turns', 'seconds', 'cost_usd')}


def _load_result(cfg: C.Config, path: str) -> dict:
    p = Path(path)
    p = p if p.is_absolute() else cfg.root / p
    return json.loads(p.read_text(encoding='utf-8'))


def grade(cfg: C.Config, path: str) -> int:
    result = _load_result(cfg, path)
    cases, key_hash, problems = load_key(cfg)
    if problems:
        print('fix the question file first (lw.py eval check)')
        return 1
    by = {c['id']: c for c in cases}
    for row in result['cases']:
        if row['id'] in by and 'answer' in row:
            row.update(grade_one(by[row['id']], row['answer']))
    result['key'] = key_hash
    result['regraded'] = R.today().isoformat()
    p = Path(path) if Path(path).is_absolute() else cfg.root / path
    p.write_text(json.dumps(result, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
    print(summary(result) + ' (regraded against the current key)')
    return 0


def compare(cfg: C.Config, before: str, after: str, allow_changed_key: bool = False) -> int:
    a, b = _load_result(cfg, before), _load_result(cfg, after)
    if a.get('key') != b.get('key') and not allow_changed_key:
        print('the two runs were graded against different question files; regrade both '
              '(lw.py eval grade) or pass --allow-changed-key and say why in the commit')
        return 1
    field = 'retrieved' if a.get('retrieval_only') or b.get('retrieval_only') else 'pass'
    old = {r['id']: r.get(field) for r in a['cases']}
    lost = [r['id'] for r in b['cases'] if old.get(r['id']) and not r.get(field)]
    gained = [r['id'] for r in b['cases'] if old.get(r['id']) is False and r.get(field)]
    print(f'before: {summary(a)}\nafter:  {summary(b)}')
    ca, cb = costs(a), costs(b)
    if ca and cb:
        for k, label in (('tokens_in', 'tokens read'), ('turns', 'turns'), ('seconds', 'seconds'), ('cost_usd', 'cost')):
            if ca[k]:
                print(f'  {label:12} {ca[k]:>12,.2f} → {cb[k]:>12,.2f}  ({(cb[k] - ca[k]) / ca[k] * 100:+.0f} %)')
    for cid in lost:
        print(f'✗ lost: {cid}')
    for cid in gained:
        print(f'✓ gained: {cid}')
    return 1 if lost else 0
