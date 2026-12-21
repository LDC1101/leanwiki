"""Unattended jobs: a run ledger, the health check that reads it, and the schedules that start them.

    lw.py job run NAME -- COMMAND …     run a job: logged start, end and exit; push at the end
    lw.py health [--alert]              what went wrong; --alert sends what is new through `alert`
    lw.py schedule launchd|cron|systemd|github    print a schedule for the standard jobs

A problem reaches a person the same day: a failed run, a job silent for longer than its interval
(`jobs:` in leanwiki.yaml), a run over 60 minutes, a run that never ended, a cleanup left for a
session for more than a day. Each problem is sent once, and again after 72 hours while it lasts.
An alert that cannot leave the machine is kept and sent with the next one.

Where jobs run matters. A job that needs only git and Python runs on any scheduled runner, a CI
workflow included. A job that needs a model runs where an agent can run. A job that needs a
connector existing on one machine needs that machine awake: a laptop that sleeps delays every job.
"""

import json
import os
import shlex
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

from . import config as C
from . import records as R
from . import upkeep as U
from . import write as W

SLOW_MIN = 60
RESEND_HOURS = 72
NOTE_HOURS = 24


def _now() -> datetime:
    return datetime.now().astimezone()


def ledger_path(cfg: C.Config) -> Path:
    return W.local_dir(cfg) / 'job-runs.jsonl'


def runs(cfg: C.Config) -> list:
    path = ledger_path(cfg)
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding='utf-8').splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def _append(cfg: C.Config, entry: dict) -> None:
    with ledger_path(cfg).open('a', encoding='utf-8') as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + '\n')


def run(cfg: C.Config, name: str, command: list) -> int:
    if not command:
        print('job run needs a command after --')
        return 2
    start = _now().isoformat(timespec='seconds')
    _append(cfg, {'job': name, 'start': start})
    env = dict(os.environ, LEANWIKI_ACTOR=os.environ.get('LEANWIKI_ACTOR', f'job:{name}'), LEANWIKI_JOB=name)
    try:
        code = subprocess.run(command, cwd=cfg.root, env=env).returncode
    except FileNotFoundError:
        code = 127
    from . import push as P
    P.main(cfg, quiet=True)                    # a job that ends takes its background children with it
    head = R.git(cfg.root, 'rev-parse', '--short', 'HEAD').stdout.decode().strip()
    _append(cfg, {'job': name, 'start': start, 'end': _now().isoformat(timespec='seconds'), 'exit': code,
                  'commit': head})
    return code


def problems(cfg: C.Config) -> list:
    """[(key, message)] for everything a person should hear about today."""
    out = []
    now = _now()
    all_runs = runs(cfg)
    finished = {}
    open_ = {}
    for r in all_runs:
        key = (r['job'], r['start'])
        if 'end' in r:
            finished[key] = r
            open_.pop(key, None)
        else:
            open_[key] = r
    last = {}
    for r in finished.values():
        if r['job'] not in last or r['end'] > last[r['job']]['end']:
            last[r['job']] = r
    for job, r in sorted(last.items()):
        if r.get('exit'):
            out.append((f'failed:{job}:{r["start"]}', f'{job} failed (exit {r["exit"]}) in its run of {r["start"][:16]}'))
        minutes = (datetime.fromisoformat(r['end']) - datetime.fromisoformat(r['start'])).total_seconds() / 60
        if minutes > SLOW_MIN:
            out.append((f'slow:{job}:{r["start"]}', f'{job} took {minutes:.0f} minutes on {r["start"][:10]} '
                                                    f'(the machine asleep, or a step that hangs)'))
    for (job, start), r in open_.items():
        if now - datetime.fromisoformat(start) > timedelta(hours=2):
            out.append((f'hung:{job}:{start}', f'{job} started {start[:16]} and never finished'))
    for job, spec in sorted(cfg.jobs.items()):
        every = float((spec or {}).get('every_hours', 24))
        seen = [datetime.fromisoformat(r['start']) for r in all_runs if r['job'] == job]
        if not seen or now - max(seen) > timedelta(hours=every * 1.5):
            when = max(seen).isoformat(timespec='minutes') if seen else 'never'
            out.append((f'silent:{job}', f'{job} should run every {every:g} h and last ran: {when}'))
    for key, note in U.notes(cfg).items():
        try:
            since = datetime.fromisoformat(note.get('since', ''))
        except ValueError:
            continue
        since = since.astimezone() if since.tzinfo else since.replace(tzinfo=now.tzinfo)
        if now - since > timedelta(hours=NOTE_HOURS):
            out.append((f'note:{key}', f'left for a session since {note.get("since")}: {note.get("reason")}'))
    return out


def _alerts(cfg: C.Config) -> Path:
    return W.local_dir(cfg) / 'alerts.json'


def health(cfg: C.Config, alert: bool = False) -> int:
    found = problems(cfg)
    if not alert:
        for _, msg in found:
            print(f'✗ {msg}')
        if not found:
            print('health: nothing to report')
        return 1 if found else 0
    if not cfg.alert:
        print('health: no `alert` command in leanwiki.yaml, so nothing can be sent')
        return 1 if found else 0
    path = _alerts(cfg)
    try:
        state = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        state = {}
    sent = state.get('sent', {})
    queued = state.get('queued', [])
    now = _now()
    new = []
    for key, msg in found:
        at = sent.get(key)
        if at is None or now - datetime.fromisoformat(at) > timedelta(hours=RESEND_HOURS):
            new.append((key, msg))
    if not new and not queued:
        return 0
    text = f'{cfg.name} (LeanWiki):\n' + '\n'.join(f'- {m}' for _, m in new) + \
        ('\n' + '\n'.join(f'- (held back) {m}' for m in queued) if queued else '')
    res = subprocess.run(cfg.alert, shell=True, input=text, text=True, capture_output=True, cwd=cfg.root, timeout=120)
    if res.returncode == 0:
        for key, _ in new:
            sent[key] = now.isoformat(timespec='seconds')
        queued = []
        state['last_sent'] = now.isoformat(timespec='seconds')
        print(f'health: sent {len(new)} problem(s)')
    else:
        queued = list(dict.fromkeys(queued + [m for _, m in new]))
        print(f'health: the alert command failed (exit {res.returncode}); kept {len(queued)} for the next try')
    state.update(sent=sent, queued=queued)
    path.write_text(json.dumps(state, indent=1, ensure_ascii=False), encoding='utf-8')
    return 0


STANDARD = (
    ('upkeep', 24, 'upkeep --commit', 'daily at 07:00'),
    ('health', 24, 'health --alert', 'daily at 08:00'),
    ('review', 168, 'review run', 'Fridays at 15:00'),
)


def schedule(cfg: C.Config, kind: str) -> int:
    root = cfg.root.as_posix()
    lw = f'python3 {shlex.quote(root)}/.leanwiki/lw.py'
    def job(name, cmd):
        return f'{lw} job run {name} -- {lw} {cmd}'
    if kind == 'cron':
        print('# crontab -e, then add (the review needs an agent on this machine):')
        print(f'0 7 * * * cd {shlex.quote(root)} && {job("upkeep", "upkeep --commit")}')
        print(f'0 8 * * * cd {shlex.quote(root)} && {lw} health --alert')
        print(f'0 15 * * 5 cd {shlex.quote(root)} && {job("review", "review run")}')
    elif kind == 'launchd':
        for name, _, cmd, when in STANDARD:
            hour = {'upkeep': 7, 'health': 8, 'review': 15}[name]
            weekday = '<key>Weekday</key><integer>5</integer>' if name == 'review' else ''
            command = job(name, cmd) if name != 'health' else f'{lw} {cmd}'
            print(f'<!-- ~/Library/LaunchAgents/leanwiki.{cfg.root.name}.{name}.plist ({when}); load with '
                  f'launchctl load <file>. launchd runs a missed job when the Mac wakes: late, not lost. -->')
            print(f'''<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>leanwiki.{cfg.root.name}.{name}</string>
  <key>ProgramArguments</key><array><string>/bin/sh</string><string>-lc</string><string>cd {root} &amp;&amp; {command}</string></array>
  <key>StartCalendarInterval</key><dict><key>Hour</key><integer>{hour}</integer><key>Minute</key><integer>0</integer>{weekday}</dict>
  <key>StandardOutPath</key><string>{root}/.git/leanwiki/{name}.log</string>
  <key>StandardErrorPath</key><string>{root}/.git/leanwiki/{name}.log</string>
</dict></plist>
''')
    elif kind == 'systemd':
        for name, _, cmd, when in STANDARD:
            command = job(name, cmd) if name != 'health' else f'{lw} {cmd}'
            on = {'upkeep': '*-*-* 07:00', 'health': '*-*-* 08:00', 'review': 'Fri *-*-* 15:00'}[name]
            print(f'# ~/.config/systemd/user/leanwiki-{name}.service')
            print(f'[Service]\nType=oneshot\nWorkingDirectory={root}\nExecStart=/bin/sh -lc {shlex.quote(command)}\n')
            print(f'# ~/.config/systemd/user/leanwiki-{name}.timer  (systemctl --user enable --now leanwiki-{name}.timer)')
            print(f'[Timer]\nOnCalendar={on}\nPersistent=true\n\n[Install]\nWantedBy=timers.target\n')
    elif kind == 'github':
        print('''# .github/workflows/leanwiki-upkeep.yml
# Runs the upkeep every day on GitHub's machines, which are awake when yours are not. Git and Python
# only: the weekly review needs an agent and stays on a machine where one can run.
name: LeanWiki upkeep
on:
  schedule: [{cron: "0 6 * * *"}]
  workflow_dispatch: {}
permissions:
  contents: write
jobs:
  upkeep:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with: {fetch-depth: 0}
      - uses: actions/setup-python@v5
        with: {python-version: "3.12"}
      - run: pip install pyyaml
      - run: |
          git config user.name "LeanWiki upkeep"
          git config user.email "leanwiki-upkeep@users.noreply.github.com"
          git config core.hooksPath .leanwiki/githooks
          LEANWIKI_ACTOR=job:upkeep python3 .leanwiki/lw.py upkeep --commit
          python3 .leanwiki/lw.py push''')
    else:
        print('schedule: launchd, cron, systemd or github')
        return 2
    return 0
