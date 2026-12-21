#!/usr/bin/env python3
"""The LeanWiki lab: fictional companies run their wiki for months, and every day is graded.

    python3 lab/sim.py                          every company, 60 days, two people each
    python3 lab/sim.py --company bakery --days 120 --sloppy 0.3 --seed 7
    python3 lab/sim.py --json results.json      also write every day's measurements

What happens each simulated day, per person (each works in a clone of a shared remote):
    pull (or, on some days, forget to), learn things, change prices and suppliers, restate what
    is known, note where they are, open tasks and later produce their evidence, update numbers,
    commit (the gate and the upkeep run as git hooks), push. Weekly, the review runs with an
    oracle curator that knows the truth, so the review's mechanics and its candidate search are
    measured without a model.

A sloppy writer (--sloppy, the share of writes) ignores the similarity check and the governs key,
as real agents sometimes do: contradictions and duplicates enter the wiki, and the measurements
show whether the weekly review finds them and how long they stay visible.

What is graded at the end of every day, against the simulation's ground truth:
    gate        findings of the commit gate on the shared state (must stay 0)
    load        what a session loads at its start, against the budget
    truth       every known question has a current record with today's answer
    stale_live  current records that still state an old answer (contradictions)
    top1, top3  the search (live only) puts a record with today's answer first, or in the top three
    stale_hit   an old answer among the top three live hits
    history     an as-of search finds the answer that held on an earlier day
    lost        records ever written that no longer exist anywhere
    tasks_late  open tasks whose evidence was committed more than a day ago
    notes       cleanups left for a session; conflicts: pushes that could not rebase
"""

import argparse
import contextlib
import io
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import time
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
ENGINE = HERE.parent / 'engine'
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(HERE))

from companies import COMPANIES  # noqa: E402
from leanwiki import check as K  # noqa: E402
from leanwiki import config as C  # noqa: E402
from leanwiki import decisions as D  # noqa: E402
from leanwiki import facts as F  # noqa: E402
from leanwiki import push as P  # noqa: E402
from leanwiki import records as R  # noqa: E402
from leanwiki import review as RV  # noqa: E402
from leanwiki import search as S  # noqa: E402
from leanwiki import tasks as T  # noqa: E402
from leanwiki import upkeep as U  # noqa: E402
from leanwiki import write as W  # noqa: E402

START = date(2027, 1, 4)
BASE_ENV = {k: v for k, v in os.environ.items() if not k.startswith(('GIT_', 'LEANWIKI_'))}
BASE_ENV.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1', LEANWIKI_JOB='lab')


def quiet(fn, *a, **kw):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            return fn(*a, **kw), buf.getvalue()
        except W.Refused as e:
            return 1, f'refused: {e}'


class Person:
    def __init__(self, lab, owner: str, root: Path):
        self.lab, self.owner, self.root = lab, owner, root
        self.cfg = None

    def env(self) -> dict:
        day = self.lab.day.isoformat()
        stamp = f'{day}T{12 + self.lab.people.index(self):02d}:00:00+01:00'
        return dict(BASE_ENV, LEANWIKI_TODAY=day, LEANWIKI_ACTOR=f'person:{self.owner}',
                    GIT_AUTHOR_NAME=self.owner.upper(), GIT_AUTHOR_EMAIL=f'{self.owner}@example.org',
                    GIT_COMMITTER_NAME=self.owner.upper(), GIT_COMMITTER_EMAIL=f'{self.owner}@example.org',
                    GIT_AUTHOR_DATE=stamp, GIT_COMMITTER_DATE=stamp)

    def git(self, *args):
        return subprocess.run(['git', *args], cwd=self.root, capture_output=True, text=True, env=self.env())

    def enter(self):
        """The process environment for in-process engine calls."""
        os.environ.clear()
        os.environ.update(self.env())
        self.cfg = C.load(self.root)

    def pull(self) -> bool:
        if not self.lab.remote:
            return True
        out = self.git('pull', '--rebase', '--quiet')
        if out.returncode != 0:
            self.git('rebase', '--abort')
            self.lab.count('pull_conflicts')
            return False
        return True

    def commit(self, message: str):
        t0 = time.time()
        try:
            self._commit(message)
        finally:
            self.lab.count('t_commit', round(time.time() - t0, 2))

    def _commit(self, message: str):
        self.git('add', '-A')
        out = self.git('commit', '-q', '-m', message)
        if out.returncode != 0 and 'nothing to commit' not in (out.stdout + out.stderr):
            self.lab.fail('commit refused', f'{self.owner} day {self.lab.n}: {(out.stdout + out.stderr)[-600:]}')

    def push(self):
        t0 = time.time()
        try:
            self._push()
        finally:
            self.lab.count('t_push', round(time.time() - t0, 2))

    def _push(self):
        self.enter()
        if not self.lab.remote:
            return
        code, text = quiet(P.main, self.cfg)
        if code:
            self.lab.count('push_failures')
            notes = '; '.join(n.get('reason', '') for n in U.notes(self.cfg).values())
            self.lab.log.append(f'day {self.lab.n} {self.owner} push: {(text.strip() or notes)[-300:]}')


class Lab:
    def __init__(self, key: str, days: int, seed: int, sloppy: float, people: int, forgetful: float,
                 migrate: bool = False):
        self.key, self.co = key, COMPANIES[key]
        self.days, self.sloppy, self.forgetful = days, sloppy, forgetful
        self.rng = random.Random(seed)
        self.tmp = Path(tempfile.mkdtemp(prefix=f'leanwiki-lab-{key}-'))
        self.truth = {}                       # topic key -> (value, day it became true)
        self.history = {}                     # topic key -> [(value, from day)]
        self.rid_topic, self.rid_value = {}, {}
        self.written = set()
        self.lessons = {}                     # lesson index -> record id
        self.pending_evidence = []            # (day due, task id, file)
        self.evidence_done = {}               # task id -> day the evidence was committed
        self.fact_age = {}
        self.counters = {}
        self.failures = []
        self.log = []
        self.series = []
        self.write_secs = []
        self.day, self.n = START, 0
        self.explain, self.misses = False, []
        self.rate = 1.0
        self.migrate_first = migrate
        self.missed_examples = []
        self.setup(people)

    # ── bookkeeping ──

    def count(self, key, n=1):
        self.counters[key] = self.counters.get(key, 0) + n

    def fail(self, kind, detail):
        self.count(f'fail:{kind}')
        if len(self.failures) < 30:
            self.failures.append(f'{kind}: {detail}')

    # ── setup ──

    def setup(self, n_people: int):
        remote = self.tmp / 'remote.git'
        self.remote = self.co.get('remote', True)
        owners = self.co['owners'][:max(1, n_people)]
        first = self.tmp / owners[0]
        first.mkdir()
        self.people = [Person(self, o, self.tmp / o) for o in owners]
        p0 = self.people[0]
        p0.git('init', '-q', '-b', 'main')
        (first / 'README.md').write_text(f'# {self.co["name"]}\n\nThe company repo.\n')
        if self.migrate_first:
            (first / 'MEMORY.md').write_text(self.messy_memory())
            (first / 'CLAUDE.md').write_text(f'# {self.co["name"]}\n\nRead the memory first.\n\n@MEMORY.md\n')
        p0.commit('Start')
        out = subprocess.run([sys.executable, str(ENGINE / 'lw.py'), 'init', '.', '--name', self.co['name'],
                              '--domains', ','.join(self.co['domains']), '--owners', ','.join(self.co['owners']),
                              '--backup-to', str(self.tmp / 'backups')], cwd=first, capture_output=True, text=True,
                             env=p0.env())
        if out.returncode != 0:
            raise SystemExit(f'init failed: {out.stdout}{out.stderr}')
        p0.commit('Set up LeanWiki')
        if self.migrate_first:
            self.migrate_memory(p0)
        if not self.remote:
            return                          # a personal project: one machine, no remote
        subprocess.run(['git', 'init', '-q', '--bare', '-b', 'main', str(remote)], check=True, env=BASE_ENV)
        p0.git('remote', 'add', 'origin', str(remote))
        p0.git('push', '-q', '-u', 'origin', 'main')
        for p in self.people[1:]:
            subprocess.run(['git', 'clone', '-q', str(remote), str(p.root)], check=True, env=BASE_ENV)
            subprocess.run([sys.executable, '.leanwiki/lw.py', 'init', '--hooks'], cwd=p.root, check=True,
                           capture_output=True, env=p.env())

    # ── a memory file that grew for months, migrated on day 0 ──

    def messy_memory(self) -> str:
        """Bullets per domain, then dated updates that replace some of them, and a stale stamp:
        what a hand-kept memory file looks like after a few months."""
        self.seed_units = []
        lines = [f'# {self.co["name"]} memory', '', 'Everything we learned, appended as we went.', '']
        topics = self.co['topics'][: max(3, len(self.co['topics']) * 2 // 3)]
        updates = []
        for domain in self.co['domains']:
            mine = [t for t in topics if t[1] == domain]
            if not mine:
                continue
            lines += [f'## {domain.capitalize()}', '']
            for t in mine:
                v = t[4][0]
                lines.append(f'- {t[2]} {v}.')
                self.seed_units.append(('topic', t, v, f'- {t[2]} {v}.'))
                if len(t[4]) > 1 and self.rng.random() < 0.4:
                    updates.append(t)
            lines.append('')
        sits, acts = self.co['lesson_parts']
        lines += ['## Lessons', '']
        for i in range(min(6, len(sits))):
            text = f'- When {sits[i]}, {acts[i]}.'
            lines.append(text)
            self.seed_units.append(('lesson', i, None, text))
        lines += ['', '## Updates', '']
        for k, t in enumerate(updates):
            text = f'- 2026-1{k % 3}-0{k % 9 + 1}: {t[2]} {t[4][1]} now.'
            lines.append(text)
            self.seed_units.append(('update', t, t[4][1], text))
        lines += ['- Last updated 2026-12-20.', '']
        self.seed_units.append(('drop', None, None, '- Last updated 2026-12-20.'))
        return '\n'.join(lines)

    def migrate_memory(self, p: 'Person'):
        import yaml
        from leanwiki import migrate as M
        p.enter()
        quiet(M.skeleton, p.cfg, 'MEMORY.md')
        overlay = M.overlay_path(p.cfg, 'MEMORY.md')
        data = yaml.safe_load(overlay.read_text())
        updated = {u[1][0] for u in self.seed_units if u[0] == 'update'}
        ids = {}
        for u in data['units']:
            unit = next((s for s in self.seed_units if s[3] == u['text']), None)
            if unit is None:
                u.update(action='drop', reason='the file\'s introduction; the records are the memory now')
                continue
            kind, t, v, _ = unit
            if kind == 'drop':
                u.update(action='drop', reason='a stale last-updated line; the ledger records every write')
            elif kind == 'lesson':
                u.update(action='record', title=u['text'][2:].rstrip('.'), domain=self.co['domains'][0],
                         id=f'lesson-{t}')
                ids[f'lesson-{t}'] = f'lesson:{t}'
            else:
                rid = f'{t[0].replace(".", "-")}-{"old" if kind == "topic" and t[0] in updated else "now"}'
                fields = dict(action='record', title=f'{t[2]} {v}', domain=t[1], id=rid)
                if kind == 'topic' and t[0] in updated:
                    fields['superseded_by'] = f'{t[0].replace(".", "-")}-now'
                else:
                    fields['governs'] = t[0]
                u.update(fields)
                ids[rid] = (t[0], v, kind == 'topic' and t[0] in updated)
        overlay.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True))
        code, out = quiet(M.check, p.cfg, 'MEMORY.md')
        if code != 0:
            self.fail('migration check', out[-600:])
            return
        os.environ['LEANWIKI_ACTOR'] = 'migration'
        code, out = quiet(M.apply, p.cfg, 'MEMORY.md')
        if code != 0:
            self.fail('migration apply', out[-600:])
            return
        claude = p.root / 'CLAUDE.md'
        claude.write_text(claude.read_text().replace('Read the memory first.\n\n@MEMORY.md\n', ''))
        p.commit('Migrate MEMORY.md into records')
        for rid, meta in ids.items():
            self.written.add(rid)
            if isinstance(meta, str):
                self.rid_topic[rid] = meta
                self.lessons[int(meta.split(':')[1])] = rid
                continue
            key, v, old = meta
            self.rid_topic[rid], self.rid_value[rid] = key, v
            if not old:
                self.truth[key] = (v, START)
                self.history.setdefault(key, []).append((v, START))
        self.counters['migrated_records'] = len(ids)

    # ── the events a person causes in a day ──

    def text_for(self, topic, value):
        key, domain, subject, question, values = topic
        return f'{subject} {value}', f'{subject} {value}. Agreed by {self.owner_name()}.'

    def owner_name(self):
        return self.rng.choice(self.co['owners']).upper()

    def topic_event(self, p: Person):
        topic = self.rng.choice(self.co['topics'])
        key, domain, subject, question, values = topic
        known = key in self.truth
        if known and self.rng.random() < 0.5:
            value = self.truth[key][0]                       # restating what holds
        else:
            options = [v for v in values if not known or v != self.truth[key][0]]
            value = self.rng.choice(options)
        title, body = self.text_for(topic, value)
        records, _ = R.load(p.root)
        holder = next((r for r in records if r.status == 'current' and r.meta.get('governs') == key), None)
        sloppy = self.rng.random() < self.sloppy
        t0 = time.time()
        src = [f'said: {p.owner.upper()}, {self.day.isoformat()}']
        if sloppy:
            code, out = quiet(W.add, p.cfg, title=title, body=body, new=True, domains=[domain], source=src, scope=None,
                              authority=None, governs=None, review_after_days=None, first_seen=None, rid=None)
            rid = self.new_id(out)
        elif holder is None:
            code, out = quiet(W.add, p.cfg, title=title, body=body, new=True, domains=[domain], source=src, scope=None,
                              authority=None, governs=key, review_after_days=None, first_seen=None, rid=None)
            rid = self.new_id(out)
        elif self.rid_value.get(holder.id) == value:
            code, out = quiet(W.confirm, p.cfg, [holder.id], src)
            rid = None
        else:
            code, out = quiet(W.supersede, p.cfg, holder.id, title=title, body=body, domains=[], source=src,
                              scope=None, authority=None, governs=None, review_after_days=None, first_seen=None, rid=None)
            rid = self.new_id(out, supersede=True)
        self.write_secs.append(time.time() - t0)
        self.count('t_write', round(time.time() - t0, 2))
        if code != 0:
            self.fail('topic write refused', f'{key} {value}: {out.strip()[-300:]}')
            return
        if rid:
            self.rid_topic[rid], self.rid_value[rid] = key, value
            self.written.add(rid)
        if not known or self.truth[key][0] != value:
            self.truth[key] = (value, self.day)
            self.history.setdefault(key, []).append((value, self.day))

    def new_id(self, out: str, supersede=False):
        hits = re.findall(r'(?:add|supersede): knowledge/[a-z0-9]+/([a-z0-9-]+)\.md \(current', out)
        return hits[-1] if hits else None

    def lesson_event(self, p: Person):
        sits, acts = self.co['lesson_parts']
        i = self.rng.randrange(len(sits))
        if self.rate > 1:                      # a large company learns many things: pair any situation with any action
            j = self.rng.randrange(len(acts))
            title = f'When {sits[i]}, {acts[j]}'
            i = i * 100 + j
            sits = {i: sits[i // 100]}
            acts = {i: acts[i % 100]}
        else:
            title = f'When {sits[i]}, {acts[i]}'
        body = f'{title}. Learned on {self.day.isoformat()}.'
        sloppy = self.rng.random() < self.sloppy
        t0 = time.time()
        src = [f'said: {p.owner.upper()}, {self.day.isoformat()}']
        if i in self.lessons and not sloppy:
            rid = self.lessons[i]
            records, _ = R.load(p.root)
            if any(r.id == rid and r.status == 'current' for r in records):
                code, out = quiet(W.confirm, p.cfg, [rid], src)
                self.write_secs.append(time.time() - t0)
                return
        reworded = f'{sits[i].capitalize()}: {acts[i]}' if i in self.lessons else title
        domain = self.rng.choice(self.co['domains'])
        code, out = quiet(W.add, p.cfg, title=reworded, body=f'{reworded}. Learned on {self.day.isoformat()}.',
                          new=sloppy or i not in self.lessons, domains=[domain], source=src, scope=None,
                          authority=None, governs=None, review_after_days=None, first_seen=None, rid=None)
        self.write_secs.append(time.time() - t0)
        if code == 3:
            self.count('similar_stopped_an_add')
            return
        if code != 0:
            if 'exists; pass --id' in out:
                self.count('id_collisions')
            else:
                self.fail('lesson write refused', out.strip()[-300:])
            return
        rid = self.new_id(out)
        if rid:
            self.rid_topic[rid] = f'lesson:{i}'
            self.written.add(rid)
            self.lessons.setdefault(i, rid)

    def state_event(self, p: Person):
        place = self.rng.choice(self.co['places'])
        until = self.day + timedelta(days=self.rng.randint(3, 12))
        title = f'{p.owner.upper()} is at {place} until {until.isoformat()}'
        code, out = quiet(W.add, p.cfg, title=title, body=f'{title}; mail is answered in the evening.', new=True,
                          domains=[self.co['domains'][0]], source=[f'said: {p.owner.upper()}, {self.day.isoformat()}'],
                          scope='state', authority=None, governs=None, review_after_days=None, first_seen=None, rid=None)
        if code != 0:
            self.fail('state write refused', out.strip()[-300:])
        else:
            rid = self.new_id(out)
            self.written.add(rid)

    def confirm_state(self, p: Person):
        records, _ = R.load(p.root)
        mine = [r for r in records if r.status == 'current' and r.scope == 'state' and p.owner.upper() in r.title]
        if mine and self.rng.random() < 0.5:
            quiet(W.confirm, p.cfg, [self.rng.choice(mine).id], [f'said: {p.owner.upper()}, {self.day.isoformat()}'])

    def task_event(self, p: Person):
        f = self.rng.choice(self.co['files'])
        title = f'Write {f.split("/")[-1][:-3].replace("-", " ")} ({self.day.isoformat()})'
        machine = self.rng.random() < 0.7 and not (p.root / f).exists()
        clause = f'file: {f}' if machine else f'said: {p.owner.upper()}'
        rank = self.rng.choice([None, None, 1, 2, 3])
        code, out = quiet(T.add, p.cfg, title, p.owner, [clause], rank=rank)
        if code != 0:
            if 'exists' not in out:
                self.fail('task refused', out.strip()[-300:])
            return
        tid = re.search(r'tasks/([a-z0-9-]+)\.md', out).group(1)
        if machine and self.rng.random() < 0.8:
            self.pending_evidence.append((self.day + timedelta(days=self.rng.randint(1, 20)), tid, f, p.owner))
        elif not machine and self.rng.random() < 0.5:
            self.pending_evidence.append((self.day + timedelta(days=self.rng.randint(1, 20)), tid, None, p.owner))

    def evidence_events(self, p: Person):
        for item in list(self.pending_evidence):
            due, tid, f, owner = item
            if due > self.day or owner != p.owner:
                continue
            self.pending_evidence.remove(item)
            if f:
                path = p.root / f
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(f'# {f}\n\nWritten {self.day.isoformat()}.\n')
                self.evidence_done[tid] = self.day
            else:
                tasks, _ = T.load(p.root)
                if any(t.id == tid and t.status in T.OPEN for t in tasks):
                    quiet(T.close, p.cfg, tid, [f'said: {owner.upper()}, {self.day.isoformat()}'])

    def note_tasks(self, p: Person):
        tasks, _ = T.load(p.root)
        mine = [t for t in tasks if t.status in T.OPEN and t.meta.get('owner') == p.owner and t.meta.get('priority')]
        if mine and self.rng.random() < 0.3:
            quiet(T.note, p.cfg, self.rng.choice(mine).id, 'worked on it')

    def fact_event(self, p: Person):
        key, label, unit, ttl = self.rng.choice(self.co['facts'])
        if self.rng.random() < 0.3 and key in self.fact_age:
            return                                          # neglected this time
        value = self.rng.randint(10, 5000)
        quiet(F.set_, p.cfg, key, value, f'said: {p.owner.upper()}, {self.day.isoformat()}', unit=unit, ttl=ttl,
              label=label)
        self.fact_age[key] = self.day

    def decision_event(self, p: Person):
        decs, _ = D.load(p.root)
        proposed = [d for d in decs if d.status == 'proposed']
        if proposed and self.rng.random() < 0.6:
            quiet(D.set_status, p.cfg, self.rng.choice(proposed).id, 'accepted', [f'said: {p.owner.upper()}, {self.day.isoformat()}'])
        else:
            subject = self.rng.choice(self.co['topics'])[2]
            quiet(D.add, p.cfg, f'Decide: {subject.lower()} ({self.day.isoformat()})', p.owner,
                  f'Whether to change: {subject.lower()}.')

    # ── a day ──

    def person_day(self, p: Person):
        if self.rng.random() >= self.forgetful:
            p.pull()
        p.enter()
        self.evidence_events(p)
        weekday = self.day.weekday() < 5
        for _ in range(int(self.rng.randint(0, 4 if weekday else 1) * self.rate)):
            (self.topic_event if self.rng.random() < 0.55 else self.lesson_event)(p)
        if self.rng.random() < 0.12:
            self.state_event(p)
        self.confirm_state(p)
        if self.rng.random() < 0.25:
            self.task_event(p)
        self.note_tasks(p)
        if self.rng.random() < 0.3:
            self.fact_event(p)
        if self.rng.random() < 0.05:
            self.decision_event(p)
        p.commit(f'{p.owner.upper()} day {self.n}')
        p.push()

    def review(self, p: Person):
        p.pull()
        p.enter()
        records, _ = R.load(p.root)
        live = [r for r in records if r.status == 'current']
        by_topic = {}
        for r in live:
            t = self.rid_topic.get(r.id)
            if t:
                by_topic.setdefault(t, []).append(r)
        should = {t for t, rs in by_topic.items() if len(rs) > 1}
        day = quiet(RV.init, p.cfg)[0]
        data = RV.load(p.cfg, day)
        cands = data['candidates']['duplicates'] + data['candidates']['figure_conflicts'] + data['candidates']['same_subject']
        flagged = {}                     # topic -> record ids a candidate put side by side with another of the topic
        declined = []
        for c in cands:
            ids = c['records']
            topics = {self.rid_topic.get(i) for i in ids}
            if len(topics) == 1 and None not in topics:
                flagged.setdefault(topics.pop(), set()).update(ids)
            else:
                declined.append({'records': ids, 'fingerprints': c['fingerprints'], 'why': 'different claims'})
        proposals = []
        for t, ids in sorted(flagged.items()):
            mine = [r for r in live if self.rid_topic.get(r.id) == t]
            if t.startswith('lesson:'):
                keep = max(mine, key=lambda r: (r.meta['first_seen'], r.id))
                drop = [r for r in mine if r.id != keep.id and r.id in ids]
            else:
                truth = self.truth.get(t, (None,))[0]
                keepers = [r for r in mine if self.rid_value.get(r.id) == truth]
                keep = max(keepers, key=lambda r: (r.meta['first_seen'], r.id)) if keepers else None
                drop = [r for r in mine if r.id in ids and (keep is None or r.id != keep.id)]
            for r in drop:
                proposals.append({'id': f'p{len(proposals) + 1:02d}', 'kind': 'learning', 'action': 'retire',
                                  'records': [r.id], 'evidence': [keep.rel] if keep else [f'said: AB, {self.day}'],
                                  'why': 'an older or repeated answer', 'fingerprints': RV.fps(p.cfg, [r.id])})
        found_topics = {t for t in should if t in flagged}
        for prop in proposals:
            prop['review'] = {'verdict': 'keep', 'note': 'oracle'}
        data['proposals'], data['declined'] = proposals, declined
        import yaml
        RV.path(p.cfg, day).write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True))
        quiet(RV.apply, p.cfg, day)
        quiet(RV.ask_numbers, p.cfg)
        self.count('review_should', len(should))
        self.count('review_found', len(found_topics))
        for t in sorted(should - found_topics):
            if len(self.missed_examples) < 6:
                self.missed_examples.append([r.title for r in live if self.rid_topic.get(r.id) == t])
        self.count('review_candidates', len(cands))
        self.count('review_proposals', len(proposals))
        p.commit(f'Weekly review {day}')
        p.push()

    # ── grading ──

    def grade(self) -> dict:
        p = self.people[0]
        p.pull()
        p.enter()
        cfg = p.cfg
        found = K.findings(cfg)
        if found:
            self.fail('gate', f'day {self.n}: {found[:2]}')
        records, _ = R.load(p.root)
        current = [r for r in records if r.status == 'current']
        ids = {r.id for r in records}
        rows = K.startup_load(cfg, records)
        load = sum(kb for _, kb, _ in rows)
        truth_ok = stale_live = top1 = top3 = stale_hit = unlabelled = 0
        known = list(self.truth)
        for key in known:
            value = self.truth[key][0]
            mine = [r for r in current if self.rid_topic.get(r.id) == key]
            truth_ok += any(self.rid_value.get(r.id) == value for r in mine)
            stale_live += sum(1 for r in mine if self.rid_value.get(r.id) != value)
            q = next(t[3] for t in self.co['topics'] if t[0] == key)
            hits = [h for h in S.search(cfg, q, k=3, where={'live'}) if h['id']]
            good = [h for h in hits if self.rid_topic.get(h['id']) == key and self.rid_value.get(h['id']) == value]
            top1 += bool(hits) and hits[0] in good
            top3 += bool(good)
            if self.explain and self.n == self.days and not (hits and hits[0] in good):
                self.misses.append({'q': q, 'truth': value, 'hits': [(h['title'][:70], self.rid_value.get(h['id']),
                                                                     self.rid_topic.get(h['id'])) for h in hits]})
            stale = [h for h in hits if self.rid_topic.get(h['id']) == key and self.rid_value.get(h['id']) != value]
            stale_hit += bool(stale)
            unlabelled += any('possibly outdated' not in h['status'] for h in stale)
        hist_ok = hist_n = 0
        for key, hist in self.history.items():
            if len(hist) < 2:
                continue
            value, since = hist[-2]
            until = hist[-1][1]
            if until - since < timedelta(days=1):
                continue
            hist_n += 1
            q = next(t[3] for t in self.co['topics'] if t[0] == key)
            hits = S.search(cfg, q, k=5, as_of=since)
            hist_ok += any(self.rid_topic.get(h['id']) == key and self.rid_value.get(h['id']) == value for h in hits)
        lost = len(self.written - ids)
        if lost:
            self.fail('lost', f'day {self.n}: {sorted(self.written - ids)[:3]}')
        tasks, _ = T.load(p.root)
        late = [t.id for t in tasks if t.status in T.OPEN and t.id in self.evidence_done
                and (self.day - self.evidence_done[t.id]).days > 1]
        n = len(known)
        share = lambda x: round(x / n, 3) if n else None  # noqa: E731
        row = {'day': self.n, 'records': len(records), 'current': len(current), 'load_kb': round(load, 1),
               'gate': len(found), 'truth': share(truth_ok), 'stale_live': stale_live,
               'top1': share(top1), 'top3': share(top3), 'stale_hit': stale_hit, 'stale_unlabelled': unlabelled,
               'history': round(hist_ok / hist_n, 3) if hist_n else None, 'lost': lost, 'tasks_late': len(late),
               'notes': sum(len(U.notes(x.cfg or C.load(x.root))) for x in self.people),
               'open_tasks': sum(1 for t in tasks if t.status in T.OPEN)}
        if load > (cfg.budget('startup_total') or 1e9):
            self.fail('load over budget', f'day {self.n}: {load:.1f} KB')
        self.series.append(row)
        return row

    def run(self) -> dict:
        for self.n in range(1, self.days + 1):
            self.day = START + timedelta(days=self.n - 1)
            order = list(self.people)
            self.rng.shuffle(order)
            for p in order:
                self.person_day(p)
            if self.day.weekday() == 4:
                self.review(self.people[0])
            t0 = time.time()
            self.grade()
            self.count('t_grade', round(time.time() - t0, 2))
        return self.summary()

    def summary(self) -> dict:
        s = self.series
        last = s[-1]
        def avg(k):
            vals = [r[k] for r in s if r[k] is not None]
            return round(sum(vals) / len(vals), 3) if vals else None
        out = {'company': self.co['name'], 'days': self.days, 'records': last['records'], 'current': last['current'],
               'load_kb_max': max(r['load_kb'] for r in s), 'load_kb_last': last['load_kb'],
               'gate_findings': sum(r['gate'] for r in s), 'truth_avg': avg('truth'), 'stale_live_max': max(r['stale_live'] for r in s),
               'stale_live_last': last['stale_live'], 'top1_avg': avg('top1'), 'top3_avg': avg('top3'),
               'stale_hit_avg': avg('stale_hit'), 'stale_unlabelled_avg': avg('stale_unlabelled'), 'history_avg': avg('history'), 'lost': last['lost'],
               'tasks_late_max': max(r['tasks_late'] for r in s), 'notes_max': max(r['notes'] for r in s),
               'open_tasks_last': last['open_tasks'],
               'write_s_avg': round(sum(self.write_secs) / max(1, len(self.write_secs)), 3),
               'write_s_max': round(max(self.write_secs or [0]), 3), **self.counters}
        if self.counters.get('review_should'):
            out['review_recall'] = round(self.counters.get('review_found', 0) / self.counters['review_should'], 3)
        return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--company', action='append', choices=sorted(COMPANIES), help='default: all, companies and personal projects')
    ap.add_argument('--days', type=int, default=60)
    ap.add_argument('--seed', type=int, default=1)
    ap.add_argument('--sloppy', type=float, default=0.2)
    ap.add_argument('--forgetful', type=float, default=0.2, help='share of days a person does not pull first')
    ap.add_argument('--people', type=int, default=2)
    ap.add_argument('--json')
    ap.add_argument('--keep', action='store_true', help='keep the temporary repos')
    ap.add_argument('--explain', action='store_true', help='print the search misses of the last day')
    ap.add_argument('--rate', type=float, default=1.0, help='multiply the events per day (a larger company)')
    ap.add_argument('--migrate', action='store_true', help='start from a messy memory file, migrated on day 0')
    a = ap.parse_args(argv)
    saved = dict(os.environ)
    results, failures = [], 0
    for key in a.company or sorted(COMPANIES):
        lab = Lab(key, a.days, a.seed, a.sloppy, a.people, a.forgetful, migrate=a.migrate)
        lab.explain = a.explain
        lab.rate = a.rate
        t0 = time.time()
        try:
            summary = lab.run()
        finally:
            os.environ.clear()
            os.environ.update(saved)
        summary['seconds'] = round(time.time() - t0)
        results.append({'summary': summary, 'failures': lab.failures, 'log': lab.log[-10:], 'series': lab.series})
        print(json.dumps(summary, indent=None))
        for f in lab.failures[:8]:
            print(f'  ✗ {f}')
        for line in lab.log[-3:]:
            print(f'  · {line}')
        for ex in lab.missed_examples[:4]:
            print(f'  ~ review missed: {ex}')
        for m in lab.misses:
            print(f'  ? {m["q"]}  (truth: {m["truth"]})')
            for h in m['hits']:
                print(f'      {h}')
        failures += len([k for k in summary if k.startswith('fail:')])
        if a.keep:
            print(f'  kept: {lab.tmp}')
        else:
            subprocess.run(['git', 'worktree', 'prune'], cwd=lab.people[0].root, capture_output=True)
    if a.json:
        Path(a.json).write_text(json.dumps(results, indent=1))
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main())
