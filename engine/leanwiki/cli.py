"""The command line: python3 .leanwiki/lw.py <command>.

    similar TEXT                  the current records closest to a text (run before writing)
    add | supersede | confirm | retire | promote | rescope
                                  write a record (exit 0 written, 1 refused, 3 similar records exist)
    search TEXT                   one search over current and closed records, the ledger and the documents
    list                          records, by domain, scope or day
    check                         the gate (exit 1 on a finding)
    generate                      rewrite every view from the records
    upkeep [--apply|--commit]     expire, regenerate, and commit what is certain
    brief | status                what a session sees first; the wiki's health
    guard                         the Claude Code hook against hand edits of a generated file
    migrate skeleton|check|apply FILE
                                  turn a prose file into records, losslessly
    scan [REPO]                   what the agents read, what is too heavy for git (any repo)
    init [REPO]                   set a repo up, or refresh its engine; --hooks in a fresh clone
"""

import argparse
import sys
from datetime import date

from . import brief as B
from . import check as K
from . import config as C
from . import guard as G
from . import init as I
from . import migrate as M
from . import records as R
from . import search as S
from . import upkeep as U
from . import views as V
from . import write as W


def _csv(value: str) -> list:
    return [x.strip() for x in value.split(',') if x.strip()]


def _record_args(p, needs_title=True):
    p.add_argument('--title', required=needs_title, help='the claim in one sentence')
    p.add_argument('--domain', action='append', default=[], help='repeat for a cross-domain record; the first is its folder')
    p.add_argument('--body', help='the record\'s text')
    p.add_argument('--body-file', help='read the text from a file')
    p.add_argument('--source', action='append', default=[], help='a tracked path, or said:, mail:, url:, commit:, storage:')
    p.add_argument('--scope', choices=('core', 'domain', 'reference', 'state'))
    p.add_argument('--authority', choices=('canon', 'decision', 'owner', 'counterpart', 'observation', 'inference'))
    p.add_argument('--governs', help='the question it answers (one current record per key)')
    p.add_argument('--review-after-days', type=int)
    p.add_argument('--first-seen', help='the day it was said or seen, when not today')
    p.add_argument('--id', help='the id, when the one made from the title does not fit')
    p.add_argument('--note')


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog='lw.py', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)

    p = sub.add_parser('similar', help='the current records closest to a text')
    p.add_argument('text')
    p.add_argument('--governs')
    p.add_argument('-k', type=int, default=5)

    p = sub.add_parser('add', help='write a new record')
    _record_args(p)
    p.add_argument('--new', action='store_true', help='it differs from the similar records shown')

    p = sub.add_parser('supersede', help='replace a record; the old one stays as history')
    p.add_argument('old')
    _record_args(p)

    p = sub.add_parser('confirm', help='one or more records still hold')
    p.add_argument('ids', nargs='+')
    p.add_argument('--source', action='append', default=[])

    p = sub.add_parser('retire', help='a record no longer holds and nothing replaces it')
    p.add_argument('id')
    p.add_argument('--why', required=True)
    p.add_argument('--evidence', action='append', required=True)

    p = sub.add_parser('promote', help='a record became a rule or a decision in a file')
    p.add_argument('id')
    p.add_argument('--to', required=True)

    p = sub.add_parser('rescope', help='change how much of a record the views show')
    p.add_argument('id')
    p.add_argument('--scope', required=True, choices=('core', 'domain', 'reference', 'state'))
    p.add_argument('--why', required=True)
    p.add_argument('--evidence', action='append', required=True)

    p = sub.add_parser('search', help='one search over everything, current and closed')
    p.add_argument('text')
    p.add_argument('-k', type=int, default=8)
    g = p.add_mutually_exclusive_group()
    g.add_argument('--live', action='store_true')
    g.add_argument('--history', action='store_true')
    p.add_argument('--as-of', type=date.fromisoformat)
    p.add_argument('--json', action='store_true')

    p = sub.add_parser('list', help='records by domain, scope or day')
    p.add_argument('--domain')
    p.add_argument('--scope', choices=('core', 'domain', 'reference', 'state'))
    p.add_argument('--as-of', type=date.fromisoformat)
    p.add_argument('--all', action='store_true', help='closed records too')

    p = sub.add_parser('check', help='the gate')
    p.add_argument('--quiet', action='store_true')
    p.add_argument('--staged', action='store_true', help='check what is staged (pre-commit)')
    p = sub.add_parser('generate', help='rewrite every view')
    p.add_argument('--quiet', action='store_true')
    p = sub.add_parser('upkeep', help='expire, regenerate, commit what is certain')
    p.add_argument('--apply', action='store_true')
    p.add_argument('--commit', action='store_true')
    p.add_argument('--quiet', action='store_true')
    p = sub.add_parser('migrate', help='turn a prose file into records, losslessly')
    p.add_argument('action', choices=('skeleton', 'check', 'apply'))
    p.add_argument('file')
    p = sub.add_parser('task', help='tasks: add, note, block, close, reopen, rank, list, find')
    tsub = p.add_subparsers(dest='tcmd', required=True)
    q = tsub.add_parser('add')
    q.add_argument('--title', required=True)
    q.add_argument('--owner', required=True)
    q.add_argument('--done-when', action='append', required=True, help='file:, commit:, decision:, said:, mail:')
    q.add_argument('--due')
    q.add_argument('--rank', type=int)
    q.add_argument('--body', default='')
    q.add_argument('--id')
    q = tsub.add_parser('note'); q.add_argument('id'); q.add_argument('text')
    q = tsub.add_parser('block'); q.add_argument('id'); q.add_argument('--on', required=True)
    q = tsub.add_parser('unblock'); q.add_argument('id')
    q = tsub.add_parser('close'); q.add_argument('id'); q.add_argument('--evidence', action='append', required=True)
    q.add_argument('--dropped', action='store_true'); q.add_argument('--why', default='')
    q = tsub.add_parser('reopen'); q.add_argument('id'); q.add_argument('--evidence', action='append', required=True)
    q = tsub.add_parser('rank'); q.add_argument('id'); q.add_argument('n', nargs='?', type=int)
    q.add_argument('--off', action='store_true')
    q = tsub.add_parser('list'); q.add_argument('--all', action='store_true')
    q = tsub.add_parser('find'); q.add_argument('text')

    p = sub.add_parser('decide', help='decisions: add, status, supersede, list')
    dsub = p.add_subparsers(dest='dcmd', required=True)
    q = dsub.add_parser('add')
    q.add_argument('--title', required=True); q.add_argument('--owner', required=True)
    q.add_argument('--body', required=True); q.add_argument('--status', default='proposed', choices=('proposed', 'accepted', 'implemented'))
    q.add_argument('--governs'); q.add_argument('--id')
    q.add_argument('--decided-on', help='the day it was decided, when not today (a meeting\'s date)')
    q = dsub.add_parser('status'); q.add_argument('id')
    q.add_argument('status', choices=('proposed', 'accepted', 'implemented', 'overtaken', 'rejected', 'superseded'))
    q.add_argument('--evidence', action='append', required=True); q.add_argument('--reopen', action='store_true')
    q = dsub.add_parser('supersede'); q.add_argument('old')
    q.add_argument('--title', required=True); q.add_argument('--owner', required=True); q.add_argument('--body', required=True)
    q.add_argument('--evidence', action='append', required=True); q.add_argument('--id')
    q.add_argument('--decided-on', help='the day it was decided, when not today')
    dsub.add_parser('list')

    p = sub.add_parser('fact', help='numbers: set, retire, verify, list')
    fsub = p.add_subparsers(dest='fcmd', required=True)
    q = fsub.add_parser('set'); q.add_argument('key'); q.add_argument('value', type=float)
    q.add_argument('--source', required=True); q.add_argument('--unit'); q.add_argument('--ttl', type=int)
    q.add_argument('--as-of'); q.add_argument('--label')
    q = fsub.add_parser('retire'); q.add_argument('key')
    q.add_argument('--why', required=True, choices=('replaced', 'split', 'obsolete'))
    q.add_argument('--by', action='append', default=[]); q.add_argument('--reason', required=True)
    q.add_argument('--source', required=True)
    fsub.add_parser('verify')
    fsub.add_parser('list')

    p = sub.add_parser('eval', help='the benchmark: check, run, grade, compare')
    esub = p.add_subparsers(dest='ecmd', required=True)
    esub.add_parser('check')
    q = esub.add_parser('run'); q.add_argument('--ref', default='HEAD'); q.add_argument('--retrieval-only', action='store_true')
    q.add_argument('--only', action='append')
    q = esub.add_parser('grade'); q.add_argument('result')
    q = esub.add_parser('compare'); q.add_argument('before'); q.add_argument('after')
    q.add_argument('--allow-changed-key', action='store_true')

    p = sub.add_parser('ingest', help='turn what is in inbox/ (or the files named) into searchable Markdown')
    p.add_argument('files', nargs='*')
    p.add_argument('--meeting', action='store_true', help='a transcript: to meetings/raw/ for the meeting skill')
    p.add_argument('--day', help='the day it happened (YYYY-MM-DD), for the file name; default today')
    p.add_argument('--list', action='store_true', help='only list what waits to be extracted')
    p.add_argument('--quiet', action='store_true')
    p = sub.add_parser('prompt', help='the instructions LeanWiki gives an agent')
    p.add_argument('name'); p.add_argument('--file'); p.add_argument('--day')

    p = sub.add_parser('review', help='the weekly review: init, fp, check, apply, run')
    rsub = p.add_subparsers(dest='rcmd', required=True)
    q = rsub.add_parser('init'); q.add_argument('--day')
    q = rsub.add_parser('fp'); q.add_argument('ids', nargs='+')
    q = rsub.add_parser('check'); q.add_argument('day')
    q = rsub.add_parser('apply'); q.add_argument('day')
    rsub.add_parser('run')

    p = sub.add_parser('push', help='push what was committed, when it is certain')
    p.add_argument('--background', action='store_true'); p.add_argument('--quiet', action='store_true')
    p = sub.add_parser('job', help='run a job with a logged start, end and exit')
    jsub = p.add_subparsers(dest='jcmd', required=True)
    q = jsub.add_parser('run'); q.add_argument('name'); q.add_argument('command', nargs=argparse.REMAINDER)
    p = sub.add_parser('health', help='what went wrong in the unattended jobs')
    p.add_argument('--alert', action='store_true')
    p = sub.add_parser('schedule', help='print a schedule for the standard jobs')
    p.add_argument('kind', choices=('launchd', 'cron', 'systemd', 'github'))
    sub.add_parser('brief', help='what a session sees first')
    sub.add_parser('status', help='the wiki\'s health')
    sub.add_parser('guard', help='Claude Code PreToolUse hook')

    p = sub.add_parser('merge-record', help='git merge driver for records, tasks, decisions (set up by init)')
    p.add_argument('base'); p.add_argument('ours'); p.add_argument('theirs'); p.add_argument('path')
    p = sub.add_parser('merge-facts', help='git merge driver for facts.yaml (set up by init)')
    p.add_argument('base'); p.add_argument('ours'); p.add_argument('theirs'); p.add_argument('path')
    p = sub.add_parser('merge-view', help='git merge driver for generated files (set up by init)')
    p.add_argument('base'); p.add_argument('ours'); p.add_argument('theirs'); p.add_argument('path')
    p = sub.add_parser('scan', help='what the agents read, what is too heavy for git')
    p.add_argument('target', nargs='?', default='.')
    p = sub.add_parser('init', help='set a repo up as a LeanWiki')
    p.add_argument('target', nargs='?')
    p.add_argument('--name')
    p.add_argument('--domains', type=_csv, default=[])
    p.add_argument('--owners', type=_csv, default=[])
    p.add_argument('--storage', help='the folder for heavy files, relative to the repo or absolute')
    p.add_argument('--hooks', action='store_true', help='only install the git hooks (a fresh clone)')
    p.add_argument('--backup-to', help='the folder for the copy made before the first setup (default: beside the repo)')
    return ap


def _fields(a) -> dict:
    return dict(domains=a.domain, source=a.source, scope=a.scope, authority=a.authority, governs=a.governs,
                review_after_days=a.review_after_days, first_seen=a.first_seen, rid=a.id)


def main(argv=None) -> int:
    a = parser().parse_args(argv)
    if a.cmd == 'guard':
        return G.main()
    if a.cmd == 'merge-record':
        from . import merge as MG
        return MG.record(a.base, a.ours, a.theirs, a.path)
    if a.cmd == 'merge-facts':
        from . import merge as MG
        return MG.facts(a.base, a.ours, a.theirs, a.path)
    if a.cmd == 'merge-view':
        from . import merge as MG
        return MG.view(a.base, a.ours, a.theirs, a.path)
    if a.cmd == 'scan':
        from . import scan as SC
        return SC.main(a.target)
    if a.cmd == 'init':
        return I.main(a.target, name=a.name, domains=a.domains, owners=a.owners, storage=a.storage,
                      hooks_only=a.hooks, backup_to=a.backup_to)
    try:
        cfg = C.load()
    except C.ConfigError as e:
        print(f'LeanWiki: {e}', file=sys.stderr)
        return 1

    if a.cmd == 'similar':
        return W.run(W.similar, cfg, a.text, governs=a.governs, k=a.k)
    if a.cmd == 'add':
        return W.run(lambda: W.add(cfg, title=a.title, body=W.body_of(a.body, a.body_file), new=a.new,
                                   note=a.note, **_fields(a)))
    if a.cmd == 'supersede':
        return W.run(lambda: W.supersede(cfg, a.old, title=a.title, body=W.body_of(a.body, a.body_file),
                                         note=a.note, **_fields(a)))
    if a.cmd == 'confirm':
        return W.run(W.confirm, cfg, a.ids, a.source)
    if a.cmd == 'retire':
        return W.run(W.retire, cfg, a.id, a.why, a.evidence)
    if a.cmd == 'promote':
        return W.run(W.promote, cfg, a.id, a.to)
    if a.cmd == 'rescope':
        return W.run(W.rescope, cfg, a.id, a.scope, a.why, a.evidence)
    if a.cmd == 'search':
        return S.main(cfg, a.text, k=a.k, live=a.live, history=a.history, as_of=a.as_of, as_json=a.json)
    if a.cmd == 'list':
        records, _ = R.load(cfg.root)
        for r in R.query(records, domain=a.domain, scope=a.scope, as_of=a.as_of, include_closed=a.all):
            print(f'{r.status:10} {r.scope:9} {r.id}: {r.title}')
        return 0
    if a.cmd == 'check':
        return K.main(cfg, quiet=a.quiet, staged=a.staged)
    if a.cmd == 'generate':
        try:
            changed = V.write_all(cfg)
        except ValueError as e:
            print(f'generate: {e}', file=sys.stderr)
            return 1
        if changed and not a.quiet:
            print('regenerated: ' + ', '.join(changed))
        return 0
    if a.cmd == 'upkeep':
        return U.main(cfg, apply=a.apply, commit=a.commit, quiet=a.quiet)
    if a.cmd == 'migrate':
        return M.main(cfg, a.action, a.file)
    if a.cmd == 'task':
        return _task(cfg, a)
    if a.cmd == 'decide':
        return _decide(cfg, a)
    if a.cmd == 'fact':
        return _fact(cfg, a)
    if a.cmd == 'eval':
        from . import eval as E
        if a.ecmd == 'check':
            return E.check(cfg)
        if a.ecmd == 'run':
            return E.run(cfg, a.ref, retrieval_only=a.retrieval_only, only=a.only)
        if a.ecmd == 'grade':
            return E.grade(cfg, a.result)
        return E.compare(cfg, a.before, a.after, allow_changed_key=a.allow_changed_key)
    if a.cmd == 'ingest':
        from . import ingest as IN
        return IN.main(cfg, a.files, meeting=a.meeting, day=a.day, list_only=a.list, quiet=a.quiet)
    if a.cmd == 'prompt':
        from . import prompts as PR
        try:
            return PR.main(cfg, a.name, file=a.file, day=a.day)
        except ValueError as e:
            print(e, file=sys.stderr)
            return 1
    if a.cmd == 'review':
        from . import review as RV
        if a.rcmd == 'init':
            RV.init(cfg, a.day)
            return 0
        if a.rcmd == 'fp':
            for k, v in RV.fps(cfg, a.ids).items():
                print(f'{k}: {v}')
            return 0
        if a.rcmd == 'check':
            return W.run(RV.check, cfg, a.day)
        if a.rcmd == 'apply':
            return W.run(RV.apply, cfg, a.day)
        return W.run(RV.run, cfg)
    if a.cmd == 'push':
        from . import push as PU
        return PU.main(cfg, background=a.background, quiet=a.quiet)
    if a.cmd == 'job':
        from . import jobs as J
        cmd = a.command[1:] if a.command[:1] == ['--'] else a.command
        return J.run(cfg, a.name, cmd)
    if a.cmd == 'health':
        from . import jobs as J
        return J.health(cfg, alert=a.alert)
    if a.cmd == 'schedule':
        from . import jobs as J
        return J.schedule(cfg, a.kind)
    if a.cmd == 'brief':
        return B.brief(cfg)
    if a.cmd == 'status':
        return B.status(cfg)
    return 2


def _task(cfg, a) -> int:
    from . import tasks as T
    if a.tcmd == 'add':
        return W.run(T.add, cfg, a.title, a.owner, a.done_when, due=a.due, rank=a.rank, body=a.body, tid=a.id)
    if a.tcmd == 'note':
        return W.run(T.note, cfg, a.id, a.text)
    if a.tcmd == 'block':
        return W.run(T.block, cfg, a.id, a.on)
    if a.tcmd == 'unblock':
        return W.run(T.block, cfg, a.id, None)
    if a.tcmd == 'close':
        return W.run(T.close, cfg, a.id, a.evidence, dropped=a.dropped, why=a.why)
    if a.tcmd == 'reopen':
        return W.run(T.reopen, cfg, a.id, a.evidence)
    if a.tcmd == 'rank':
        return W.run(T.rank, cfg, a.id, None if a.off else a.n)
    tasks, _ = T.load(cfg.root)
    if a.tcmd == 'find':
        pool = [x for x in tasks]
        for score, t in R.similar([_Open(t) for t in pool], a.text, k=8):
            print(f'{score:4.2f}  {t.id} ({t.status}, {str(t.meta.get("owner", "")).upper()}): {t.title}')
        return 0
    for t in (tasks if a.all else T.ordered_open(tasks)):
        print(f'{str(t.meta.get("priority") or ""):>3} {t.status:8} {str(t.meta.get("owner", "")).upper():5} {t.id}: {t.title}')
    return 0


class _Open:
    """A task seen through the record similarity: every task counts as current."""
    def __init__(self, t):
        self.__dict__.update(t.__dict__)
        self._t = t
    status = 'current'
    title = property(lambda s: s._t.title)
    id = property(lambda s: s._t.id)
    meta = property(lambda s: s._t.meta)
    body = property(lambda s: s._t.body)


def _decide(cfg, a) -> int:
    from . import decisions as D
    if a.dcmd == 'add':
        return W.run(D.add, cfg, a.title, a.owner, a.body, status=a.status, governs=a.governs, did=a.id,
                     decided_on=a.decided_on)
    if a.dcmd == 'status':
        return W.run(D.set_status, cfg, a.id, a.status, a.evidence, reopen=a.reopen)
    if a.dcmd == 'supersede':
        return W.run(D.supersede, cfg, a.old, a.title, a.owner, a.body, a.evidence, did=a.id,
                     decided_on=a.decided_on)
    decs, _ = D.load(cfg.root)
    for d in sorted(decs, key=lambda d: (d.status, d.id)):
        print(f'{d.status:11} {d.id}: {d.title}')
    return 0


def _fact(cfg, a) -> int:
    from . import facts as F
    if a.fcmd == 'set':
        value = int(a.value) if a.value.is_integer() else a.value
        return W.run(F.set_, cfg, a.key, value, a.source, unit=a.unit, ttl=a.ttl, as_of=a.as_of, label=a.label)
    if a.fcmd == 'retire':
        return W.run(F.retire, cfg, a.key, a.why, a.by, a.reason, a.source)
    if a.fcmd == 'verify':
        return W.run(F.verify, cfg)
    facts, problems = F.load(cfg.root)
    for p in problems:
        print(f'✗ {p}')
    stale = dict(F.stale(facts or {}))
    for key, f in sorted((facts or {}).items()):
        print(f'{key} = {f.get("value")}{" " + f["unit"] if f.get("unit") else ""} (as of {f.get("as_of")})'
              + (f'  ! {stale[key]} day(s) past its check' if key in stale else ''))
    return 0
