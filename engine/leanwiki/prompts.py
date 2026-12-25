"""The instructions LeanWiki gives agents, kept in the engine so they travel with every wiki.

    lw.py prompt classify --file NOTES.md       the migration's classifier
    lw.py prompt check-classification --file NOTES.md
    lw.py prompt questions                      the author of the benchmark's question set
    lw.py prompt curator --day 2026-12-21       the weekly review, step 1
    lw.py prompt reviewer --day 2026-12-21      the weekly review, step 2
    lw.py prompt meeting --file meetings/raw/2026-12-21-weekly.md    a meeting, step 1
    lw.py prompt meeting-review --file meetings/2026-12-21-weekly.md the meeting's review

A skill or an agent definition points at these; the weekly job passes them to a headless agent.
"""

from pathlib import Path

from . import config as C
from . import views as V

HERE = Path(__file__).resolve().parent / 'prompts'
NAMES = ('classify', 'check-classification', 'questions', 'answer', 'curator', 'reviewer', 'meeting', 'meeting-review')


def render(name: str, cfg: C.Config, **values) -> str:
    if name not in NAMES:
        raise ValueError(f'no prompt "{name}"; there are: {", ".join(NAMES)}')
    text = (HERE / f'{name}.md').read_text(encoding='utf-8')
    known = {'cmd': V.CMD, 'domains': ', '.join(cfg.domain_ids),
             'owners': ', '.join(o.upper() for o in cfg.owners) or 'none named',
             'questions': C.EVAL, 'startup': ', '.join(cfg.startup), **{k: str(v) for k, v in values.items()}}
    for key, value in known.items():
        text = text.replace('{' + key + '}', value)
    return text.replace('{{', '{').replace('}}', '}')


def main(cfg: C.Config, name: str, file: str = None, day: str = None) -> int:
    from . import migrate as M
    values = {}
    if file:
        values.update(file=file, overlay=M.overlay_path(cfg, file).relative_to(cfg.root).as_posix(),
                      notes=file.replace('meetings/raw/', 'meetings/', 1))
    if day:
        values.update(day=day, review=f'{C.REVIEWS}/{day}.yaml')
    print(render(name, cfg, **values))
    return 0
