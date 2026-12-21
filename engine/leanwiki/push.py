"""Push what was committed, when it is certain, and say so when it is not.

    lw.py push                 push the current branch to its upstream (a job runs this before it ends)
    lw.py push --background    start that and return at once (the post-commit hook runs this)

Certain means: there is an upstream, the branch is not detached, no merge or rebase is in progress,
and the push needs at most a clean rebase (no uncommitted change to a tracked file, no conflict).
One push at a time per clone. Anything else leaves a note for the next session start with the
command that finishes it; nothing is forced, ever. A wiki without a remote works on its own: then
there is nothing to push and nothing is noted. `upkeep: {push: false}` in leanwiki.yaml switches
pushing off.
"""

import fcntl
import os
import subprocess
import sys
from pathlib import Path

from . import config as C
from . import records as R
from . import upkeep as U
from . import write as W

KEY = 'push'
FIX = 'python3 .leanwiki/lw.py push'


def _out(cfg, *args):
    res = R.git(cfg.root, *args)
    return res.returncode, (res.stdout + res.stderr).decode('utf-8', 'replace').strip()


def main(cfg: C.Config, background: bool = False, quiet: bool = False) -> int:
    if not cfg.push:
        return 0
    code, upstream = _out(cfg, 'rev-parse', '--abbrev-ref', '--symbolic-full-name', '@{u}')
    if code != 0:
        if _out(cfg, 'remote')[1]:
            U.set_note(cfg, KEY, 'the branch has no upstream, so nothing was pushed',
                       'git push -u origin <branch>, once; afterwards the upkeep pushes by itself')
        return 0
    if background:
        log = W.local_dir(cfg) / 'push.log'
        with open(log, 'a') as fh:
            subprocess.Popen([sys.executable, str(cfg.path(f'{C.ENGINE_DIR}/lw.py')), 'push', '--quiet'], cwd=cfg.root,
                             stdout=fh, stderr=fh, stdin=subprocess.DEVNULL, start_new_session=True,
                             env=R.git_env(cfg.root))
        return 0
    with open(W.local_dir(cfg) / 'push.lock', 'a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return 0            # another push is running; it pushes this commit too
        why = U.busy(cfg)
        if why:
            U.set_note(cfg, KEY, f'{why} is in progress, so nothing was pushed', f'finish it, then: {FIX}')
            return 0
        remote = upstream.split('/', 1)[0]
        code, out = _out(cfg, 'fetch', '--quiet', remote)
        if code != 0:
            U.set_note(cfg, KEY, f'fetching {remote} failed: {out.splitlines()[-1] if out else "no reason given"}',
                       f'check the network and access, then: {FIX}')
            return 1
        behind = _out(cfg, 'rev-list', '--count', 'HEAD..@{u}')[1]
        ahead = _out(cfg, 'rev-list', '--count', '@{u}..HEAD')[1]
        if ahead == '0':
            U.clear_note(cfg, KEY)
            return 0
        if behind != '0':
            if _out(cfg, 'diff', '--quiet', 'HEAD')[0] != 0:
                U.set_note(cfg, KEY, f'{remote} has new commits and this clone has uncommitted changes, so it did not '
                                     f'rebase', f'commit or stash the changes, then: {FIX}')
                return 0
            if _out(cfg, 'rev-list', '--merges', '--count', '@{u}..HEAD')[1] != '0':
                U.set_note(cfg, KEY, 'the commits to push include a merge, which a rebase would flatten',
                           'git pull --rebase=merges, check, then: git push')
                return 0
            env = dict(os.environ, LEANWIKI_POSTCOMMIT='1')
            res = subprocess.run(['git', 'rebase', '--quiet', '@{u}'], cwd=cfg.root, capture_output=True, env=env)
            if res.returncode != 0:
                subprocess.run(['git', 'rebase', '--abort'], cwd=cfg.root, capture_output=True, env=env)
                U.set_note(cfg, KEY, f'rebasing onto {upstream} conflicted, so it was undone and nothing was pushed',
                           'git pull --rebase; a conflict in a generated file is solved with `lw.py generate`, '
                           'a conflict in the ledger by keeping both sides\' lines; then git push')
                return 1
            # The generated files kept one side while rebasing: render them from the merged records.
            from . import upkeep as UK
            UK.main(cfg, commit=True, quiet=True)
        code, out = _out(cfg, 'push', '--quiet', remote, 'HEAD')
        if code != 0:
            U.set_note(cfg, KEY, f'the push was refused: {out.splitlines()[-1] if out else "no reason given"}',
                       f'check, then: {FIX}')
            return 1
        U.clear_note(cfg, KEY)
        if not quiet:
            print(f'pushed {ahead} commit(s) to {upstream}')
    return 0
