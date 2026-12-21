"""A throwaway LeanWiki for each test: a git repo in a temporary folder, set up by `init`.

Nothing here touches a real repo or this machine's git config: git's global and system config are
switched off, and every GIT_ variable of an outer hook is removed, so a test run inside a commit of
this repo cannot leak into the test's repo.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent / 'engine'
LW = ENGINE / 'lw.py'

BASE_ENV = {k: v for k, v in os.environ.items() if not k.startswith(('GIT_', 'LEANWIKI_'))}
BASE_ENV.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1',
                GIT_AUTHOR_NAME='Test Person', GIT_AUTHOR_EMAIL='person@example.org',
                GIT_COMMITTER_NAME='Test Person', GIT_COMMITTER_EMAIL='person@example.org',
                LEANWIKI_TODAY='2026-12-20')


class Wiki(unittest.TestCase):
    domains = 'product,logistics,sales'
    config_extra = ''           # YAML appended to leanwiki.yaml before the first commit

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / 'wiki'
        self.root.mkdir()
        self.env = dict(BASE_ENV)
        self.git('init', '-q', '-b', 'main')
        out = self.run_lw(str(LW), 'init', '.', '--name', 'Roastery', '--domains', self.domains,
                          '--owners', 'ab,cd', raw=True)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        if self.config_extra:
            path = self.root / 'leanwiki.yaml'
            path.write_text(path.read_text() + self.config_extra)
            self.lw('generate', '--quiet')
        self.commit('Set up LeanWiki')

    def tearDown(self):
        self.tmp.cleanup()

    # ── running things ──

    def git(self, *args, env=None):
        return subprocess.run(['git', *args], cwd=self.root, capture_output=True, text=True, env=env or self.env)

    def run_lw(self, *args, raw=False, env=None, stdin=None):
        cmd = [sys.executable, *args] if raw else [sys.executable, str(self.root / '.leanwiki' / 'lw.py'), *args]
        return subprocess.run(cmd, cwd=self.root, capture_output=True, text=True, env=env or self.env, input=stdin)

    def lw(self, *args, code=0, env=None):
        out = self.run_lw(*args, env=env)
        if code is not None:
            self.assertEqual(out.returncode, code, f'lw {" ".join(args)}\n{out.stdout}{out.stderr}')
        return out.stdout + out.stderr

    def commit(self, message, env=None, code=0):
        self.git('add', '-A', env=env)
        out = self.git('commit', '-q', '-m', message, env=env)
        if code is not None:
            self.assertEqual(out.returncode, code, out.stdout + out.stderr)
        return out

    def add(self, title, *args, code=0):
        """add(title, [domain, [body, [source]]], *flags): positional values first, then --flags."""
        pos, flags = [], []
        for a in args:
            (flags if flags or (isinstance(a, str) and a.startswith('--')) else pos).append(a)
        pos += [None] * (3 - len(pos))
        domain, body, source = pos[0] or 'logistics', pos[1] or f'{title}. Recorded for the test.', \
            pos[2] or 'said: AB, 2026-12-18'
        return self.lw('add', '--title', title, '--domain', domain, '--source', source, '--body', body, *flags,
                       code=code)

    # ── reading things ──

    def read(self, rel):
        return (self.root / rel).read_text(encoding='utf-8')

    def exists(self, rel):
        return (self.root / rel).exists()

    def ledger(self):
        text = self.read('knowledge/ledger.jsonl')
        return [json.loads(line) for line in text.splitlines() if line.strip()]

    def head_log(self, n=5):
        return self.git('log', '--format=%s', f'-{n}').stdout.splitlines()

    def clean(self):
        return self.git('status', '--porcelain').stdout.strip() == ''
