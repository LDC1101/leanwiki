"""The write path: what it writes, what it refuses, and what follows a write."""

from helpers import Wiki

TUESDAY = 'the-roastery-ships-wholesale-orders-on-tuesdays'


class Add(Wiki):
    def test_a_record_lands_with_its_ledger_event_and_its_index_line(self):
        out = self.add('The roastery ships wholesale orders on Tuesdays', '--governs', 'wholesale.shipping-day')
        self.assertIn(f'knowledge/logistics/{TUESDAY}.md', out)
        self.assertTrue(self.exists(f'knowledge/logistics/{TUESDAY}.md'))
        self.assertEqual([(e['event'], e['record'], e['actor']) for e in self.ledger()], [('add', TUESDAY, 'session')])
        self.assertIn(f'`{TUESDAY}`', self.read('knowledge/MEMORY.md'))
        self.assertIn(f'`{TUESDAY}` (domain)', self.read('knowledge/INDEX.md'))
        self.lw('check')

    def test_the_actor_comes_from_the_environment(self):
        self.lw('add', '--title', 'Green beans come from two importers', '--domain', 'product',
                '--source', 'said: CD, 2026-12-19', '--body', 'Two importers.',
                env=dict(self.env, LEANWIKI_ACTOR='agent:mail-review'))
        self.assertEqual(self.ledger()[-1]['actor'], 'agent:mail-review')

    def test_an_invalid_record_is_refused_and_nothing_is_written(self):
        cases = {
            'no source': ('add', '--title', 'A claim without a source', '--domain', 'product', '--body', 'x'),
            'unknown domain': ('add', '--title', 'A claim in no domain', '--domain', 'marketing',
                               '--source', 'said: AB, 2026-12-18', '--body', 'x'),
            'untracked path source': ('add', '--title', 'A claim citing a missing file', '--domain', 'product',
                                      '--source', 'docs/nowhere.md', '--body', 'x'),
            'weak authority without review': ('add', '--title', 'A guess about demand', '--domain', 'sales',
                                              '--source', 'said: AB, 2026-12-18', '--body', 'x',
                                              '--authority', 'inference'),
            'a title on two lines': ('add', '--title', 'First line\nsecond line', '--domain', 'product',
                                     '--source', 'said: AB, 2026-12-18', '--body', 'x'),
            'a crafted id': ('add', '--title', 'Escape attempt', '--domain', 'product', '--id', '../../escape',
                             '--source', 'said: AB, 2026-12-18', '--body', 'x'),
        }
        for name, args in cases.items():
            with self.subTest(name):
                self.lw(*args, code=1)
        self.assertEqual(self.ledger(), [])
        self.assertTrue(self.clean(), self.git('status', '--porcelain').stdout)
        self.assertFalse((self.root.parent / 'escape.md').exists())

    def test_a_similar_record_stops_an_add_until_the_writer_decides(self):
        self.add('The roastery ships wholesale orders on Tuesdays')
        out = self.add('Wholesale orders ship on Tuesdays at the roastery', code=3)
        self.assertIn(TUESDAY, out)
        self.add('Wholesale orders ship on Tuesdays at the roastery', 'logistics', None,
                 'said: AB, 2026-12-18', '--new')
        self.assertEqual(len(self.ledger()), 2)

    def test_a_second_current_record_for_the_same_question_is_refused(self):
        self.add('The roastery ships wholesale orders on Tuesdays', '--governs', 'wholesale.shipping-day')
        out = self.add('Wholesale goes out on Thursdays', 'logistics', None, 'said: CD, 2026-12-19',
                       '--governs', 'wholesale.shipping-day', '--new', code=1)
        self.assertIn('current for "wholesale.shipping-day" at once', out)


class Supersede(Wiki):
    def setUp(self):
        super().setUp()
        self.add('The roastery ships wholesale orders on Tuesdays', '--governs', 'wholesale.shipping-day')
        self.commit('First record')

    def test_the_old_record_moves_to_the_box_and_names_its_successor(self):
        self.lw('supersede', TUESDAY, '--title', 'Wholesale orders ship on Thursdays from January',
                '--source', 'said: CD, 2026-12-19', '--body', 'Thursdays from January.')
        self.assertFalse(self.exists(f'knowledge/logistics/{TUESDAY}.md'))
        old = self.read(f'knowledge/logistics/closed/{TUESDAY}.md')
        self.assertIn('status: "superseded"', old)
        self.assertIn('superseded_by: "wholesale-orders-ship-on-thursdays-from-january"', old)
        self.assertIn('governs: "wholesale.shipping-day"',
                      self.read('knowledge/logistics/wholesale-orders-ship-on-thursdays-from-january.md'))
        history = self.read('knowledge/HISTORY.md')
        self.assertIn('superseded 2026-12-20 by `knowledge/logistics/wholesale-orders-ship-on-thursdays-from-january.md`',
                      history)
        self.assertNotIn(TUESDAY, self.read('knowledge/MEMORY.md'))
        self.assertEqual(self.ledger()[-1]['event'], 'supersede')
        self.lw('check')
        self.commit('Supersede')

    def test_a_superseding_record_needs_a_source(self):
        self.lw('supersede', TUESDAY, '--title', 'Thursdays', '--body', 'x', code=1)

    def test_a_record_citing_one_that_closes_is_repointed_in_the_same_write(self):
        self.add('Cafe orders follow the wholesale day', 'sales', 'They go out with wholesale.',
                 f'knowledge/logistics/{TUESDAY}.md', '--new')
        self.commit('A record citing another')
        out = self.lw('retire', TUESDAY, '--why', 'the shipping day is no longer fixed',
                      '--evidence', 'said: AB, 2026-12-20')
        self.assertIn('source repointed: knowledge/sales/cafe-orders-follow-the-wholesale-day.md', out)
        self.assertIn(f'knowledge/logistics/closed/{TUESDAY}.md',
                      self.read('knowledge/sales/cafe-orders-follow-the-wholesale-day.md'))
        self.assertIn('may lean on', out)
        self.lw('check')
        self.git('add', 'knowledge/sales/cafe-orders-follow-the-wholesale-day.md')
        refused = self.git('commit', '-q', '-m', 'Only the repointed record')
        self.assertNotEqual(refused.returncode, 0, 'the gate let a record cite a file the commit leaves out')
        self.assertIn('is not a tracked file', refused.stdout + refused.stderr)
        self.commit('Retire')


class Confirm(Wiki):
    def test_several_records_are_confirmed_as_one_change(self):
        self.add('The roastery ships wholesale orders on Tuesdays')
        self.add('Green beans come from two importers', 'product')
        self.commit('Two records')
        env = dict(self.env, LEANWIKI_TODAY='2027-01-05')
        self.lw('confirm', TUESDAY, 'green-beans-come-from-two-importers', '--source', 'said: AB, 2027-01-05', env=env)
        self.assertIn('last_confirmed: 2027-01-05', self.read(f'knowledge/logistics/{TUESDAY}.md'))
        self.assertEqual([e['event'] for e in self.ledger()][-2:], ['confirm', 'confirm'])

    def test_a_closed_record_cannot_be_confirmed(self):
        self.add('The roastery ships wholesale orders on Tuesdays')
        self.lw('retire', TUESDAY, '--why', 'no longer fixed', '--evidence', 'said: AB, 2026-12-20')
        self.lw('confirm', TUESDAY, code=1)
