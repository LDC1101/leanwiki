"""The migration: a prose file becomes records, and nothing is lost on the way."""

import yaml

from helpers import Wiki

NOTES = """# Team notes

Everything we know, appended as we went.

## Logistics

- Wholesale orders ship on Tuesdays (2026-10-03). Cut-off is Monday noon.
  Cafes count as wholesale.
- The regional carrier picks up at 3 pm.

## Sales

| Customer | Terms |
|---|---|
| Cafe North | 30 days |
| Cafe South | prepaid |

We never discount below 15 percent.

## Old

- The roaster used to be in the garage.
"""


class Migrate(Wiki):
    def setUp(self):
        super().setUp()
        (self.root / 'NOTES.md').write_text(NOTES)
        self.commit('Hand-written notes')

    def overlay(self):
        return self.root / '.leanwiki' / 'migrations' / 'notes-md.yaml'

    def classify(self, decide):
        path = self.overlay()
        data = yaml.safe_load(path.read_text())
        for u in data['units']:
            u.update(decide(u['text']))
        path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True))

    @staticmethod
    def decide(text):
        if text.startswith('Everything we know'):
            return {'action': 'keep'}
        if text.startswith('- Wholesale'):
            return {'action': 'record', 'title': 'Wholesale orders ship on Tuesdays', 'domain': 'logistics',
                    'governs': 'wholesale.shipping-day'}
        if text.startswith('- The regional carrier'):
            return {'action': 'join', 'into': 'wholesale-orders-ship-on-tuesdays'}
        if 'Cafe North' in text:
            return {'action': 'record', 'title': 'Cafe North pays within 30 days', 'domain': 'sales',
                    'scope': 'reference'}
        if 'Cafe South' in text:
            return {'action': 'keep'}
        if text.startswith('We never discount'):
            return {'action': 'record', 'title': 'We never discount below 15 percent', 'domain': 'sales',
                    'scope': 'core'}
        return {'action': 'drop', 'reason': 'history of the premises, kept in the git log'}

    def test_skeleton_lists_every_unit_and_structure_is_left_out(self):
        self.lw('migrate', 'skeleton', 'NOTES.md')
        texts = [u['text'] for u in yaml.safe_load(self.overlay().read_text())['units']]
        self.assertEqual(len(texts), 7)
        self.assertIn('- Wholesale orders ship on Tuesdays (2026-10-03). Cut-off is Monday noon.\n  Cafes count as wholesale.',
                      texts)
        self.assertFalse(any(t.startswith(('#', '|---', '| Customer')) for t in texts))

    def test_check_refuses_until_every_unit_is_classified(self):
        self.lw('migrate', 'skeleton', 'NOTES.md')
        out = self.lw('migrate', 'check', 'NOTES.md', code=1)
        self.assertIn('no action', out)
        self.classify(lambda t: {'action': 'drop'} if t.startswith('- The roaster') else self.decide(t))
        self.assertIn('a drop needs a reason', self.lw('migrate', 'check', 'NOTES.md', code=1))

    def test_apply_writes_the_records_keeps_what_stays_and_loses_nothing(self):
        self.lw('migrate', 'skeleton', 'NOTES.md')
        self.classify(self.decide)
        self.assertIn('3 record(s), 0 task(s), 2 kept, 1 dropped; 0 finding(s), 0 lost', self.lw('migrate', 'check', 'NOTES.md'))
        self.lw('migrate', 'apply', 'NOTES.md')

        shipping = self.read('knowledge/logistics/wholesale-orders-ship-on-tuesdays.md')
        self.assertIn('first_seen: 2026-10-03', shipping)
        self.assertIn('migrated_from: "NOTES.md:7"', shipping)
        self.assertIn('Cafes count as wholesale.', shipping)
        self.assertIn('- The regional carrier picks up at 3 pm.', shipping)
        self.assertIn('We never discount below 15 percent. <!--we-never-discount-below-15-percent-->', self.read('knowledge/MEMORY.md'))

        notes = self.read('NOTES.md')
        self.assertTrue(notes.startswith('# Team notes\n\n> 3 entries of this file moved to records on 2026-12-20'))
        self.assertIn('Everything we know, appended as we went.', notes)
        self.assertIn('## Sales\n\n| Customer | Terms |\n|---|---|\n| Cafe South | prepaid |', notes)
        self.assertNotIn('Wholesale', notes)
        self.assertNotIn('## Old', notes)

        self.assertEqual({e['actor'] for e in self.ledger()}, {'migration'})
        self.lw('check')
        self.commit('Migrate the notes')

    def test_a_file_edited_after_the_skeleton_is_refused_until_it_is_classified_again(self):
        self.lw('migrate', 'skeleton', 'NOTES.md')
        self.classify(self.decide)
        (self.root / 'NOTES.md').write_text(NOTES.replace('3 pm', '4 pm'))
        self.commit('Edit the notes')
        out = self.lw('migrate', 'apply', 'NOTES.md', code=1)
        self.assertIn('not in the overlay', out)
        self.assertFalse(self.exists('knowledge/logistics/wholesale-orders-ship-on-tuesdays.md'))
        self.lw('migrate', 'skeleton', 'NOTES.md')
        self.classify(self.decide)
        self.lw('migrate', 'apply', 'NOTES.md')

    def test_an_uncommitted_file_is_refused(self):
        (self.root / 'NOTES.md').write_text(NOTES + '\nA late line.\n')
        self.assertIn('uncommitted changes', self.lw('migrate', 'skeleton', 'NOTES.md', code=1))


DATED = """# Memory

## Format

```
## YYYY-MM-DD, Short title
**Learning:** one sentence
```

## 2026-04-21, Company name is Kanon

**Context:** Decided in the naming session.
**Learning:** The company is called Kanon.
"""


class DatedSections(Wiki):
    def test_a_code_block_is_one_unit_and_a_heading_dates_the_units_under_it(self):
        (self.root / 'MEM.md').write_text(DATED)
        self.commit('Dated memory')
        self.lw('migrate', 'skeleton', 'MEM.md')
        path = self.root / '.leanwiki' / 'migrations' / 'mem-md.yaml'
        data = yaml.safe_load(path.read_text())
        texts = [u['text'] for u in data['units']]
        self.assertEqual(len(texts), 2, texts)
        self.assertTrue(texts[0].startswith('```') and texts[0].endswith('```'))
        self.assertEqual(data['units'][1]['section'], '2026-04-21, Company name is Kanon')
        data['units'][0].update(action='keep')
        data['units'][1].update(action='record', title='The company is called Kanon', domain='product')
        path.write_text(yaml.safe_dump(data, sort_keys=False))
        self.lw('migrate', 'apply', 'MEM.md')
        self.assertIn('first_seen: 2026-04-21', self.read('knowledge/product/the-company-is-called-kanon.md'))


TODO = """# To do

- [x] Move to the new carrier (2026-09-12)
- [ ] Publish the price list
"""


class TasksAndNotes(Wiki):
    def test_a_todo_list_becomes_tasks_and_a_note_corrects_without_rewriting(self):
        (self.root / 'TODO.md').write_text(TODO + '\nThe carrier comes on Tuesdays.\n')
        self.commit('A to-do list')
        self.lw('migrate', 'skeleton', 'TODO.md')
        path = self.root / '.leanwiki' / 'migrations' / 'todo-md.yaml'
        data = yaml.safe_load(path.read_text())
        for u in data['units']:
            if 'new carrier' in u['text']:
                u.update(action='task', title='Move to the new carrier', owner='ab', done_when='said: AB', status='done')
            elif 'price list' in u['text']:
                u.update(action='task', title='Publish the price list', owner='cd', done_when='file: docs/prices.md', rank=1)
            else:
                u.update(action='record', title='The carrier comes on Tuesdays', domain='logistics', note='since January it comes on Thursdays')
        path.write_text(yaml.safe_dump(data, sort_keys=False))
        self.assertIn('1 record(s), 2 task(s)', self.lw('migrate', 'check', 'TODO.md'))
        out = self.lw('migrate', 'apply', 'TODO.md')
        self.assertIn('To undo only this migration: git checkout -- TODO.md', out)
        self.assertNotIn('git checkout -- .', out)
        self.assertTrue(self.exists('tasks/closed/move-to-the-new-carrier.md'))
        self.assertIn('opened: 2026-09-12', self.read('tasks/closed/move-to-the-new-carrier.md'))
        self.assertIn('1. Publish the price list (CD)', self.read('STATE.md'))
        record = self.read('knowledge/logistics/the-carrier-comes-on-tuesdays.md')
        self.assertIn('The carrier comes on Tuesdays.', record)
        self.assertIn('_Note at the migration, 2026-12-20: since January it comes on Thursdays_', record)
        self.lw('check')
        self.commit('Migrate the to-do list')
