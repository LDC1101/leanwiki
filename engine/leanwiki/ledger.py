"""The ledger: knowledge/ledger.jsonl, one JSON line per write, append-only.

Every write appends one event with its actor (LEANWIKI_ACTOR: person:<initials>, agent:<name>,
job:<name>; else `session`) and its evidence. The gate refuses a ledger that no longer starts with
what the last commit held, and an event that names a record that does not exist: records are
closed, never deleted, so every id the ledger ever named still has a file.

Two people's ledgers merge as lines: the committed part stays a prefix, and each side's new events
follow it.
"""

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Optional

from . import config as C
from . import records as R
from . import schema as S


def actor() -> str:
    return os.environ.get('LEANWIKI_ACTOR', 'session')


def stamp() -> str:
    return datetime.now().astimezone().isoformat(timespec='seconds')


def read(root: Path):
    """(events, problems). Each event is validated against ledger-event.json."""
    path = Path(root) / C.LEDGER
    if not path.exists():
        return [], []
    rule = S.load('ledger-event')
    events, problems = [], []
    for n, line in enumerate(path.read_text(encoding='utf-8').split('\n'), 1):
        if not line.strip():
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError as e:
            problems.append(f'{C.LEDGER}:{n} is not JSON ({e.msg})')
            continue
        errs = S.validate(ev, rule)
        if errs:
            problems += [f'{C.LEDGER}:{n}: {e}' for e in errs]
        else:
            events.append(ev)
    return events, problems


def committed(root: Path) -> Optional[str]:
    """The ledger as HEAD has it, or None if HEAD has none."""
    try:
        out = R.git(root, 'show', f'HEAD:{C.LEDGER}')
    except (OSError, ValueError):
        return None
    return out.stdout.decode('utf-8', 'replace') if out.returncode == 0 else None


def check(records: list, root: Path, head: Optional[str] = 'auto') -> list:
    path = Path(root) / C.LEDGER
    if not path.exists():
        return [f'{C.LEDGER} is missing; it is the log of every write and only grows'] if records else []
    events, findings = read(root)
    if head == 'auto':
        head = committed(root)
    if head and not path.read_text(encoding='utf-8').startswith(head):
        findings.append(f'{C.LEDGER} no longer starts with what the last commit held; the ledger is '
                        f'append-only: restore the committed lines and append the change as a new event')
    known = {r.id for r in records}
    for ev in events:
        if ev.get('kind') == 'learning':
            missing = [i for i in [ev['record']] + list(ev.get('supersedes') or []) if i not in known]
            if missing:
                findings.append(f'ledger event {ev["event"]} at {ev["ts"]} names {", ".join(missing)}, '
                                f'which is not a record; records are closed, never deleted')
    return findings


def append(root: Path, events: list) -> None:
    """Validate every event first, then append them all: a half-written batch is never left."""
    rule = S.load('ledger-event')
    full = [{'ts': stamp(), 'kind': 'learning', 'actor': actor(), **e} for e in events]
    for e in full:
        errs = S.validate(e, rule)
        if errs:
            raise ValueError('ledger event would be invalid: ' + '; '.join(errs))
    path = Path(root) / C.LEDGER
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a', encoding='utf-8') as fh:
        for e in full:
            fh.write(json.dumps(e, ensure_ascii=False) + '\n')
