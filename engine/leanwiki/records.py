"""Records: one definition of a valid record for every reader.

A record is knowledge/<domain>/<id>.md (a closed one knowledge/<domain>/closed/<id>.md): YAML
frontmatter, then the claim in full. The writers, the views, the search and the gate all load and
validate through this module, so there is one answer to "is this record valid".

What is asserted for every record:
    it matches the schema, including the rules that depend on its status
    the id is the file name, and the file sits under knowledge/<first domain>/, in closed/ when closed
    ids are unique across domains; the body is not empty and holds one claim (at most 4 KB)
    dates are in order: first_seen ≤ last_confirmed ≤ closed_on ≤ today
    supersession is reciprocal, never self-referential, and every chain ends at a record
    a successor is not older than what it replaced
    at most one current record per `governs` key
    every `source` path is a tracked file; a `storage:` pointer resolves when the storage is there

Expiry (`review_after_days` past `last_confirmed`) is not a finding: a clock that blocks commits is
a gate people learn to bypass. It feeds the session start's list of what not to trust instead.
"""

import json
import math
import os
import re
import subprocess
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Optional

import yaml

from . import config as C
from . import schema as S

CLOSED_DIR = 'closed'
RECORD_MAX_BYTES = 4096
STATE_DAYS = 14          # a state record expires after this unless told otherwise
STATE_MAX_DAYS = 30      # and never later; `confirm` renews it
STATE_GRACE_DAYS = 7     # an expired state record is retired this long after its check-by day

TYPED_SOURCE = re.compile(r'^(?P<kind>commit|url|mail|said|storage):\s*(?P<ref>\S.*)$')
PATH_SOURCE = re.compile(r'^(?P<path>[^\s:#§]+)(?::\d+(?:-\d+)?)?(?:#\S+)?(?:\s+§\s+\S.*)?$')
SENTINEL = re.compile(r'^[A-Z][A-Z0-9_-]*\.md$')       # README.md and the like, never records
SAFE_DOMAIN = re.compile(r'^[a-z][a-z0-9]*$')
SAFE_ID = re.compile(r'^[a-z0-9]+(-[a-z0-9]+)*$')

FIELD_ORDER = ('id', 'title', 'domains', 'status', 'governs', 'supersedes', 'superseded_by',
               'promoted_to', 'authority', 'source', 'first_seen', 'last_confirmed',
               'closed_on', 'review_after_days', 'scope', 'migrated_from')
DATE_FIELDS = ('first_seen', 'last_confirmed', 'closed_on')


def today() -> date:
    """LEANWIKI_TODAY if set (to see what an exit would do next month), else the real day."""
    raw = os.environ.get('LEANWIKI_TODAY')
    return date.fromisoformat(raw) if raw else date.today()


# ── git ───────────────────────────────────────────────────────────────────────

def git_env(root: Path) -> dict:
    """The environment for a git call about `root`. Inside a git hook, git exports GIT_DIR and
    GIT_INDEX_FILE, which override the folder a command runs in: a question about another repo
    (a test's temporary wiki) would be answered by the repo whose hook is running. Keep them only
    when they belong to `root`."""
    env = dict(os.environ)
    gd = env.get('GIT_DIR')
    if gd:
        try:
            same = Path(gd).resolve() == (Path(root) / '.git').resolve()
        except OSError:
            same = False
        if not same:
            for k in [k for k in env if k.startswith('GIT_')]:
                env.pop(k)
    return env


def git(root: Path, *args, check: bool = False, data: Optional[bytes] = None):
    return subprocess.run(['git', *args], cwd=root, capture_output=True, input=data,
                          env=git_env(root), check=check, timeout=60)


def tracked_paths(root: Path, untracked: bool = False):
    """Every tracked file plus every folder above one, or None without git. With `untracked`,
    also the new files git would add: a writer may cite notes it created a minute ago, and the
    gate still wants them committed with the record."""
    args = ['ls-files', '-z'] + (['--cached', '--others', '--exclude-standard'] if untracked else [])
    try:
        out = git(root, *args)
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    files = [p for p in out.stdout.decode('utf-8', 'replace').split('\0') if p]
    seen = set(files)
    for f in files:
        parts = f.split('/')
        for i in range(1, len(parts)):
            seen.add('/'.join(parts[:i]))
    return seen


# ── reading ───────────────────────────────────────────────────────────────────

@dataclass
class Record:
    path: Path          # absolute
    rel: str            # relative to the repo root
    meta: dict          # frontmatter, dates as ISO strings
    body: str

    @property
    def id(self) -> str:
        return str(self.meta.get('id', ''))

    @property
    def status(self) -> str:
        return str(self.meta.get('status', ''))

    @property
    def domain(self) -> str:
        return str((self.meta.get('domains') or [''])[0])

    @property
    def title(self) -> str:
        return str(self.meta.get('title') or self.id)

    @property
    def scope(self) -> str:
        return str(self.meta.get('scope') or 'domain')

    def day(self, key: str) -> Optional[date]:
        v = self.meta.get(key)
        try:
            return date.fromisoformat(v) if isinstance(v, str) else None
        except ValueError:
            return None

    def supersedes(self) -> list:
        v = self.meta.get('supersedes') or []
        return [v] if isinstance(v, str) else list(v)

    def check_by(self) -> Optional[date]:
        """last_confirmed + review_after_days: the day it must be confirmed again."""
        days, conf = self.meta.get('review_after_days'), self.day('last_confirmed')
        if not S.TYPES['integer'](days) or not conf:
            return None
        return conf + timedelta(days=int(days))


def _jsonable(node):
    """YAML turns 2026-11-26 into a date; the schema speaks JSON, where it is a string."""
    if isinstance(node, (datetime, date)):
        return node.isoformat()
    if isinstance(node, dict):
        return {str(k): _jsonable(v) for k, v in node.items()}
    if isinstance(node, list):
        return [_jsonable(v) for v in node]
    return node


LOADER = getattr(yaml, 'CSafeLoader', yaml.SafeLoader)      # the C parser when PyYAML has it: ten times faster
_CACHE = {}                                                  # path -> (mtime_ns, size, meta, body)


def parse(text: str):
    """(meta, body) from a record file. Raises ValueError on a malformed header."""
    if not text.startswith('---\n'):
        raise ValueError('does not start with a `---` frontmatter line')
    end = text.find('\n---\n', 4)
    if end == -1:
        if text.endswith('\n---'):
            end = len(text) - 4
        else:
            raise ValueError('frontmatter is never closed with `---`')
    try:
        meta = yaml.load(text[4:end], Loader=LOADER) or {}
    except yaml.YAMLError as e:
        raise ValueError(f'frontmatter is not valid YAML ({e})') from None
    if not isinstance(meta, dict):
        raise ValueError('frontmatter is not a mapping')
    return _jsonable(meta), text[end + 5:].strip('\n')


def load(root: Path):
    """(records, problems) for the wiki at `root`. Never raises: a broken file is a problem."""
    base = Path(root) / C.KNOWLEDGE
    records, problems = [], []
    if not base.exists():
        return records, problems
    for path in sorted(base.rglob('*')):
        if path.is_dir():
            continue
        parts = path.relative_to(base).parts
        rel = path.relative_to(root).as_posix()
        if len(parts) == 1 or SENTINEL.match(path.name) or path.name.startswith('.'):
            continue                    # MEMORY.md, INDEX.md, HISTORY.md, ledger.jsonl, README.md
        deep = len(parts) == 3 and parts[1] == CLOSED_DIR
        if (len(parts) != 2 and not deep) or path.suffix != '.md':
            problems.append(f'{rel} is not where a record can live; records are '
                            f'knowledge/<domain>/<id>.md, closed ones knowledge/<domain>/'
                            f'{CLOSED_DIR}/<id>.md, nothing else')
            continue
        try:
            meta, body = parse_file(path)
        except (OSError, UnicodeDecodeError, ValueError) as e:
            problems.append(f'{rel}: {e}')
            continue
        records.append(Record(path=path, rel=rel, meta=meta, body=body))
    return records, problems


def parse_file(path: Path):
    """parse() of a file, cached by its modification time and size: a write reads the whole
    registry several times, and an unchanged file is parsed once."""
    st = path.stat()
    hit = _CACHE.get(path)
    if hit and hit[0] == st.st_mtime_ns and hit[1] == st.st_size:
        return dict(hit[2]), hit[3]
    meta, body = parse(path.read_text(encoding='utf-8'))
    _CACHE[path] = (st.st_mtime_ns, st.st_size, meta, body)
    return dict(meta), body


def record_rel(meta: dict) -> str:
    """Where a record lives. Refuses a domain or id that is not a plain slug before any path is
    built: a crafted value such as '../../x' would otherwise point a write outside knowledge/."""
    domain, rid = str((meta.get('domains') or [''])[0]), str(meta.get('id', ''))
    if not SAFE_DOMAIN.match(domain):
        raise ValueError(f'domain {domain!r} is not a plain lowercase word')
    if not SAFE_ID.match(rid):
        raise ValueError(f'id {rid!r} is not a kebab-case slug')
    sub = f'{CLOSED_DIR}/' if meta.get('status', 'current') != 'current' else ''
    return f'{C.KNOWLEDGE}/{domain}/{sub}{rid}.md'


def render_record(meta: dict, body: str, order: tuple = FIELD_ORDER, dates: tuple = DATE_FIELDS) -> str:
    """A record file (or a task, or a decision) with its fields in the canonical order: the one
    writer, so a file reads the same whoever wrote it."""
    lines = ['---']
    for k in order:
        if k not in meta:
            continue
        v = meta[k]
        if isinstance(v, list):
            if k == 'domains':
                lines.append(f'{k}: [{", ".join(v)}]')
            else:
                lines.append(f'{k}:')
                lines += [f'  - {json.dumps(x, ensure_ascii=False)}' for x in v]
        elif isinstance(v, bool) or v is None:
            continue
        elif isinstance(v, int) or k in dates:
            lines.append(f'{k}: {v}')
        else:
            lines.append(f'{k}: {json.dumps(v, ensure_ascii=False)}')
    lines += ['---', '', body.strip('\n'), '']
    return '\n'.join(lines)


def source_paths(r: Record) -> list:
    out = []
    for s in r.meta.get('source') or []:
        m = PATH_SOURCE.match(s) if isinstance(s, str) and not TYPED_SOURCE.match(s) else None
        if m:
            out.append(m.group('path').rstrip('/'))
    return out


def storage_target(cfg: C.Config, ref: str) -> Optional[Path]:
    """The file a `storage:` reference points at, or None when it would leave the storage folder."""
    if cfg.storage is None:
        return None
    target = (cfg.storage / ref.strip().lstrip('/')).resolve()
    try:
        target.relative_to(cfg.storage)
    except ValueError:
        return None
    return target


# ── checks ────────────────────────────────────────────────────────────────────

def _source_problem(ref: str, cfg: C.Config, tracked) -> Optional[str]:
    typed = TYPED_SOURCE.match(ref)
    if typed:
        kind, target = typed.group('kind'), typed.group('ref').strip()
        if kind == 'url' and not re.match(r'^https?://\S+$', target):
            return f'url source "{target}" is not an http(s) URL'
        if kind == 'commit' and not re.fullmatch(r'[0-9a-f]{7,40}', target):
            return f'commit source "{target}" is not a commit hash'
        if kind == 'storage':
            if cfg.storage is None:
                return f'storage source "{target}", but leanwiki.yaml names no storage folder'
            path = storage_target(cfg, target)
            if path is None:
                return f'storage source "{target}" points outside the storage folder'
            # A storage folder that is not synced to this machine is no evidence that a pointer is wrong.
            if cfg.storage.exists() and not path.exists():
                return f'storage source "{target}" does not exist in {cfg.storage}'
        return None
    m = PATH_SOURCE.match(ref)
    if not m:
        return f'source "{ref}" is neither a repo path nor a typed reference'
    path = m.group('path').rstrip('/')
    if tracked is not None:
        if path not in tracked:
            return (f'source "{path}" is not a tracked file; cite a tracked file, or a typed '
                    f'reference (said:, mail:, url:, commit:, storage:)')
    elif not (cfg.root / path).exists():
        return f'source "{path}" does not exist'
    return None


def _date_problems(r: Record, on: date) -> list:
    out = []
    first, conf, closed = r.day('first_seen'), r.day('last_confirmed'), r.day('closed_on')
    for key, d in (('first_seen', first), ('last_confirmed', conf), ('closed_on', closed)):
        if d and d > on:
            out.append(f'{key} {d} is in the future')
    if first and conf and conf < first:
        out.append(f'last_confirmed {conf} is before first_seen {first}')
    if first and closed and closed < first:
        out.append(f'closed_on {closed} is before first_seen {first}')
    if conf and closed and conf > closed:
        out.append(f'last_confirmed {conf} is after closed_on {closed}; a closed record cannot be confirmed')
    return out


def _supersession_problems(records: list) -> list:
    byid = {r.id: r for r in records}
    out = []
    for r in records:
        sb = r.meta.get('superseded_by')
        if sb:
            if sb == r.id:
                out.append(f'{r.id} is superseded_by itself')
            elif sb not in byid:
                out.append(f'{r.id} is superseded_by "{sb}", which is not a record')
            else:
                succ = byid[sb]
                if r.id not in succ.supersedes():
                    out.append(f'{r.id} says it is superseded_by "{sb}", but "{sb}" does not list it '
                               f'under supersedes; the link exists in one direction only')
                f_old, f_new = r.day('first_seen'), succ.day('first_seen')
                if f_old and f_new and f_new < f_old:
                    out.append(f'{sb} supersedes {r.id} but was first seen earlier ({f_new} < {f_old})')
                seen, cur = [r.id], sb
                while cur in byid and byid[cur].status == 'superseded':
                    if cur in seen:
                        out.append(f'supersession cycle: {" → ".join(seen + [cur])}')
                        break
                    seen.append(cur)
                    cur = byid[cur].meta.get('superseded_by')
                else:
                    if cur not in byid:
                        out.append(f'{r.id} starts a supersession chain ({" → ".join(seen)}) that '
                                   f'ends at "{cur}", which is not a record')
        for target in r.supersedes():
            if target == r.id:
                out.append(f'{r.id} supersedes itself')
            elif target not in byid:
                out.append(f'{r.id} supersedes "{target}", which is not a record')
            elif byid[target].meta.get('superseded_by') != r.id:
                out.append(f'{r.id} claims to supersede "{target}", but "{target}" does not name it '
                           f'as superseded_by; the back-link is missing')
    return out


def check_records(records: list, problems: list, cfg: C.Config, *, tracked='auto',
                  on: Optional[date] = None) -> list:
    """Findings (strings) for the records themselves."""
    on = on or today()
    findings = list(problems)
    rule = S.load('record', cfg.domain_ids)
    if tracked == 'auto':
        needs = any(not TYPED_SOURCE.match(s) for r in records
                    for s in (r.meta.get('source') or []) if isinstance(s, str))
        tracked = tracked_paths(cfg.root) if needs or any(r.meta.get('promoted_to') for r in records) else None

    ids = {}
    for r in records:
        findings += [f'{r.rel}: {e}' for e in S.validate(r.meta, rule)]
        if r.id and r.id != r.path.stem:
            findings.append(f'{r.rel}: id "{r.id}" is not the file name "{r.path.stem}"; the id is the file name')
        in_closed = r.path.parent.name == CLOSED_DIR
        home = r.path.parent.parent.name if in_closed else r.path.parent.name
        if r.status and in_closed != (r.status != 'current'):
            where = f'knowledge/<domain>/{CLOSED_DIR}/' if r.status != 'current' else 'knowledge/<domain>/, not closed/'
            findings.append(f'{r.rel}: a {r.status} record lives in {where}, so its path shows whether it holds')
        domains = r.meta.get('domains') or []
        if domains and isinstance(domains, list) and home != domains[0]:
            findings.append(f'{r.rel}: sits in knowledge/{home}/ but its first domain is "{domains[0]}"; '
                            f'the first domain is the folder')
        if not r.body.strip():
            findings.append(f'{r.rel}: the body is empty; a record holds its claim in full below the frontmatter')
        size = len(r.body.encode('utf-8'))
        if size > RECORD_MAX_BYTES:
            findings.append(f'{r.rel}: the body is {size / 1024:.1f} KB, over the {RECORD_MAX_BYTES // 1024} KB '
                            f'a record may hold; one record is one claim, so split it')
        ids.setdefault(r.id, []).append(r.rel)
        findings += [f'{r.rel}: {p}' for p in _date_problems(r, on)]
        for s in r.meta.get('source') or []:
            if isinstance(s, str):
                p = _source_problem(s, cfg, tracked)
                if p:
                    findings.append(f'{r.rel}: {p}')
        target = r.meta.get('promoted_to')
        if isinstance(target, str):
            missing = (target not in tracked) if tracked is not None else not (cfg.root / target).exists()
            if missing:
                findings.append(f'{r.rel}: promoted_to "{target}" is not a tracked file')

    for rid, rels in sorted(ids.items()):
        if rid and len(rels) > 1:
            findings.append(f'id "{rid}" is used by {len(rels)} records: {", ".join(rels)}; ids are unique')
    findings += _supersession_problems(records)

    by_key = {}
    for r in records:
        if r.status == 'current' and r.meta.get('governs'):
            by_key.setdefault(r.meta['governs'], []).append(r.id)
    for key, rids in sorted(by_key.items()):
        if len(rids) > 1:
            findings.append(f'{len(rids)} records are current for "{key}" at once: '
                            f'{", ".join(sorted(rids))}; supersede all but one')
    return findings


# ── queries ───────────────────────────────────────────────────────────────────

_WORD = re.compile(r'[^\W_]+', re.UNICODE)
STOP = {'the', 'a', 'an', 'and', 'or', 'of', 'to', 'in', 'is', 'are', 'for', 'on', 'at', 'by',
        'it', 'its', 'this', 'that', 'with', 'as', 'be', 'was', 'not', 'no', 'from', 'we', 'our',
        'der', 'die', 'das', 'und', 'ist', 'nicht', 'ein', 'eine'}


def stem(word: str) -> str:
    """A light stemmer for matching, not for display: plurals and the commonest endings."""
    for end in ('ings', 'ing', 'ies', 'es', 'ed', 's'):
        if len(word) > len(end) + 3 and word.endswith(end) and not word.endswith('ss'):
            return word[:-len(end)] + ('y' if end == 'ies' else '')
    return word


def terms(text: str) -> list:
    return [stem(w) for w in _WORD.findall(text.lower()) if w not in STOP and len(w) > 2]


SUBJECT_MIN_WORDS = 3


def subject(title: str) -> tuple:
    return tuple(_WORD.findall(title.lower()))


def same_subject(a: str, b: str, loose: bool = False) -> bool:
    """Two titles that start alike ("The electrician is Brandt", "The electrician is Funke & Sohn")
    state the same subject with different answers: the common word prefix holds at least three words
    and at least half of the shorter title."""
    x, y = subject(a), subject(b)
    if x == y:
        return True
    n = 0
    for u, v in zip(x, y):
        if u != v:
            break
        n += 1
    if loose:            # for review candidates, where a false pair costs one declined entry
        return n >= SUBJECT_MIN_WORDS + 1 or (n >= SUBJECT_MIN_WORDS and n * 2 >= min(len(x), len(y)))
    return n >= SUBJECT_MIN_WORDS and n * 2 >= min(len(x), len(y))


def similar(records: list, text: str, k: int = 5, governs: Optional[str] = None) -> list:
    """(score, record) for the current records closest to `text`, best first: the same `governs`
    key first, then TF-IDF cosine over title and body. What a writer sees before it writes, so it
    decides add, supersede, confirm or nothing instead of adding a duplicate."""
    pool = [r for r in records if r.status == 'current']
    if not pool:
        return []
    docs = [Counter(terms(f'{r.title} {r.title} {r.body}')) for r in pool]
    df = Counter(t for d in docs for t in d)
    n = len(docs)

    def vec(c):
        return {t: f * math.log(1 + n / df.get(t, 1)) for t, f in c.items()}

    q = vec(Counter(terms(text)))
    qn = math.sqrt(sum(v * v for v in q.values())) or 1.0
    out = []
    for r, d in zip(pool, docs):
        v = vec(d)
        dot = sum(q[t] * v.get(t, 0) for t in q)
        score = dot / (qn * (math.sqrt(sum(x * x for x in v.values())) or 1.0))
        if governs and r.meta.get('governs') == governs:
            score += 1.0
        if score > 0:
            out.append((round(score, 3), r))
    return sorted(out, key=lambda x: -x[0])[:k]


FIGURE = re.compile(r'\b\d{1,3}(?:\s?/\s?\d{1,3}){2,}\b|[€$£]\s?\d[\d.,]*\d|\d[\d.,]*\d\s?[€$£%]')
RELATED_AT = 0.2


def _figures(text: str) -> set:
    return {re.sub(r'\s', '', f) for f in FIGURE.findall(text)}


def mentions(records: list, rid: str) -> list:
    """Current records that may lean on `rid`, shown when it closes: they name it, read like it,
    or repeat one of its figures (a split such as 55/35/10, an amount, a percentage)."""
    by = {r.id: r for r in records}
    old = by.get(rid)
    word = re.compile(rf'(?<![a-z0-9-]){re.escape(rid)}(?![a-z0-9-])')
    cur = [r for r in records if r.status == 'current' and r.id != rid]
    out = {r.id: r for r in cur if word.search(r.body) or word.search(r.title)}
    if old is not None:
        text = f'{old.title} {old.body}'
        out.update({r.id: r for s, r in similar(cur, text, k=8) if s >= RELATED_AT})
        figs = _figures(text)
        if figs:
            out.update({r.id: r for r in cur if figs & _figures(f'{r.title} {r.body}')})
    return sorted(out.values(), key=lambda r: r.id)


def expired(records: list, on: Optional[date] = None) -> list:
    """(record, days_over) for current records past their check-by day, most overdue first."""
    on = on or today()
    out = []
    for r in records:
        due = r.check_by() if r.status == 'current' else None
        if due and on > due:
            out.append((r, (on - due).days))
    return sorted(out, key=lambda x: -x[1])


def in_force(records: list, on: Optional[date] = None) -> list:
    """What held on a day: first seen by then and not yet closed (closed_on is the first day a
    record no longer held). Without a day, the records current now."""
    if on is None:
        return [r for r in records if r.status == 'current']
    return [r for r in records
            if r.day('first_seen') and r.day('first_seen') <= on
            and (r.day('closed_on') is None or r.day('closed_on') > on)]


def query(records: list, *, domain: Optional[str] = None, scope: Optional[str] = None,
          as_of: Optional[date] = None, include_closed: bool = False) -> list:
    pool = list(records) if include_closed and as_of is None else in_force(records, as_of)
    if domain:
        pool = [r for r in pool if domain in (r.meta.get('domains') or [])]
    if scope:
        pool = [r for r in pool if r.scope == scope]
    return sorted(pool, key=lambda r: (r.domain, r.id))
