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
        self.assertIn('3 record(s), 2 kept, 1 dropped; 0 finding(s), 0 lost', self.lw('migrate', 'check', 'NOTES.md'))
        self.lw('migrate', 'apply', 'NOTES.md')

        shipping = self.read('knowledge/logistics/wholesale-orders-ship-on-tuesdays.md')
        self.assertIn('first_seen: 2026-10-03', shipping)
        self.assertIn('migrated_from: "NOTES.md:7"', shipping)
        self.assertIn('Cafes count as wholesale.', shipping)
        self.assertIn('- The regional carrier picks up at 3 pm.', shipping)
        self.assertIn('**We never discount below 15 percent.**', self.read('knowledge/MEMORY.md'))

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
