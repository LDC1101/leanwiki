"""Facts: every number that changes, held once in facts.yaml, and never removed without a replacement.

    lw.py fact set KEY VALUE --source S [--unit U] [--ttl DAYS] [--as-of D] [--label L]
    lw.py fact retire KEY --why replaced|split|obsolete [--by KEY …] --reason R --source S
    lw.py fact verify                    run each fact's `verify` command and record what it says
    lw.py fact list

A number is shown on the state page and named, past its `ttl_days`, at session start as not to be
trusted. The owners' rule, enforced by the gate: a number goes only with a replacement from a
source. A key that leaves facts.yaml needs an entry in facts-retired.yaml: `replaced` (the key that
carries it now), `split` (two keys for two scenarios) or `obsolete` (only on an owner's `said:`).
A number nobody updates becomes a question to an owner (the weekly review asks it); it is never
removed because it is old.
"""

import re
import subprocess
from datetime import date, timedelta
from pathlib import Path
from typing import Optional

import yaml

from . import config as C
from . import ledger as L
from . import records as R
from . import schema as S
from . import write as W

KEY = re.compile(r'^[a-z0-9]+([._-][a-z0-9]+)*$')
WHY = ('replaced', 'split', 'obsolete')


def _read(text: Optional[str], what: str):
    if text is None:
        return None, []
    try:
        data = yaml.safe_load(text) or {}
    except yaml.YAMLError as e:
        return None, [f'{what} is not valid YAML ({e})']
    if not isinstance(data, dict):
        return None, [f'{what} must map keys to facts']
    return R._jsonable(data), []


def load(root: Path):
    path = Path(root) / C.FACTS
    return _read(path.read_text(encoding='utf-8') if path.exists() else None, C.FACTS)


def retired(root: Path):
    path = Path(root) / C.FACTS_RETIRED
    data, problems = _read(path.read_text(encoding='utf-8') if path.exists() else None, C.FACTS_RETIRED)
    return (data or {}).get('retired') or [], problems


def staged(cfg: C.Config, rel: str) -> Optional[str]:
    out = R.git(cfg.root, 'show', f':{rel}')
    return out.stdout.decode('utf-8', 'replace') if out.returncode == 0 else None


def committed(cfg: C.Config, rel: str) -> Optional[str]:
    out = R.git(cfg.root, 'show', f'HEAD:{rel}')
    return out.stdout.decode('utf-8', 'replace') if out.returncode == 0 else None


def check(cfg: C.Config, use_staged: bool = False) -> list:
    facts, findings = load(cfg.root)
    if use_staged:
        facts, findings = _read(staged(cfg, C.FACTS), C.FACTS)
    facts = facts or {}
    rule = S.load('fact')
    for key, f in facts.items():
        if not KEY.match(str(key)):
            findings.append(f'{C.FACTS}: key "{key}" must be lowercase words joined by dots, hyphens or underscores')
        if not isinstance(f, dict):
            findings.append(f'{C.FACTS}: {key} must be a mapping with value, as_of, ttl_days, source')
            continue
        findings += [f'{C.FACTS}: {key}: {e}' for e in S.validate(f, rule)]
    head, _ = _read(committed(cfg, C.FACTS), C.FACTS)
    gone = sorted(set(head or {}) - set(facts))
    if not gone:
        return findings
    entries, problems = retired(cfg.root)
    findings += problems
    by = {str(e.get('key')): e for e in entries if isinstance(e, dict)}
    for key in gone:
        e = by.get(key)
        if e is None:
            findings.append(f'{key} was removed from {C.FACTS} without a record: a number goes only with a replacement. '
                            f'Change its value instead, or retire it with `lw.py fact retire {key} --why replaced|split|obsolete`')
            continue
        missing = [k for k in ('why', 'last_value', 'retired_on', 'reason', 'source') if e.get(k) in (None, '')]
        if missing:
            findings.append(f'{C.FACTS_RETIRED}: {key} lacks {", ".join(missing)}')
        why, by_keys = e.get('why'), e.get('replaced_by')
        by_keys = [by_keys] if isinstance(by_keys, str) else list(by_keys or [])
        if why not in WHY:
            findings.append(f'{C.FACTS_RETIRED}: {key}: why must be replaced, split or obsolete')
        elif why == 'replaced' and (len(by_keys) != 1 or by_keys[0] not in facts):
            findings.append(f'{C.FACTS_RETIRED}: {key} is replaced, so replaced_by names the one current key that carries it')
        elif why == 'split' and (len(by_keys) < 2 or any(k not in facts for k in by_keys)):
            findings.append(f'{C.FACTS_RETIRED}: {key} is split, so replaced_by lists two or more current keys')
        elif why == 'obsolete' and not str(e.get('source', '')).startswith('said:'):
            findings.append(f'{C.FACTS_RETIRED}: {key} is obsolete only on an owner\'s word: source "said: <who>, <date>"')
    return findings


def stale(facts: dict, on: Optional[date] = None) -> list:
    """(key, days over) for facts past their ttl, most overdue first."""
    on = on or R.today()
    out = []
    for key, f in (facts or {}).items():
        try:
            due = date.fromisoformat(str(f.get('as_of'))) + timedelta(days=int(f.get('ttl_days')))
        except (TypeError, ValueError):
            continue
        if on > due:
            out.append((key, (on - due).days))
    return sorted(out, key=lambda x: -x[1])


def _save(cfg: C.Config, facts: dict, events: list, retired_entries: Optional[list] = None) -> None:
    with W.lock(cfg):
        cfg.path(C.FACTS).write_text('# Every number that changes, once. Written by `lw.py fact`; read by the state page.\n'
                                     + yaml.safe_dump(facts, sort_keys=True, allow_unicode=True), encoding='utf-8')
        if retired_entries is not None:
            cfg.path(C.FACTS_RETIRED).write_text(
                '# Numbers that left facts.yaml, and why. The gate refuses a removed key without an entry here.\n'
                + yaml.safe_dump({'retired': retired_entries}, sort_keys=False, allow_unicode=True), encoding='utf-8')
        L.append(cfg.root, [{'kind': 'fact', **e} for e in events])
    from . import views as V
    V.write_all(cfg)


def set_(cfg: C.Config, key: str, value: float, source: str, unit: Optional[str] = None, ttl: Optional[int] = None,
         as_of: Optional[str] = None, label: Optional[str] = None) -> int:
    facts, problems = load(cfg.root)
    if problems:
        raise W.Refused('; '.join(problems))
    facts = facts or {}
    if not KEY.match(key):
        raise W.Refused(f'key "{key}" must be lowercase words joined by dots, hyphens or underscores')
    old = facts.get(key) or {}
    f = dict(old, value=value, as_of=as_of or R.today().isoformat(), source=source)
    f['ttl_days'] = int(ttl or old.get('ttl_days') or 30)
    if unit:
        f['unit'] = unit
    if label:
        f['label'] = label
    errs = S.validate(f, S.load('fact'))
    if errs:
        raise W.Refused('; '.join(errs))
    facts[key] = f
    _save(cfg, facts, [{'event': 'set', 'record': key, 'evidence': [source],
                        'note': f'{old.get("value")} -> {value}' if old else f'= {value}'}])
    print(f'{key} = {value}{" " + f["unit"] if f.get("unit") else ""} (as of {f["as_of"]})')
    return 0


def retire(cfg: C.Config, key: str, why: str, by: list, reason: str, source: str) -> int:
    facts, _ = load(cfg.root)
    facts = facts or {}
    if key not in facts:
        raise W.Refused(f'no fact "{key}"')
    entries, _ = retired(cfg.root)
    entry = {'key': key, 'last_value': facts[key].get('value'), 'retired_on': R.today().isoformat(), 'why': why,
             'reason': reason, 'source': source}
    if by:
        entry['replaced_by'] = by[0] if len(by) == 1 and why == 'replaced' else list(by)
    rest = {k: v for k, v in facts.items() if k != key}
    probe = [entry]
    by_keys = by or []
    if why not in WHY:
        raise W.Refused('--why is replaced, split or obsolete')
    if why == 'replaced' and (len(by_keys) != 1 or by_keys[0] not in rest):
        raise W.Refused('replaced: --by names the one current key that now carries the value')
    if why == 'split' and (len(by_keys) < 2 or any(k not in rest for k in by_keys)):
        raise W.Refused('split: --by names two or more current keys, one per scenario')
    if why == 'obsolete' and not source.startswith('said:'):
        raise W.Refused('obsolete: only on an owner\'s word, --source "said: <who>, <date>"')
    del probe
    _save(cfg, rest, [{'event': 'retire', 'record': key, 'evidence': [source], 'note': f'{why}: {reason}'[:500]}],
          retired_entries=entries + [entry])
    print(f'{key} retired ({why})')
    return 0


def verify(cfg: C.Config) -> int:
    """Run each fact's verify command. A value that matches renews as_of; a different one is a
    replacement from a source, written as such."""
    facts, _ = load(cfg.root)
    changed = 0
    for key, f in sorted((facts or {}).items()):
        cmd = f.get('verify')
        if not cmd:
            continue
        out = subprocess.run(cmd, shell=True, cwd=cfg.root, capture_output=True, text=True, timeout=300)
        try:
            value = float(out.stdout.strip().split()[0])
        except (IndexError, ValueError):
            print(f'✗ {key}: `{cmd}` printed no number (exit {out.returncode}); the fact stays as it is')
            continue
        value = int(value) if value.is_integer() and isinstance(f.get('value'), int) else value
        set_(cfg, key, value, f'verify: {cmd}', ttl=f.get('ttl_days'))
        changed += 1
    if not changed:
        print('no fact has a verify command that answered')
    return 0
