"""What lands in the inbox becomes Markdown the wiki can search; the original goes to the storage folder.

    lw.py ingest                      convert every file in inbox/ (the SessionStart hook runs it)
    lw.py ingest FILE…                take files from anywhere; they are copied, not moved
    lw.py ingest FILE --meeting       a transcript: to meetings/raw/ for the meeting skill
    lw.py ingest --list               the sources whose content no agent has extracted yet

A file becomes `sources/<day>-<name>.md`: a short header that names the original, then the text.
The original moves to `<storage>/sources/`, or, without a storage folder on this machine, to
`inbox/processed/`, which git ignores. Readers, the first that works: markitdown when it is
installed, the built-in readers for .docx, .pptx and .xlsx (standard library), pdftotext for a
PDF, textutil on a Mac. A file no reader can open still gets its Markdown file, marked
`text: pending`, and the agent writes the text from the original (Claude reads PDFs and images
itself). Nothing is deleted.
"""

import csv
import html.parser
import io
import re
import shutil
import subprocess
import zipfile
from pathlib import Path
from typing import Optional
from xml.etree import ElementTree

from . import config as C
from . import records as R
from . import write as W

INBOX = 'inbox'
SOURCES = 'sources'
MEETINGS_RAW = 'meetings/raw'
TEXT = {'.md', '.markdown', '.txt', '.text', '.vtt', '.srt'}
CODE = {'.json': 'json', '.yaml': 'yaml', '.yml': 'yaml', '.xml': 'xml'}
ROWS = 500                                     # a spreadsheet beyond this many rows per sheet is cut, and says so
HEADER = re.compile(r'^---\n(.*?)\n---\n', re.S)


def inbox(cfg: C.Config) -> Path:
    """The inbox, with a .gitignore that keeps everything in it out of git."""
    box = cfg.root / INBOX
    box.mkdir(exist_ok=True)
    ignore = box / '.gitignore'
    if not ignore.exists():
        ignore.write_text('*\n', encoding='utf-8')
    return box


# ---------------------------------------------------------------- readers

def _xml(z: zipfile.ZipFile, name: str):
    return ElementTree.fromstring(z.read(name))


def _local(tag: str) -> str:
    return tag.rsplit('}', 1)[-1]


def _table(rows: list) -> str:
    rows = [[str(c).replace('|', '\\|').replace('\n', ' ').strip() for c in r] for r in rows if any(str(c).strip() for c in r)]
    if not rows:
        return ''
    width = max(len(r) for r in rows)
    rows = [r + [''] * (width - len(r)) for r in rows]
    out = ['| ' + ' | '.join(rows[0]) + ' |', '|' + '---|' * width]
    return '\n'.join(out + ['| ' + ' | '.join(r) + ' |' for r in rows[1:]])


def read_docx(path: Path) -> str:
    with zipfile.ZipFile(path) as z:
        body = _xml(z, 'word/document.xml')
    # paragraphs outside tables, in order, with headings and list items
    out = []
    for block in next(b for b in body if _local(b.tag) == 'body'):
        kind = _local(block.tag)
        if kind == 'tbl':
            rows = [[' '.join(''.join(t.text or '' for t in p.iter() if _local(t.tag) == 't')
                              for p in cell.iter() if _local(p.tag) == 'p').strip()
                     for cell in row if _local(cell.tag) == 'tc'] for row in block if _local(row.tag) == 'tr']
            out.append(_table(rows))
        elif kind == 'p':
            text = ''.join(t.text or '' for t in block.iter() if _local(t.tag) == 't').strip()
            if not text:
                continue
            style = next((s.get(next(k for k in s.attrib if k.endswith('}val'))) for s in block.iter()
                          if _local(s.tag) == 'pStyle' and s.attrib), '') or ''
            listed = any(_local(e.tag) == 'numPr' for e in block.iter())
            level = re.match(r'(?i)heading\s*(\d)', style) or re.match(r'(?i)title', style)
            if level:
                n = int(level.group(1)) if level.groups() else 1
                out.append('#' * min(n + 1, 6) + ' ' + text)
            else:
                out.append(('- ' if listed else '') + text)
    return '\n\n'.join(b for b in out if b)


def read_pptx(path: Path) -> str:
    with zipfile.ZipFile(path) as z:
        slides = sorted((n for n in z.namelist() if re.fullmatch(r'ppt/slides/slide\d+\.xml', n)),
                        key=lambda n: int(re.search(r'(\d+)\.xml$', n).group(1)))
        notes = {int(re.search(r'(\d+)\.xml$', n).group(1)): n for n in z.namelist()
                 if re.fullmatch(r'ppt/notesSlides/notesSlide\d+\.xml', n)}
        out = []
        for i, name in enumerate(slides, 1):
            paras = [''.join(t.text or '' for t in p.iter() if _local(t.tag) == 't').strip()
                     for p in _xml(z, name).iter() if _local(p.tag) == 'p']
            paras = [p for p in paras if p]
            out.append(f'## Slide {i}' + (f': {paras[0]}' if paras else '') + '\n\n' + '\n'.join(f'- {p}' for p in paras[1:]))
            n = int(re.search(r'(\d+)\.xml$', name).group(1))
            if n in notes:
                said = [''.join(t.text or '' for t in p.iter() if _local(t.tag) == 't').strip()
                        for p in _xml(z, notes[n]).iter() if _local(p.tag) == 'p']
                said = [s for s in said if s and not s.isdigit()]
                if said:
                    out.append('Notes: ' + ' '.join(said))
    return '\n\n'.join(out)


def read_xlsx(path: Path) -> str:
    with zipfile.ZipFile(path) as z:
        shared = []
        if 'xl/sharedStrings.xml' in z.namelist():
            shared = [''.join(t.text or '' for t in si.iter() if _local(t.tag) == 't')
                      for si in _xml(z, 'xl/sharedStrings.xml') if _local(si.tag) == 'si']
        book = _xml(z, 'xl/workbook.xml')
        rels = {r.get('Id'): r.get('Target') for r in _xml(z, 'xl/_rels/workbook.xml.rels')}
        out = []
        for sheet in (s for s in book.iter() if _local(s.tag) == 'sheet'):
            rid = next(v for k, v in sheet.attrib.items() if k.endswith('}id'))
            target = rels.get(rid, '')
            target = target.lstrip('/') if target.startswith('/') else 'xl/' + target
            if target not in z.namelist():
                continue
            rows = []
            for row in (r for r in _xml(z, target).iter() if _local(r.tag) == 'row'):
                cells = {}
                for c in (c for c in row if _local(c.tag) == 'c'):
                    col = re.match(r'[A-Z]+', c.get('r', 'A')).group(0)
                    idx = 0
                    for ch in col:
                        idx = idx * 26 + ord(ch) - 64
                    v = next((e.text or '' for e in c if _local(e.tag) == 'v'), '')
                    if c.get('t') == 's' and v.isdigit() and int(v) < len(shared):
                        v = shared[int(v)]
                    elif c.get('t') == 'inlineStr':
                        v = ''.join(t.text or '' for t in c.iter() if _local(t.tag) == 't')
                    cells[idx] = v
                if cells:
                    rows.append([cells.get(i, '') for i in range(1, max(cells) + 1)])
            more = len(rows) - ROWS
            out.append(f'## {sheet.get("name")}\n\n' + _table(rows[:ROWS])
                       + (f'\n\n… {more} more row(s) in the original' if more > 0 else ''))
    return '\n\n'.join(out)


class _Text(html.parser.HTMLParser):
    SKIP = {'script', 'style', 'head'}

    def __init__(self):
        super().__init__()
        self.out, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1
        elif tag in ('h1', 'h2', 'h3', 'h4'):
            self.out.append('\n\n' + '#' * int(tag[1]) + ' ')
        elif tag in ('p', 'div', 'br', 'tr', 'section'):
            self.out.append('\n\n')
        elif tag == 'li':
            self.out.append('\n- ')

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            self.skip -= 1

    def handle_data(self, data):
        if not self.skip:
            self.out.append(re.sub(r'\s+', ' ', data))


def read_html(path: Path) -> str:
    p = _Text()
    p.feed(path.read_text(encoding='utf-8', errors='replace'))
    return re.sub(r'\n{3,}', '\n\n', ''.join(p.out)).strip()


def read_csv(path: Path) -> str:
    text = path.read_text(encoding='utf-8', errors='replace')
    dialect = csv.Sniffer().sniff(text[:4096]) if text.strip() else csv.excel
    rows = list(csv.reader(io.StringIO(text), dialect))
    more = len(rows) - ROWS
    return _table(rows[:ROWS]) + (f'\n\n… {more} more row(s) in the original' if more > 0 else '')


def _run(cmd: list) -> Optional[str]:
    if not shutil.which(cmd[0]):
        return None
    try:
        out = subprocess.run(cmd, capture_output=True, timeout=300)
    except (OSError, subprocess.TimeoutExpired):
        return None
    text = out.stdout.decode('utf-8', 'replace').strip()
    return text if out.returncode == 0 and text else None


def markitdown(path: Path) -> Optional[str]:
    try:
        from markitdown import MarkItDown
        text = MarkItDown().convert(str(path)).text_content
        return text.strip() or None
    except ImportError:
        return _run(['markitdown', str(path)])
    except Exception:                      # a converter that fails on one file leaves it to the next reader
        return None


def read(path: Path) -> tuple:
    """(text or None, the reader that produced it). None: no reader here can open this file."""
    ext = path.suffix.lower()
    if ext in TEXT:
        return path.read_text(encoding='utf-8', errors='replace').strip(), 'as it was'
    if ext in CODE:
        return f'```{CODE[ext]}\n' + path.read_text(encoding='utf-8', errors='replace').strip() + '\n```', 'as it was'
    if ext not in ('.html', '.htm', '.csv', '.tsv'):
        text = markitdown(path)
        if text:
            return text, 'markitdown'
    try:
        if ext == '.docx':
            return read_docx(path) or None, 'the built-in .docx reader'
        if ext == '.pptx':
            return read_pptx(path) or None, 'the built-in .pptx reader'
        if ext in ('.xlsx', '.xlsm'):
            return read_xlsx(path) or None, 'the built-in .xlsx reader'
        if ext in ('.html', '.htm'):
            return read_html(path) or None, 'the built-in HTML reader'
        if ext in ('.csv', '.tsv'):
            return read_csv(path) or None, 'the built-in CSV reader'
    except (zipfile.BadZipFile, KeyError, ElementTree.ParseError, StopIteration, csv.Error):
        pass
    if ext == '.pdf':
        text = _run(['pdftotext', '-enc', 'UTF-8', '-layout', str(path), '-'])
        if text:
            return text, 'pdftotext'
    if ext in ('.doc', '.rtf', '.odt', '.webarchive', '.wordml'):
        text = _run(['textutil', '-convert', 'txt', '-stdout', str(path)])
        if text:
            return text, 'textutil'
    return None, ''


# ---------------------------------------------------------------- ingest

def _free(base: str, taken) -> str:
    """`base`, or `base-2`, `base-3` … when a file of that name exists already."""
    name, n = base, 2
    while taken(name):
        name, n = f'{base}-{n}', n + 1
    return name


def _keep_original(cfg: C.Config, src: Path, name: str, move: bool) -> str:
    """Put the original where heavy files live and return how the Markdown file names it."""
    if cfg.storage and cfg.storage.is_dir():
        dst_dir, shown = cfg.storage / SOURCES, lambda n: f'`storage:{SOURCES}/{n}`'
    else:
        dst_dir, shown = inbox(cfg) / 'processed', lambda n: f'{INBOX}/processed/{n} (on the machine that ingested it)'
    dst_dir.mkdir(parents=True, exist_ok=True)
    stem, ext = Path(name).stem, src.suffix.lower()
    final = _free(stem, lambda s: (dst_dir / f'{s}{ext}').exists())
    dst = dst_dir / f'{final}{ext}'
    (shutil.move if move else shutil.copy2)(str(src), str(dst))
    return shown(dst.name)


def ingest_one(cfg: C.Config, src: Path, meeting: bool = False, day: Optional[str] = None,
               move: bool = True) -> str:
    on = day or R.today().isoformat()
    folder = MEETINGS_RAW if meeting else SOURCES
    base = f'{on}-{W.slug(src.stem)}'
    rel_dir = cfg.root / folder
    rel_dir.mkdir(parents=True, exist_ok=True)
    name = _free(base, lambda s: (rel_dir / f'{s}.md').exists())
    text, how = read(src)
    plain = src.suffix.lower() in TEXT
    if plain:
        original = f'{src.name} (its text is below, unchanged)'
        if move:
            src.unlink()                   # Markdown or plain text: the file below is the original
    else:
        original = _keep_original(cfg, src, f'{name}{src.suffix.lower()}', move)
    header = ['---', f'original: "{original}"', f'converted: {R.today().isoformat()}' + (f' ({how})' if how else ''),
              f'text: {"converted" if text else "pending"}', 'extracted: pending', '---', '']
    if text:
        body = text
    else:
        body = (f'No reader on this machine could open this {src.suffix.lower() or "file"}. Open the original and '
                f'write its text here, then set `text: written`.')
    (rel_dir / f'{name}.md').write_text('\n'.join(header) + '\n' + body.rstrip() + '\n', encoding='utf-8')
    return f'{folder}/{name}.md'


def waiting(cfg: C.Config) -> list:
    """(rel, text state) for every source and raw transcript not yet extracted."""
    out = []
    for folder in (SOURCES, MEETINGS_RAW):
        for p in sorted((cfg.root / folder).glob('*.md')) if (cfg.root / folder).is_dir() else []:
            m = HEADER.match(p.read_text(encoding='utf-8', errors='replace'))
            if m and re.search(r'^extracted: pending$', m.group(1), re.M):
                text = re.search(r'^text: (\S+)', m.group(1), re.M)
                out.append((p.relative_to(cfg.root).as_posix(), text.group(1) if text else 'converted'))
    return out


def run_inbox(cfg: C.Config) -> list:
    box = cfg.root / INBOX
    if not box.is_dir():
        return []
    done = []
    for src in sorted(p for p in box.iterdir() if p.is_file() and not p.name.startswith('.')):
        try:
            done.append((src.name, ingest_one(cfg, src)))
        except OSError as e:
            done.append((src.name, f'not ingested: {e}'))
    return done


def main(cfg: C.Config, files: list, meeting: bool = False, day: Optional[str] = None,
         list_only: bool = False, quiet: bool = False) -> int:
    if day and not re.fullmatch(r'\d{4}-\d\d-\d\d', day):
        print(f'ingest: --day must be YYYY-MM-DD, not "{day}"')
        return 2
    if not list_only:
        inbox(cfg)
        done = []
        for f in files:
            p = Path(f).expanduser()
            p = p if p.is_absolute() else Path.cwd() / p
            if not p.is_file():
                print(f'ingest: no file {f}')
                return 1
            inside = cfg.root / INBOX in p.resolve().parents
            done.append((p.name, ingest_one(cfg, p, meeting=meeting, day=day, move=inside)))
        if not files:
            done = run_inbox(cfg)
        for name, rel in done:
            print(f'ingest: {name} → {rel}')
    pending = waiting(cfg)
    if list_only or (pending and not quiet):
        if not pending:
            print('nothing waits to be extracted')
        else:
            print(f'{len(pending)} source(s) wait to be extracted into records (the ingest or meeting skill):')
            for rel, text in pending:
                print(f'· {rel}' + (' (no text yet: write it from the original)' if text == 'pending' else ''))
    return 0
