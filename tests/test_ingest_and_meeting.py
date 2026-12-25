"""The inbox: documents become searchable Markdown, originals go to storage; the meeting tools."""

import json
import zipfile

from helpers import Wiki

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
A = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"'
S = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'


def docx(path):
    def p(text, style=None, listed=False):
        ppr = ''
        if style or listed:
            ppr = '<w:pPr>' + (f'<w:pStyle w:val="{style}"/>' if style else '') + \
                  ('<w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr>' if listed else '') + '</w:pPr>'
        return f'<w:p>{ppr}<w:r><w:t>{text}</w:t></w:r></w:p>'
    cell = lambda t: f'<w:tc>{p(t)}</w:tc>'
    table = '<w:tbl>' + ''.join('<w:tr>' + ''.join(cell(c) for c in row) + '</w:tr>'
                                for row in (('Qty', 'Price'), ('1000', '4.10'), ('5000', '3.80'))) + '</w:tbl>'
    body = (p('Supplier offer', 'Heading1') + p('Bags ship from the mill in Porto.') + p('Lead time 6 weeks', listed=True)
            + table)
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('word/document.xml', f'<w:document {W}><w:body>{body}</w:body></w:document>')


def pptx(path):
    slide = lambda texts: f'<p:sld {A}><p:cSld><p:spTree>' + ''.join(
        f'<p:sp><p:txBody><a:p><a:r><a:t>{t}</a:t></a:r></a:p></p:txBody></p:sp>' for t in texts) + '</p:spTree></p:cSld></p:sld>'
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('ppt/slides/slide2.xml', slide(['Prices for 2027', 'Wholesale up 5 percent']))
        z.writestr('ppt/slides/slide1.xml', slide(['Plan', 'Open a second roastery']))
        z.writestr('ppt/notesSlides/notesSlide2.xml', slide(['Say that cafes keep their price', '2']))


def xlsx(path, rows=3):
    sheet = lambda data: f'<worksheet {S}><sheetData>' + ''.join(
        f'<row r="{i}">' + ''.join(c for c in data(i)) + '</row>' for i in range(1, rows + 1)) + '</sheetData></worksheet>'
    first = lambda i: [f'<c r="A{i}" t="s"><v>0</v></c>', f'<c r="C{i}"><v>{i * 10}</v></c>'] if i > 1 else \
        ['<c r="A1" t="s"><v>1</v></c>', '<c r="C1" t="inlineStr"><is><t>Bags</t></is></c>']
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('xl/workbook.xml', f'<workbook {S}><sheets><sheet name="Stock" sheetId="1" r:id="rId1"/>'
                                      f'<sheet name="Empty" sheetId="2" r:id="rId2"/></sheets></workbook>')
        z.writestr('xl/_rels/workbook.xml.rels',
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Target="worksheets/sheet2.xml"/>'
                   '</Relationships>')
        z.writestr('xl/sharedStrings.xml', f'<sst {S}><si><t>Arabica</t></si><si><t>Bean</t></si></sst>')
        z.writestr('xl/worksheets/sheet1.xml', sheet(first))
        z.writestr('xl/worksheets/sheet2.xml', f'<worksheet {S}><sheetData/></worksheet>')


class Inbox(Wiki):
    config_extra = 'storage: ../storage\n'

    def setUp(self):
        super().setUp()
        self.storage = self.root.parent / 'storage'
        self.storage.mkdir()
        self.box = self.root / 'inbox'

    def test_setup_makes_an_inbox_that_git_ignores(self):
        self.assertTrue(self.box.is_dir())
        (self.box / 'offer.pdf').write_bytes(b'%PDF-1.4')
        self.assertEqual(self.git('status', '--porcelain').stdout.strip(), '')

    def test_office_files_become_markdown_and_the_originals_go_to_storage(self):
        docx(self.box / 'Offer 2027.docx')
        pptx(self.box / 'plan.pptx')
        xlsx(self.box / 'stock.xlsx')
        out = self.lw('ingest')
        self.assertIn('Offer 2027.docx → sources/2026-12-20-offer-2027.md', out)
        offer = self.read('sources/2026-12-20-offer-2027.md')
        self.assertIn('original: "`storage:sources/2026-12-20-offer-2027.docx`"', offer)
        self.assertIn('text: converted', offer)
        self.assertIn('## Supplier offer', offer)
        self.assertIn('- Lead time 6 weeks', offer)
        self.assertIn('| Qty | Price |\n|---|---|\n| 1000 | 4.10 |', offer)
        plan = self.read('sources/2026-12-20-plan.md')
        self.assertLess(plan.index('## Slide 1: Plan'), plan.index('## Slide 2: Prices for 2027'))
        self.assertIn('Notes: Say that cafes keep their price', plan)
        stock = self.read('sources/2026-12-20-stock.md')
        self.assertIn('## Stock\n\n| Bean |  | Bags |\n|---|---|---|\n| Arabica |  | 20 |', stock)
        self.assertEqual(sorted(p.name for p in (self.storage / 'sources').iterdir()),
                         ['2026-12-20-offer-2027.docx', '2026-12-20-plan.pptx', '2026-12-20-stock.xlsx'])
        self.assertEqual([p.name for p in self.box.iterdir()], ['.gitignore'])
        self.lw('check')
        self.commit('Sources')
        hits = json.loads(self.lw('search', 'mill Porto', '--json'))
        self.assertEqual(hits[0]['path'], 'sources/2026-12-20-offer-2027.md')

    def test_a_long_sheet_is_cut_and_says_so(self):
        xlsx(self.box / 'big.xlsx', rows=520)
        self.lw('ingest')
        self.assertIn('… 20 more row(s) in the original', self.read('sources/2026-12-20-big.md'))

    def test_a_file_no_reader_opens_waits_for_the_agent_and_the_session_start_says_so(self):
        (self.box / 'shelf.png').write_bytes(b'\x89PNG\r\n')
        out = self.lw('brief')
        self.assertIn('Ingested from the inbox: shelf.png → sources/2026-12-20-shelf.md', out)
        self.assertIn('sources/2026-12-20-shelf.md (no text yet: write it from the original)', out)
        self.assertIn('text: pending', self.read('sources/2026-12-20-shelf.md'))
        self.assertTrue((self.storage / 'sources' / '2026-12-20-shelf.png').exists())

    def test_extracted_sources_stop_waiting(self):
        (self.box / 'note.txt').write_text('The cafe on Main Street pays within 14 days.\n')
        self.lw('ingest')
        self.assertIn('1 source(s) wait', self.lw('ingest', '--list'))
        src = self.root / 'sources' / '2026-12-20-note.md'
        self.assertIn('The cafe on Main Street pays within 14 days.', src.read_text())
        self.assertFalse((self.storage / 'sources').exists(), 'plain text is its own original')
        src.write_text(src.read_text().replace('extracted: pending', 'extracted: 2026-12-20'))
        self.assertIn('nothing waits', self.lw('ingest', '--list'))
        self.assertNotIn('wait to be extracted', self.lw('brief'))

    def test_a_file_from_elsewhere_is_copied_and_a_name_taken_twice_gets_a_number(self):
        outside = self.root.parent / 'Downloads'
        outside.mkdir()
        (outside / 'prices.csv').write_text('item,price\nbag,4.10\n')
        self.lw('ingest', str(outside / 'prices.csv'))
        self.lw('ingest', str(outside / 'prices.csv'))
        self.assertTrue((outside / 'prices.csv').exists())
        self.assertIn('| bag | 4.10 |', self.read('sources/2026-12-20-prices.md'))
        self.assertTrue(self.exists('sources/2026-12-20-prices-2.md'))
        self.assertTrue((self.storage / 'sources' / '2026-12-20-prices-2.csv').exists())

    def test_a_transcript_goes_to_meetings_raw_with_its_day(self):
        (self.root.parent / 'weekly.txt').write_text('AB: we ship on Thursdays from January.\n')
        self.lw('ingest', str(self.root.parent / 'weekly.txt'), '--meeting', '--day', '2026-12-18')
        self.assertIn('we ship on Thursdays', self.read('meetings/raw/2026-12-18-weekly.md'))
        self.assertIn('meetings/raw/2026-12-18-weekly.md', self.lw('ingest', '--list'))


class InboxWithoutStorage(Wiki):
    def test_without_a_storage_folder_the_original_stays_in_the_ignored_inbox(self):
        docx(self.root / 'inbox' / 'offer.docx')
        self.lw('ingest')
        self.assertIn('original: "inbox/processed/2026-12-20-offer.docx (on the machine that ingested it)"',
                      self.read('sources/2026-12-20-offer.md'))
        self.assertTrue((self.root / 'inbox' / 'processed' / '2026-12-20-offer.docx').exists())
        self.commit('A source')
        self.assertEqual(self.git('ls-files', 'inbox').stdout, '')


class MeetingTools(Wiki):
    def test_the_meeting_prompts_name_the_transcript_and_the_notes(self):
        out = self.lw('prompt', 'meeting', '--file', 'meetings/raw/2026-12-18-weekly.md')
        self.assertIn('You write the clean notes to `meetings/2026-12-18-weekly.md`', out)
        self.assertIn('--source meetings/2026-12-18-weekly.md', out)
        self.assertNotIn('{', out.replace('{{', '').split('## The notes format')[0])
        review = self.lw('prompt', 'meeting-review', '--file', 'meetings/2026-12-18-weekly.md')
        self.assertIn('the clean notes `meetings/2026-12-18-weekly.md`', review)

    def test_a_decision_and_a_task_carry_the_meeting_day_and_nobody_named(self):
        self.lw('decide', 'add', '--title', 'Wholesale ships on Thursdays', '--owner', 'ab', '--status', 'accepted',
                '--decided-on', '2026-12-18', '--body', 'Decided in meetings/2026-12-18-weekly.md.')
        self.assertIn('decided_on: 2026-12-18', self.read('decisions/wholesale-ships-on-thursdays.md'))
        self.lw('decide', 'add', '--title', 'Later', '--owner', 'ab', '--body', 'x', '--decided-on', '2027-01-05', code=1)
        self.lw('task', 'add', '--title', 'Tell the cafes about Thursdays', '--owner', 'unassigned',
                '--done-when', 'said: AB')
        self.lw('task', 'add', '--title', 'Someone unknown', '--owner', 'zz', '--done-when', 'said: AB', code=1)
        self.lw('check')
        self.assertIn('UNASSIGNED', self.read('tasks/TASKS.md'))
