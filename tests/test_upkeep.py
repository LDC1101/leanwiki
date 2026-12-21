"""The exits and the upkeep: what runs without a person, and when it stands down."""

from helpers import Wiki

STATE_ID = 'ab-is-at-the-trade-fair-until-friday'


class StateExpiry(Wiki):
    def setUp(self):
        super().setUp()
        self.add('AB is at the trade fair until Friday', 'sales', 'Mail in the evening only.', 'said: AB, 2026-12-20',
                 '--scope', 'state')
        self.commit('A state record')

    def at(self, day):
        return dict(self.env, LEANWIKI_TODAY=day)

    def test_it_is_listed_as_not_to_be_trusted_after_its_check_by_day(self):
        self.assertNotIn(STATE_ID, self.lw('brief', env=self.at('2027-01-03')))
        self.assertIn(STATE_ID, self.lw('brief', env=self.at('2027-01-05')))

    def test_a_dry_run_says_what_it_would_retire_and_writes_nothing(self):
        out = self.lw('upkeep', env=self.at('2027-01-10'))
        self.assertIn(f'would retire {STATE_ID}', out)
        self.assertTrue(self.clean())
        self.assertIn('nothing to retire', self.lw('upkeep', env=self.at('2027-01-09')))

    def test_a_commit_after_the_grace_week_retires_it_and_the_upkeep_commits_that_itself(self):
        (self.root / 'notes.md').write_text('notes\n')
        self.commit('Add notes', env=self.at('2027-01-10'))
        self.assertEqual(self.head_log(2), ['LeanWiki upkeep: retire 1 unconfirmed state record(s); views and ledger',
                                            'Add notes'])
        self.assertTrue(self.clean(), self.git('status', '--porcelain').stdout)
        self.assertTrue(self.exists(f'knowledge/sales/closed/{STATE_ID}.md'))
        self.assertIn('_No state recorded yet._', self.read('STATE.md'))
        last = self.ledger()[-1]
        self.assertEqual((last['event'], last['record'], last['actor']), ('retire', STATE_ID, 'job:upkeep'))
        self.assertIn('retired 1 record(s)', self.lw('status', env=self.at('2027-01-10')))

    def test_confirming_it_renews_it(self):
        self.lw('confirm', STATE_ID, '--source', 'said: AB, 2027-01-02', env=self.at('2027-01-02'))
        self.commit('Confirm', env=self.at('2027-01-02'))
        self.assertIn('nothing to retire', self.lw('upkeep', env=self.at('2027-01-10')))


class StandsDown(Wiki):
    def setUp(self):
        super().setUp()
        self.add('The roastery ships wholesale orders on Tuesdays')
        self.commit('A record')

    def test_a_record_mid_edit_stops_the_upkeep_commit_and_leaves_a_note_for_the_next_session(self):
        path = self.root / 'knowledge' / 'logistics' / 'the-roastery-ships-wholesale-orders-on-tuesdays.md'
        path.write_text(path.read_text().replace('Recorded for the test.', 'Recorded for the test, edited.'))
        (self.root / 'notes.md').write_text('notes\n')
        self.git('add', 'notes.md')
        self.git('commit', '-q', '-m', 'Only the notes')
        self.assertEqual(self.head_log(1), ['Only the notes'])
        brief = self.lw('brief')
        self.assertIn('LEFT FOR THIS SESSION', brief)
        self.assertIn('records have uncommitted changes', brief)
        self.commit('The edit')
        self.lw('upkeep', '--commit')
        self.assertNotIn('LEFT FOR THIS SESSION', self.lw('brief'))

    def test_views_and_ledger_lines_left_behind_by_a_selective_commit_are_committed(self):
        self.add('Green beans come from two importers', 'product')
        self.git('add', 'knowledge/product/green-beans-come-from-two-importers.md')
        self.git('commit', '-q', '-m', 'Only the record')
        self.assertEqual(self.head_log(2), ['LeanWiki upkeep: views and ledger', 'Only the record'])
        self.assertTrue(self.clean(), self.git('status', '--porcelain').stdout)
        self.lw('check')

    def test_a_rewritten_ledger_is_refused_by_the_gate(self):
        path = self.root / 'knowledge' / 'ledger.jsonl'
        path.write_text('')
        self.assertIn('no longer starts with what the last commit held', self.lw('check', code=1))
