"""PreToolUse hook: refuse an agent's edit of a generated file, or of a generated block.

A generated view starts with `<!-- generated:knowledge … -->` or `<!-- generated:state … -->`, and a
domain document carries a block between `<!-- generated:current … -->` and
`<!-- /generated:current -->`. All of it is rewritten from the records, so a hand edit is lost and
fails the gate. Refusing it at the moment of the edit tells the agent where the change belongs.

Reads the hook payload on stdin. Allows anything it cannot judge (no path, an unreadable file, a
malformed payload): this guard must never block unrelated work.
"""

import json
import sys
from pathlib import Path

from . import views as V

TOOLS = {'Edit', 'Write', 'MultiEdit', 'NotebookEdit'}

REASON = ('{path} is generated from the records in knowledge/ and rewritten after every write; a hand '
          'edit would be lost and fails the gate. Change the record instead: `{cmd} similar "<text>"` finds '
          'it, then `{cmd} add | supersede <id> | confirm <id> | retire <id>` (each entry in the view ends '
          'with its id as <!--id-->). The view follows by itself.')

BLOCK_REASON = ('{path} carries a generated block (between `<!-- generated:current … -->` and '
                '`<!-- /generated:current -->`), rewritten from the records after every write. This edit '
                'touches it, so it would be lost and fails the gate. Change the record instead '
                '(`{cmd} similar "<text>"`, then add, supersede, confirm or retire). Everything outside the '
                'block is hand-written and may be edited as usual.')


def _span(text: str):
    m = V.BLOCK_START_RE.search(text)
    if not m:
        return None
    end = text.find(V.BLOCK_END, m.end())
    return m.start(), (end + len(V.BLOCK_END)) if end != -1 else len(text)


def touches_block(text: str, tool: str, inp: dict) -> bool:
    span = _span(text)
    if span is None:
        return False
    a, b = span
    if tool == 'Write':
        new = inp.get('content') or ''
        ns = _span(new)
        return ns is None or new[ns[0]:ns[1]] != text[a:b]
    for e in inp.get('edits') or [inp]:
        old = e.get('old_string') or ''
        if not old:
            continue
        if e.get('replace_all'):
            starts, i = [], text.find(old)
            while i != -1:
                starts.append(i)
                i = text.find(old, i + 1)
        else:
            starts = [text.find(old)] if text.find(old) != -1 else []
        if any(i < b and i + len(old) > a for i in starts):
            return True
    return False


def deny(reason: str) -> int:
    print(json.dumps({'hookSpecificOutput': {'hookEventName': 'PreToolUse', 'permissionDecision': 'deny',
                                             'permissionDecisionReason': reason}}))
    return 0


def main(stdin=None) -> int:
    try:
        payload = json.load(stdin or sys.stdin)
    except (json.JSONDecodeError, ValueError):
        return 0
    if not isinstance(payload, dict) or payload.get('tool_name') not in TOOLS:
        return 0
    inp = payload.get('tool_input') or {}
    path = inp.get('file_path') or inp.get('notebook_path')
    if not path:
        return 0
    try:
        text = Path(path).read_text(encoding='utf-8', errors='ignore')
    except OSError:
        return 0
    if V.MARKER_RE.search(text[:300]):
        return deny(REASON.format(path=path, cmd=V.CMD))
    if touches_block(text, payload.get('tool_name'), inp):
        return deny(BLOCK_REASON.format(path=path, cmd=V.CMD))
    return 0
