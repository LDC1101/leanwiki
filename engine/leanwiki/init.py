"""Set a repo up as a LeanWiki, or refresh the engine in one that is.

    python3 <leanwiki checkout>/engine/lw.py init <repo> --domains product,sales --owners ab,cd
    python3 .leanwiki/lw.py init --hooks          in a fresh clone: install the git hooks only

What it does, each step only when it is not done yet:
    0. before it changes anything in a repo that is not a LeanWiki yet, it copies the whole folder,
       git history and uncommitted files included, to <repo>-before-leanwiki-<time> beside it.
       If anything goes wrong, that copy is the project as it was. There is no switch to skip it.
    1. copies the engine into <repo>/.leanwiki/ (the gate and the upkeep run for every committer,
       with or without an agent, so the engine lives in the repo, not in a plugin folder)
    2. writes leanwiki.yaml from the arguments, or keeps the one that is there
    3. creates knowledge/ with the ledger, and every view
    4. points git at the engine's hooks (core.hooksPath): the gate before every commit, the upkeep
       after it
    5. adds three Claude Code hooks to .claude/settings.json: the guard against hand edits of a
       generated file, regeneration at the end of every turn, the brief at session start
    6. writes a short block into CLAUDE.md that loads the index and the state page and says how
       to write, search and resolve

It never overwrites what a person wrote: an existing leanwiki.yaml is kept, the CLAUDE.md block is
replaced only between its own markers, and settings are merged, not replaced.
"""

import json
import shutil
from datetime import datetime
from pathlib import Path
from typing import Optional

import yaml

from . import __version__
from . import config as C
from . import records as R
from . import views as V

ENGINE = Path(__file__).resolve().parent            # the package being run
START, END = '<!-- leanwiki:start -->', '<!-- leanwiki:end -->'
HOOK_CMD = 'python3 "$CLAUDE_PROJECT_DIR/.leanwiki/lw.py"'


class SetupError(Exception):
    pass


def repo_root(target: Path) -> Path:
    out = R.git(target, 'rev-parse', '--show-toplevel')
    if out.returncode != 0:
        raise SetupError(f'{target} is not a git repo; a LeanWiki lives in one (run `git init` first)')
    return Path(out.stdout.decode().strip()).resolve()


def backup(root: Path, where: Optional[str] = None) -> Path:
    """A full copy of the repo before the first setup: every file, the .git folder, uncommitted
    and ignored files too. Refuses rather than overwrite anything."""
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
    parent = Path(where).expanduser().resolve() if where else root.parent
    dst = parent / f'{root.name}-before-leanwiki-{stamp}'
    if dst.exists():
        raise SetupError(f'{dst} exists already; wait a second and run init again')
    try:
        dst.relative_to(root)
        raise SetupError('the backup cannot go inside the repo it copies; pass --backup-to with a folder outside it')
    except ValueError:
        pass
    parent.mkdir(parents=True, exist_ok=True)
    try:
        shutil.copytree(root, dst, symlinks=True)
    except (OSError, shutil.Error) as e:
        raise SetupError(f'the backup copy failed ({e}); nothing in the repo was changed') from None
    return dst


def copy_engine(root: Path) -> bool:
    dst = root / C.ENGINE_DIR
    if (dst / 'leanwiki').resolve() == ENGINE:
        return False                                 # running from the repo's own copy
    dst.mkdir(exist_ok=True)
    ignore = shutil.ignore_patterns('__pycache__', '*.pyc')
    if (dst / 'leanwiki').exists():
        shutil.rmtree(dst / 'leanwiki')              # the engine copy is the engine's own, never hand-written
    shutil.copytree(ENGINE, dst / 'leanwiki', ignore=ignore)
    shutil.copyfile(ENGINE.parent / 'lw.py', dst / 'lw.py')
    shutil.copytree(ENGINE.parent / 'githooks', dst / 'githooks', ignore=ignore, dirs_exist_ok=True)
    for hook in (dst / 'githooks').iterdir():
        hook.chmod(0o755)
    (dst / '.gitignore').write_text('__pycache__/\n*.pyc\n', encoding='utf-8')
    (dst / 'VERSION').write_text(__version__ + '\n', encoding='utf-8')
    return True


def write_config(root: Path, name: Optional[str], domains: list, owners: list, storage: Optional[str]) -> bool:
    path = root / C.CONFIG_NAME
    if path.exists():
        C.load(root)                                 # keep it, but only if it is valid
        return False
    if not domains:
        raise SetupError('name the domains this project knows about: --domains product,sales,operations')
    data = {'name': name or root.name,
            'domains': [{'id': d, 'title': d.capitalize()} for d in domains],
            'owners': owners}
    if storage:
        data['storage'] = storage
    data['budgets'] = dict(C.DEFAULT_BUDGETS)
    head = ('# LeanWiki configuration. Domains: a record\'s first domain is its folder, knowledge/<domain>/; give a\n'
            '# domain a `doc:` (a Markdown file) to get a hand-written document with a generated block of its records.\n'
            '# Owners: the people whose word settles a question (`said: AB, 2026-12-20`). Storage: the folder\n'
            '# beside the repo for heavy files, named in records as `storage:<path>`. Budgets in KB.\n')
    text = head + yaml.safe_dump(data, sort_keys=False, allow_unicode=True)
    C.parse(yaml.safe_load(text), root)              # never write a config the engine would refuse
    path.write_text(text, encoding='utf-8')
    return True


def install_git_hooks(root: Path) -> str:
    want = f'{C.ENGINE_DIR}/githooks'
    have = R.git(root, 'config', '--get', 'core.hooksPath').stdout.decode().strip()
    if have == want:
        return 'git hooks: already installed'
    if have:
        raise SetupError(f'this repo sends git to its own hooks folder ({have}); call '
                         f'{want}/pre-commit and {want}/post-commit from there instead')
    own = [h for h in ('pre-commit', 'post-commit') if (root / '.git' / 'hooks' / h).exists()]
    if own:
        raise SetupError(f'.git/hooks/ already holds {", ".join(own)}; pointing git at the LeanWiki hooks would '
                         f'switch them off. Call {want}/<hook> from them, or move them and run init again')
    R.git(root, 'config', 'core.hooksPath', want, check=True)
    return 'git hooks: installed (gate before every commit, upkeep after it)'


def install_claude_hooks(root: Path) -> str:
    path = root / '.claude' / 'settings.json'
    try:
        settings = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
    except json.JSONDecodeError as e:
        raise SetupError(f'.claude/settings.json does not parse ({e}); fix it, then run init again') from None
    hooks = settings.setdefault('hooks', {})
    wanted = {
        'PreToolUse': {'matcher': 'Edit|Write|MultiEdit|NotebookEdit',
                       'hooks': [{'type': 'command', 'command': f'{HOOK_CMD} guard'}]},
        'Stop': {'hooks': [{'type': 'command', 'command': f'{HOOK_CMD} generate --quiet'}]},
        'SessionStart': {'hooks': [{'type': 'command', 'command': f'{HOOK_CMD} brief'}]},
    }
    added = []
    for event, entry in wanted.items():
        groups = hooks.setdefault(event, [])
        if any('.leanwiki/lw.py' in h.get('command', '') for g in groups for h in g.get('hooks', [])):
            continue
        groups.append(entry)
        added.append(event)
    if added:
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(settings, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
        return f'Claude Code hooks: added {", ".join(added)}'
    return 'Claude Code hooks: already there'


def instructions(cfg: C.Config) -> str:
    owners = ', '.join(o.upper() for o in cfg.owners) or 'none named'
    storage = ('\n- Heavy files live in the storage folder, named as `storage:<path>`; open one only when a task needs it.'
               if cfg.storage else '')
    return f"""{START}
## Knowledge (LeanWiki)

@{C.MEMORY}
@{C.STATE}

What this project knows is in records, `knowledge/<domain>/<id>.md`, one claim each; the two files above are generated from them, so change a record, never a generated file. Domains: {', '.join(cfg.domain_ids)}. Owners: {owners}.

- Before writing: `{V.CMD} similar "<claim>"`. Then `add --title "<claim>" --domain <d> --source <src> --body "…"`, `supersede <id>`, `confirm <id>` or `retire <id> --why … --evidence <src>`. A source is a tracked file or `said: <who>, <date>`, `mail:`, `url:`, `commit:`.
- Not in the loaded files is not an answer: `{V.CMD} search "<words>"` covers current and closed records.
- A new fact that contradicts a record is resolved now (supersede or retire); if unclear, ask an owner. Never leave both current.
- Tasks: `task add --done-when "file: …"` (or `commit:`, `decision:`, `said:`). Decisions: `decide`. Numbers: `fact set`; never removed without a replacement.{storage}
{END}
"""


def write_instructions(root: Path, cfg: C.Config) -> str:
    path = root / 'CLAUDE.md'
    block = instructions(cfg)
    text = path.read_text(encoding='utf-8') if path.exists() else ''
    if START in text and END in text:
        a, b = text.index(START), text.index(END) + len(END)
        new = text[:a] + block.rstrip('\n') + text[b:]
    else:
        new = (text.rstrip('\n') + '\n\n' if text.strip() else '') + block
    if new == text:
        return 'CLAUDE.md: block up to date'
    path.write_text(new, encoding='utf-8')
    return 'CLAUDE.md: block written'


def readme(cfg: C.Config) -> str:
    return f"""# knowledge/

The records of {cfg.name}'s LeanWiki: one file per claim, `knowledge/<domain>/<id>.md`, closed ones in `knowledge/<domain>/closed/`. Written only through `{V.CMD}`; `knowledge/ledger.jsonl` logs every write. `MEMORY.md`, `INDEX.md` and `HISTORY.md` here are generated from the records.
"""


def main(target: Optional[str], *, name: Optional[str] = None, domains: Optional[list] = None,
         owners: Optional[list] = None, storage: Optional[str] = None, hooks_only: bool = False,
         backup_to: Optional[str] = None) -> int:
    try:
        root = repo_root(Path(target or '.').resolve())
        if hooks_only:
            print(install_git_hooks(root))
            from . import merge as MG
            MG.register(root)
            return 0
        done = []
        foreign = [rel for rel in C.GENERATED if (root / rel).is_file() and not V.MARKER_RE.search(
            (root / rel).read_text(encoding='utf-8', errors='replace')[:300])]
        if foreign:
            raise SetupError(f'{", ".join(foreign)} already exist{"s" if len(foreign) == 1 else ""} and LeanWiki did not '
                             f'write {"it" if len(foreign) == 1 else "them"}; setup would overwrite '
                             f'{"it" if len(foreign) == 1 else "them"} with a generated file. Rename or move '
                             f'{"it" if len(foreign) == 1 else "them"} first (a migration can turn the content into records). '
                             f'Nothing was changed')
        if not (root / C.CONFIG_NAME).exists():
            if not domains:
                raise SetupError('name the domains this project knows about: --domains product,sales,operations')
            copy = backup(root, backup_to)
            done.append(f'backup of the repo as it was: {copy} (delete it once you are happy with the setup)')
        if copy_engine(root):
            done.append(f'engine {__version__} copied to {C.ENGINE_DIR}/')
        if write_config(root, name, domains or [], owners or [], storage):
            done.append(f'{C.CONFIG_NAME} written')
        cfg = C.load(root)
        (root / C.KNOWLEDGE).mkdir(exist_ok=True)
        from . import ingest as IN
        if not (root / IN.INBOX).exists():
            IN.inbox(cfg)
            done.append(f'{IN.INBOX}/ made: drop files there and the next session turns them into Markdown')
        if not (root / C.LEDGER).exists():
            (root / C.LEDGER).write_text('', encoding='utf-8')
        if not (root / C.KNOWLEDGE / 'README.md').exists():
            (root / C.KNOWLEDGE / 'README.md').write_text(readme(cfg), encoding='utf-8')
        done.append(write_instructions(root, cfg))
        changed = V.write_all(cfg)
        if changed:
            done.append(f'views written: {", ".join(changed)}')
        from . import merge as MG
        done.append(MG.install(root, cfg))
        done.append(install_claude_hooks(root))
        done.append(install_git_hooks(root))
    except (SetupError, C.ConfigError) as e:
        print(f'init stopped: {e}')
        return 1
    for line in done:
        print(f'✓ {line}')
    print(f'\nNext: commit the files setup wrote (`git status` lists them; leave out work in progress of your '
          f'own), then write the first record with `{V.CMD} add`, or migrate an existing file into records.')
    return 0
