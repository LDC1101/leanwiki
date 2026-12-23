"""What a repo's agents read, and what is too heavy for git: the survey before a setup or a migration.

    lw.py scan [REPO]        works in any git repo, set up or not

It lists the Markdown files by size, marks the ones every session loads (CLAUDE.md, AGENTS.md and
what they import with @path), and the tracked files that belong in a storage folder beside the
repo: binaries (spreadsheets, decks, images, video, archives) and anything over HEAVY_MB. It
changes nothing.
"""

import re
from pathlib import Path

from . import records as R

HEAVY_MB = 1.0
BINARY = {'.xlsx', '.xls', '.pptx', '.ppt', '.key', '.numbers', '.docx', '.doc', '.pdf', '.png', '.jpg', '.jpeg',
          '.gif', '.webp', '.heic', '.psd', '.ai', '.sketch', '.fig', '.mp4', '.mov', '.avi', '.mkv', '.mp3', '.wav',
          '.zip', '.tar', '.gz', '.7z', '.dmg', '.iso'}
IMPORT = re.compile(r'(?m)^\s*@([^\s]+\.md)\s*$')
ENTRY = ('CLAUDE.md', 'AGENTS.md', '.claude/CLAUDE.md')


def loaded(root: Path) -> list:
    out, todo = [], [p for p in ENTRY if (root / p).is_file()]
    while todo:
        rel = todo.pop(0)
        if rel in out:
            continue
        out.append(rel)
        try:
            text = (root / rel).read_text(encoding='utf-8', errors='replace')
        except OSError:
            continue
        base = (root / rel).parent
        for imp in IMPORT.findall(text):
            target = (base / imp).resolve() if not imp.startswith('/') else Path(imp)
            try:
                todo.append(target.relative_to(root.resolve()).as_posix())
            except ValueError:
                pass
    return out


def hook_commands(root: Path) -> list:
    """The commands of the repo's SessionStart hooks (Claude Code): their output is loaded too."""
    import json
    out = []
    for name in ('settings.json', 'settings.local.json'):
        try:
            data = json.loads((root / '.claude' / name).read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        for group in (data.get('hooks') or {}).get('SessionStart') or []:
            for h in group.get('hooks') or []:
                if h.get('command') and 'leanwiki' not in h['command'] and '.leanwiki' not in h['command']:
                    out.append(h['command'])
    return out


def hook_files(root: Path) -> list:
    """Tracked files a SessionStart hook prints, as far as its command (or the script it runs) names them."""
    names = []
    for cmd in hook_commands(root):
        text = cmd
        plain = cmd.replace('${CLAUDE_PROJECT_DIR}', '').replace('$CLAUDE_PROJECT_DIR', '').replace('"', '')
        for word in re.findall(r'[\w./-]+\.(?:sh|py)', plain):
            path = root / word.lstrip('/')
            if path.is_file():
                text += '\n' + path.read_text(encoding='utf-8', errors='replace')
        names += re.findall(r'(?<![\w/.-])((?:[\w-]+/)*[\w.-]+\.md)\b', text)
    return [n for n in dict.fromkeys(names) if (root / n).is_file()]


def main(target: str = '.') -> int:
    out = R.git(Path(target).resolve(), 'rev-parse', '--show-toplevel')
    if out.returncode != 0:
        print(f'{target} is not a git repo')
        return 1
    root = Path(out.stdout.decode().strip())
    files = R.git(root, 'ls-files', '-z').stdout.decode('utf-8', 'replace').split('\0')
    files = [f for f in files if f and (root / f).is_file()]
    start = loaded(root)
    md = sorted(((f, (root / f).stat().st_size) for f in files if f.endswith('.md')), key=lambda x: -x[1])
    total = sum(s for f, s in md if f in start)
    hooked = hook_files(root)
    hook_kb = sum((root / f).stat().st_size for f in hooked if f not in start) / 1024
    print(f'Loaded by every session: {(total / 1024) + hook_kb:.1f} KB in {len(set(start) | set(hooked))} file(s)')
    for f in start:
        size = (root / f).stat().st_size if (root / f).is_file() else 0
        print(f'  {size / 1024:7.1f} KB  {f}')
    for f in hooked:
        if f not in start:
            print(f'  {(root / f).stat().st_size / 1024:7.1f} KB  {f}   (printed by a SessionStart hook)')
    for cmd in hook_commands(root) if not hooked else []:
        if True:
            print(f'  ?          a SessionStart hook runs `{cmd[:90]}`: its output is loaded too')
    print(f'\nMarkdown files: {len(md)}, {sum(s for _, s in md) / 1024:.0f} KB. The largest:')
    for f, s in md[:15]:
        print(f'  {s / 1024:7.1f} KB  {f}' + ('   (loaded at start)' if f in start else ''))
    heavy = sorted(((f, (root / f).stat().st_size) for f in files
                    if Path(f).suffix.lower() in BINARY or (root / f).stat().st_size > HEAVY_MB * 1024 * 1024),
                   key=lambda x: -x[1])
    if heavy:
        print(f'\nHeavy files in git, candidates for a storage folder: {len(heavy)}, '
              f'{sum(s for _, s in heavy) / 1024 / 1024:.1f} MB')
        for f, s in heavy[:20]:
            print(f'  {s / 1024 / 1024:7.2f} MB  {f}')
    else:
        print('\nNo heavy files in git.')
    return 0
