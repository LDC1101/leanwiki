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
    sub.add_parser('brief', help='what a session sees first')
    sub.add_parser('status', help='the wiki\'s health')
    sub.add_parser('guard', help='Claude Code PreToolUse hook')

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
    if a.cmd == 'brief':
        return B.brief(cfg)
    if a.cmd == 'status':
        return B.status(cfg)
    return 2
