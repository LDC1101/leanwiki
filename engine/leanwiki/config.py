"""Where a LeanWiki lives and how it is set up: `leanwiki.yaml` at the repo root.

The file paths of the wiki itself are fixed, so every LeanWiki looks the same to an agent:

    knowledge/<domain>/<id>.md            a current record
    knowledge/<domain>/closed/<id>.md     a closed one (superseded, retired, promoted)
    knowledge/ledger.jsonl                every write, append-only
    knowledge/MEMORY.md                   the index every session loads (generated)
    knowledge/INDEX.md                    every current record, one line each (generated)
    knowledge/HISTORY.md                  every closed record (generated)
    STATE.md                              the state page every session loads (generated)
    .leanwiki/                            the engine, copied in by `init`

What differs between projects is the configuration: the domains (each optionally with a
hand-written document that carries the domain's generated block), the owners whose word settles
a question, the storage folder for heavy files, the budgets, and which files the search covers.
"""

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import yaml

CONFIG_NAME = 'leanwiki.yaml'
ENGINE_DIR = '.leanwiki'
KNOWLEDGE = 'knowledge'
LEDGER = 'knowledge/ledger.jsonl'
MEMORY = 'knowledge/MEMORY.md'
INDEX = 'knowledge/INDEX.md'
HISTORY = 'knowledge/HISTORY.md'
STATE = 'STATE.md'
TASKS = 'tasks'
TASKS_VIEW = 'tasks/TASKS.md'
DECISIONS = 'decisions'
DECISIONS_VIEW = 'decisions/INDEX.md'
FACTS = 'facts.yaml'
FACTS_RETIRED = 'facts-retired.yaml'
REVIEWS = 'reviews'
EVAL = 'eval/questions.yaml'
GENERATED = (MEMORY, INDEX, HISTORY, STATE, TASKS_VIEW, DECISIONS_VIEW)
# How the engine runs an agent without a person (the benchmark, the weekly review). {prompt} is the task,
# {settings} a permission file the engine writes per job (an allowlist with absolute paths).
DEFAULT_AGENT = ['claude', '-p', '{prompt}', '--output-format', 'text', '--settings', '{settings}',
                 '--permission-mode', 'dontAsk']

DOMAIN_ID = re.compile(r'^[a-z][a-z0-9]*$')
OWNER_ID = re.compile(r'^[a-z0-9-]{2,20}$')

# KB. `domain_doc` applies to every domain document, `startup_total` to the sum of the files
# every session loads at its start (`startup`). A path may carry its own limit.
DEFAULT_BUDGETS = {MEMORY: 40.0, STATE: 15.0, 'domain_doc': 40.0, 'startup_total': 60.0}
DEFAULT_STARTUP = ['CLAUDE.md', MEMORY, STATE]
DEFAULT_SEARCH = {'live': ['**/*.md'], 'history': ['**/*-history.md', '**/archive/**/*.md']}


class ConfigError(Exception):
    """leanwiki.yaml is missing or says something the engine cannot use."""


@dataclass(frozen=True)
class Domain:
    id: str
    title: str
    doc: Optional[str] = None       # a hand-written file that carries this domain's generated block


@dataclass
class Config:
    root: Path
    name: str
    domains: list
    owners: list = field(default_factory=list)
    storage: Optional[Path] = None
    budgets: dict = field(default_factory=dict)
    startup: list = field(default_factory=list)
    search: dict = field(default_factory=dict)
    agent: list = field(default_factory=lambda: list(DEFAULT_AGENT))
    alert: Optional[str] = None
    push: bool = True
    jobs: dict = field(default_factory=dict)

    def path(self, rel: str) -> Path:
        return self.root / rel

    @property
    def domain_ids(self) -> list:
        return [d.id for d in self.domains]

    def domain(self, did: str) -> Optional[Domain]:
        return next((d for d in self.domains if d.id == did), None)

    def title(self, did: str) -> str:
        d = self.domain(did)
        return d.title if d else did

    def order(self, did: str) -> int:
        ids = self.domain_ids
        return ids.index(did) if did in ids else len(ids)

    def budget(self, key: str) -> Optional[float]:
        if key in self.budgets:
            return float(self.budgets[key])
        if key in DEFAULT_BUDGETS:
            return DEFAULT_BUDGETS[key]
        if any(d.doc == key for d in self.domains):
            return float(self.budgets.get('domain_doc', DEFAULT_BUDGETS['domain_doc']))
        return None


def find_root(start: Optional[Path] = None) -> Path:
    """The folder holding leanwiki.yaml: LEANWIKI_ROOT if set, else the nearest one upwards."""
    env = os.environ.get('LEANWIKI_ROOT')
    if env:
        return Path(env).expanduser().resolve()
    here = Path(start or os.getcwd()).resolve()
    for d in (here, *here.parents):
        if (d / CONFIG_NAME).is_file():
            return d
    raise ConfigError(f'no {CONFIG_NAME} in {here} or any folder above it; set the wiki up with '
                      f'`python3 <leanwiki checkout>/engine/lw.py init <repo>`')


def _list_of_str(value, where: str) -> list:
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(x, str) and x.strip() for x in value):
        raise ConfigError(f'{CONFIG_NAME}: `{where}` must be a list of strings')
    return [x.strip() for x in value]


def parse(data: dict, root: Path) -> Config:
    if not isinstance(data, dict):
        raise ConfigError(f'{CONFIG_NAME} is not a mapping')
    name = str(data.get('name') or root.name).strip()

    raw = data.get('domains')
    if not isinstance(raw, list) or not raw:
        raise ConfigError(f'{CONFIG_NAME}: `domains` must list at least one domain')
    domains, seen = [], set()
    for i, d in enumerate(raw):
        if isinstance(d, str):
            d = {'id': d}
        if not isinstance(d, dict) or not isinstance(d.get('id'), str):
            raise ConfigError(f'{CONFIG_NAME}: domains[{i}] needs an `id`')
        did = d['id'].strip()
        if not DOMAIN_ID.match(did):
            raise ConfigError(f'{CONFIG_NAME}: domain id {did!r} must be one lowercase word '
                              f'(letters and digits, starting with a letter)')
        if did in seen:
            raise ConfigError(f'{CONFIG_NAME}: domain {did!r} is listed twice')
        seen.add(did)
        doc = d.get('doc')
        if doc is not None:
            doc = str(doc).strip()
            if (not doc.endswith('.md') or doc.startswith(('/', '~')) or '..' in Path(doc).parts
                    or doc in GENERATED or doc.startswith(KNOWLEDGE + '/')):
                raise ConfigError(f'{CONFIG_NAME}: the doc of domain {did!r} must be a Markdown file '
                                  f'inside the repo, outside knowledge/, and not a generated file')
        domains.append(Domain(id=did, title=str(d.get('title') or did.capitalize()).strip(), doc=doc))

    owners = [o.lower() for o in _list_of_str(data.get('owners'), 'owners')]
    for o in owners:
        if not OWNER_ID.match(o):
            raise ConfigError(f'{CONFIG_NAME}: owner {o!r} must be 2 to 20 lowercase letters, digits '
                              f'or hyphens (initials work: `ab`)')

    storage = data.get('storage')
    if storage is not None:
        storage = Path(str(storage)).expanduser()
        storage = (storage if storage.is_absolute() else root / storage).resolve()

    budgets = data.get('budgets') or {}
    if not isinstance(budgets, dict):
        raise ConfigError(f'{CONFIG_NAME}: `budgets` must map a file or a budget name to KB')
    for k, v in budgets.items():
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v <= 0:
            raise ConfigError(f'{CONFIG_NAME}: budget `{k}` must be a positive number of KB')

    startup = _list_of_str(data.get('startup'), 'startup') if 'startup' in data else list(DEFAULT_STARTUP)
    search = data.get('search') or {}
    if not isinstance(search, dict):
        raise ConfigError(f'{CONFIG_NAME}: `search` must have `live` and `history` lists')
    search = {k: _list_of_str(search.get(k), f'search.{k}') if k in search else list(v)
              for k, v in DEFAULT_SEARCH.items()}
    agent = data.get('agent', DEFAULT_AGENT)
    if not isinstance(agent, list) or not agent or not all(isinstance(x, str) for x in agent) \
            or not any('{prompt}' in x for x in agent):
        raise ConfigError(f'{CONFIG_NAME}: `agent` must be the command that runs an agent, as a list of strings, '
                          f'one of them holding {{prompt}} (default: {DEFAULT_AGENT})')
    alert = data.get('alert')
    if alert is not None and (not isinstance(alert, str) or not alert.strip()):
        raise ConfigError(f'{CONFIG_NAME}: `alert` must be a shell command that reads the message on stdin')
    upkeep = data.get('upkeep') or {}
    if not isinstance(upkeep, dict) or not isinstance(upkeep.get('push', True), bool):
        raise ConfigError(f'{CONFIG_NAME}: `upkeep.push` must be true or false')
    jobs = data.get('jobs') or {}
    if not isinstance(jobs, dict) or not all(
            re.match(r'^[a-z0-9-]+$', str(k)) and isinstance(v, dict) and isinstance(v.get('every_hours', 24), (int, float))
            for k, v in jobs.items()):
        raise ConfigError(f'{CONFIG_NAME}: `jobs` maps a job name (lowercase, hyphens) to {{every_hours: N}}')
    return Config(root=root, name=name, domains=domains, owners=owners, storage=storage,
                  budgets=dict(budgets), startup=startup, search=search, agent=list(agent),
                  alert=alert.strip() if alert else None, push=upkeep.get('push', True), jobs=dict(jobs))


def load(root: Optional[Path] = None) -> Config:
    root = Path(root).resolve() if root else find_root()
    path = root / CONFIG_NAME
    try:
        data = yaml.safe_load(path.read_text(encoding='utf-8')) or {}
    except OSError as e:
        raise ConfigError(f'{path} cannot be read ({e.strerror})') from None
    except yaml.YAMLError as e:
        raise ConfigError(f'{path} is not valid YAML ({e})') from None
    return parse(data, root)
