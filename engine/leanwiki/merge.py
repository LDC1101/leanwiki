"""Merging two people's work without conflicts in what the engine writes.

The ledger only grows, so two clones' new lines are both kept (git's built-in `union` driver). A
generated file is never merged: the merge keeps one side, and the post-merge and post-rewrite hooks
render it again from the merged records. A domain document is merged as text outside its generated
block (a real conflict there stays a conflict, for a person), and its block is rendered again.

init writes .gitattributes and registers the driver in each clone's git config (`init --hooks` does
it in a fresh clone):

    knowledge/ledger.jsonl merge=union
    <every generated file> merge=leanwiki-view
"""

import subprocess
import tempfile
from pathlib import Path

from . import config as C
from . import records as R
from . import views as V

DRIVER = 'leanwiki-view'
RECORD_DRIVER = 'leanwiki-record'
FACTS_DRIVER = 'leanwiki-facts'
START, END = '# leanwiki:start', '# leanwiki:end'


def attributes(cfg: C.Config) -> str:
    lines = [START]
    lines += [f'{p} merge={RECORD_DRIVER}' for p in (f'{C.KNOWLEDGE}/**/*.md', f'{C.TASKS}/**/*.md', f'{C.DECISIONS}/*.md')]
    lines += [f'{C.LEDGER} merge=union', f'{C.FACTS} merge={FACTS_DRIVER}', f'{C.FACTS_RETIRED} merge={FACTS_DRIVER}']
    lines += [f'{p} merge={DRIVER}' for p in C.GENERATED]
    lines += [f'{d.doc} merge={DRIVER}' for d in cfg.domains if d.doc]
    return '\n'.join(lines + [END]) + '\n'


def install(root: Path, cfg: C.Config) -> str:
    path = root / '.gitattributes'
    text = path.read_text(encoding='utf-8') if path.exists() else ''
    block = attributes(cfg)
    if START in text and END in text:
        a, b = text.index(START), text.index(END) + len(END) + 1
        new = text[:a] + block + text[b:]
    else:
        new = (text.rstrip('\n') + '\n\n' if text.strip() else '') + block
    if new != text:
        path.write_text(new, encoding='utf-8')
    register(root)
    return '.gitattributes: merge rules ' + ('written' if new != text else 'up to date')


def register(root: Path):
    R.git(root, 'config', f'merge.{DRIVER}.name', 'LeanWiki: keep one side of a generated file, render it again')
    R.git(root, 'config', f'merge.{DRIVER}.driver', 'python3 .leanwiki/lw.py merge-view %O %A %B %P')
    R.git(root, 'config', f'merge.{RECORD_DRIVER}.name', 'LeanWiki: merge a record field by field')
    R.git(root, 'config', f'merge.{RECORD_DRIVER}.driver', 'python3 .leanwiki/lw.py merge-record %O %A %B %P')
    R.git(root, 'config', f'merge.{FACTS_DRIVER}.name', 'LeanWiki: merge the numbers key by key')
    R.git(root, 'config', f'merge.{FACTS_DRIVER}.driver', 'python3 .leanwiki/lw.py merge-facts %O %A %B %P')


LIST_FIELDS = ('source', 'supersedes', 'domains', 'done_when', 'evidence')
CLOSED = ('superseded', 'retired', 'promoted', 'done', 'dropped', 'overtaken', 'rejected')


def _field(key, base, ours, theirs):
    if ours == theirs:
        return ours
    if base == ours:
        return theirs
    if base == theirs:
        return ours
    if key in LIST_FIELDS:
        a = ours if isinstance(ours, list) else ([ours] if ours else [])
        b = theirs if isinstance(theirs, list) else ([theirs] if theirs else [])
        return list(dict.fromkeys(a + b))
    if key in ('last_confirmed', 'as_of'):
        return max(str(x) for x in (ours, theirs) if x is not None)
    if key in ('first_seen', 'opened', 'decided_on'):
        return min(str(x) for x in (ours, theirs) if x is not None)
    if key == 'status':
        return theirs if theirs in CLOSED and ours not in CLOSED else ours
    return theirs if theirs is not None else ours


def record(base: str, ours: str, theirs: str, path: str) -> int:
    """The merge driver for a record, a task or a decision: the frontmatter merged field by field
    (lists joined, the later confirmation and the earlier first sighting kept, a closed status kept),
    the text merged keeping both sides' lines. Two people writing the same claim on the same day is
    a confirmation by two people, not a conflict."""
    from . import records as RR
    texts = [Path(x).read_text(encoding='utf-8', errors='replace') if Path(x).exists() else '' for x in (base, ours, theirs)]
    parsed = []
    for t in texts:
        try:
            parsed.append(RR.parse(t) if t.strip() else ({}, ''))
        except ValueError:
            return 1
    (bm, bb), (om, ob), (tm, tb) = parsed
    if not om or not tm:
        return 1
    meta = {}
    for key in list(dict.fromkeys(list(om) + list(tm))):
        value = _field(key, bm.get(key), om.get(key), tm.get(key))
        if value is not None:
            meta[key] = value
    if meta.get('status') in ('current', 'open', 'blocked', 'proposed', 'accepted', 'implemented'):
        for k in ('closed_on', 'superseded_by'):
            if k in meta and k not in om and k not in tm:
                meta.pop(k)
    with tempfile.TemporaryDirectory() as tmp:
        files = []
        for name, body in (('ours', ob), ('base', bb), ('theirs', tb)):
            f = Path(tmp) / name
            f.write_text(body.rstrip('\n') + '\n', encoding='utf-8')
            files.append(str(f))
        res = subprocess.run(['git', 'merge-file', '-p', '--union', *files], capture_output=True, text=True)
    body = res.stdout if res.returncode >= 0 else ob
    from . import decisions as DD
    from . import tasks as TT
    if path.startswith(C.TASKS + '/'):
        text = RR.render_record(meta, body, TT.ORDER, TT.DATES)
    elif path.startswith(C.DECISIONS + '/'):
        text = RR.render_record(meta, body, DD.ORDER, DD.DATES)
    else:
        text = RR.render_record(meta, body)
    Path(ours).write_text(text, encoding='utf-8')
    return 0


PLACEHOLDER = '<!-- leanwiki:generated-block -->'


def _hand(text: str) -> str:
    split = V.split_block(text)
    return text if split is None else split[0] + PLACEHOLDER + split[2]


def view(base: str, ours: str, theirs: str, path: str) -> int:
    """The merge driver: %A (ours) is the result. A wholly generated file keeps ours, to be rendered
    again after the merge. A file with a generated block merges its hand-written part with the block
    held out, then puts ours back; the hooks render it again."""
    ours_text = Path(ours).read_text(encoding='utf-8', errors='replace')
    split = V.split_block(ours_text)
    if split is None:
        return 0
    block = ours_text[len(split[0]):len(ours_text) - len(split[2])]
    with tempfile.TemporaryDirectory() as tmp:
        files = []
        for name, src in (('ours', ours), ('base', base), ('theirs', theirs)):
            f = Path(tmp) / name
            f.write_text(_hand(Path(src).read_text(encoding='utf-8', errors='replace')), encoding='utf-8')
            files.append(str(f))
        res = subprocess.run(['git', 'merge-file', '-p', *files], capture_output=True, text=True)
    if res.returncode < 0 or PLACEHOLDER not in res.stdout:
        return 1
    Path(ours).write_text(res.stdout.replace(PLACEHOLDER, block, 1), encoding='utf-8')
    return 1 if res.returncode > 0 else 0


def facts(base: str, ours: str, theirs: str, path: str) -> int:
    """The merge driver for facts.yaml and facts-retired.yaml, key by key. A number only one side
    changed takes that change; one both sides changed keeps the newer `as_of`. A number one side
    removed stays removed only if the other side left it untouched; the gate then asks for its
    replacement as usual. Retired entries are joined."""
    import yaml
    from . import facts as F

    def load(p):
        try:
            data = yaml.safe_load(Path(p).read_text(encoding='utf-8')) if Path(p).exists() else None
        except yaml.YAMLError:
            raise ValueError(p)
        return data or {}
    try:
        b, o, t = load(base), load(ours), load(theirs)
    except ValueError:
        return 1
    if path.endswith(C.FACTS_RETIRED):
        seen, out = set(), []
        for e in (o.get('retired') or []) + (t.get('retired') or []):
            key = (e.get('key'), str(e.get('retired_on')))
            if key not in seen:
                seen.add(key)
                out.append(e)
        Path(ours).write_text('# Numbers that left facts.yaml, and why. The gate refuses a removed key without an entry here.\n'
                              + yaml.safe_dump({'retired': out}, sort_keys=False, allow_unicode=True), encoding='utf-8')
        return 0
    merged = {}
    for key in dict.fromkeys(list(o) + list(t) + list(b)):
        bv, ov, tv = b.get(key), o.get(key), t.get(key)
        if ov == tv:
            value = ov
        elif bv == ov:
            value = tv
        elif bv == tv:
            value = ov
        elif ov is None or tv is None:
            value = ov if tv is None else tv          # removed on one side, changed on the other: keep the change
        else:
            value = tv if str(tv.get('as_of')) >= str(ov.get('as_of')) else ov
        if value is not None:
            merged[key] = value
    Path(ours).write_text('# Every number that changes, once. Written by `lw.py fact`; read by the state page.\n'
                          + yaml.safe_dump(merged, sort_keys=True, allow_unicode=True), encoding='utf-8')
    return 0
