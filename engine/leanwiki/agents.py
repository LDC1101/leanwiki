"""Running an agent without a person: the benchmark's answers and the weekly review's two steps.

The command is `agent` in leanwiki.yaml (default: Claude Code headless). {prompt} becomes the task,
{settings} the path of a permission file written for this run: an allowlist with absolute paths,
and deny rules for everything outward-facing. Headless agents never run with permissions skipped.
"""

import json
import subprocess
import time
from pathlib import Path
from typing import Optional

from . import config as C
from . import write as W

READ_TOOLS = ['Read', 'Grep', 'Glob']
DENY = ['WebFetch', 'WebSearch', 'Bash(git push:*)', 'Bash(git reset:*)', 'Bash(git clean:*)', 'Bash(rm:*)',
        'Bash(curl:*)', 'Bash(wget:*)', 'Bash(ssh:*)', 'Bash(scp:*)']


def settings(cfg: C.Config, name: str, allow: list, edit: Optional[list] = None) -> Path:
    """Write the permission file for one job and return its path. Paths are absolute (`//…`):
    a relative rule would resolve from the settings file's folder, not the repo."""
    root = cfg.root.as_posix()
    rules = list(allow) + [f'Edit(/{root}/{p})' for p in (edit or [])]   # Edit rules cover every file-editing tool
    path = W.local_dir(cfg) / f'{name}-settings.json'
    path.write_text(json.dumps({'permissions': {'allow': rules, 'deny': DENY}}, indent=1), encoding='utf-8')
    return path


def command(cfg: C.Config, prompt: str, settings_path: Path) -> list:
    return [part.replace('{prompt}', prompt).replace('{settings}', str(settings_path)) for part in cfg.agent]


def run(cfg: C.Config, prompt: str, settings_path: Path, cwd: Optional[Path] = None,
        timeout: int = 3600, measure: bool = False) -> dict:
    """{'output', 'code', 'seconds'} for one agent run. A missing agent command is code 127.
    With `measure`, and Claude Code as the agent, the run reports what it cost as well: tokens read
    and written, turns, cost."""
    start = time.time()
    cmd = command(cfg, prompt, settings_path)
    json_out = measure and Path(cmd[0]).name == 'claude' and '--output-format' in cmd
    if json_out:
        cmd[cmd.index('--output-format') + 1] = 'json'
    try:
        out = subprocess.run(cmd, cwd=cwd or cfg.root, capture_output=True, text=True, timeout=timeout)
        res = {'output': out.stdout.strip(), 'error': out.stderr.strip()[-2000:], 'code': out.returncode,
               'seconds': round(time.time() - start, 1)}
        if json_out:
            try:
                data = json.loads(out.stdout)
                u = data.get('usage') or {}
                res.update(output=str(data.get('result') or ''), turns=data.get('num_turns'),
                           cost_usd=data.get('total_cost_usd'),
                           tokens_in=(u.get('input_tokens') or 0) + (u.get('cache_read_input_tokens') or 0)
                           + (u.get('cache_creation_input_tokens') or 0),
                           tokens_out=u.get('output_tokens'))
            except ValueError:
                pass
        return res
    except FileNotFoundError:
        return {'output': '', 'error': f'agent command not found: {cfg.agent[0]}', 'code': 127, 'seconds': 0}
    except subprocess.TimeoutExpired:
        return {'output': '', 'error': f'agent ran over {timeout} s', 'code': 124,
                'seconds': round(time.time() - start, 1)}
