"""Tasks, decisions and numbers: their write paths, their exits and the gate."""

from helpers import Wiki


class Tasks(Wiki):
    def add_task(self, *extra, title='Publish the wholesale price list', done='file: docs/prices.md', code=0):
        return self.lw('task', 'add', '--title', title, '--owner', 'ab', '--done-when', done, *extra, code=code)

    def test_a_task_needs_an_owner_and_a_clause_that_says_what_closes_it(self):
        self.add_task(done='when it feels done', code=1)
        self.lw('task', 'add', '--title', 'x y z', '--owner', 'zz', '--done-when', 'said: AB', code=1)
        self.add_task('--rank', '1')
        self.assertIn("## What's next", self.read('STATE.md'))
        self.assertIn('1. Publish the wholesale price list (AB) `publish-the-wholesale-price-list`', self.read('STATE.md'))
        self.assertIn('| 1 | Publish the wholesale price list `publish-the-wholesale-price-list` | AB |', self.read('tasks/TASKS.md'))
        self.assertEqual(self.ledger()[-1]['kind'], 'task')
        self.lw('check')

    def test_the_upkeep_closes_a_task_when_its_file_is_committed(self):
        self.add_task('--rank', '1')
        self.commit('A task')
        (self.root / 'docs').mkdir()
        (self.root / 'docs' / 'prices.md').write_text('# Prices\n')
        self.commit('The price list')
        self.assertEqual(self.head_log(2), ['LeanWiki upkeep: close 1 task(s) on their evidence; views and ledger',
                                            'The price list'])
        self.assertTrue(self.exists('tasks/closed/publish-the-wholesale-price-list.md'))
        self.assertNotIn('publish-the-wholesale-price-list', self.read('STATE.md'))
        self.assertIn('Closed in the last 7 days', self.read('tasks/TASKS.md'))
        self.assertTrue(self.clean())

    def test_a_said_clause_is_never_closed_by_a_machine(self):
        self.add_task(done='said: AB')
        self.commit('A task')
        self.assertIn('nothing to retire, close or unrank', self.lw('upkeep'))

    def test_a_ranked_task_that_stops_moving_is_warned_then_unranked_and_a_note_keeps_it(self):
        self.add_task('--rank', '2', done='said: AB')
        self.add_task('--rank', '1', title='Call the new importer', done='said: AB')
        self.commit('Two ranked tasks')
        day15 = dict(self.env, LEANWIKI_TODAY='2027-01-04')
        self.lw('task', 'note', 'call-the-new-importer', 'left a message', env=day15)
        self.commit('A note', env=day15)
        self.assertIn('publish-the-wholesale-price-list: 15 day(s) without a note', self.lw('brief', env=day15))
        day22 = dict(self.env, LEANWIKI_TODAY='2027-01-11')
        (self.root / 'notes.md').write_text('x\n')
        self.commit('Something else', env=day22)
        task = self.read('tasks/publish-the-wholesale-price-list.md')
        self.assertNotIn('priority:', task)
        self.assertIn('rank removed (bookkeeping)', task)
        self.assertIn('priority: 1', self.read('tasks/call-the-new-importer.md'))

    def test_a_blocked_task_shows_what_it_waits_on(self):
        self.add_task(done='said: AB')
        self.lw('task', 'block', 'publish-the-wholesale-price-list', '--on', 'the new roast costs from CD')
        self.assertIn('waiting on the new roast costs from CD', self.read('STATE.md'))
        self.lw('check')


class Decisions(Wiki):
    def test_a_decision_is_superseded_by_naming_its_successor_and_one_is_live_per_question(self):
        self.lw('decide', 'add', '--title', 'Ship wholesale on Tuesdays', '--owner', 'ab', '--status', 'accepted',
                '--governs', 'wholesale.shipping-day', '--body', 'Tuesdays, because the carrier comes then.')
        self.lw('decide', 'add', '--title', 'Ship wholesale on Thursdays', '--owner', 'ab', '--status', 'accepted',
                '--governs', 'wholesale.shipping-day', '--body', 'Thursdays.', code=1)
        self.lw('decide', 'status', 'ship-wholesale-on-tuesdays', 'superseded', '--evidence', 'said: AB, 2026-12-20', code=1)
        self.lw('decide', 'supersede', 'ship-wholesale-on-tuesdays', '--title', 'Ship wholesale on Thursdays',
                '--owner', 'ab', '--body', 'Thursdays, the new carrier.', '--evidence', 'said: AB, 2026-12-20')
        old = self.read('decisions/ship-wholesale-on-tuesdays.md')
        self.assertIn('status: "superseded"', old)
        self.assertIn('superseded_by: "ship-wholesale-on-thursdays"', old)
        self.assertIn('Ship wholesale on Tuesdays `ship-wholesale-on-tuesdays` (superseded', self.read('decisions/INDEX.md'))
        self.lw('check')
        self.commit('Decisions')

    def test_a_decision_a_record_cites_cannot_be_overtaken_and_a_closed_one_is_not_reopened_by_evidence(self):
        self.lw('decide', 'add', '--title', 'Sell only whole beans', '--owner', 'ab', '--status', 'accepted',
                '--body', 'No ground coffee.')
        self.commit('A decision')
        self.add('Cafes get whole beans only', 'sales', 'No grinding for cafes.', 'decisions/sell-only-whole-beans.md')
        self.commit('A record citing it')
        out = self.lw('decide', 'status', 'sell-only-whole-beans', 'overtaken', '--evidence', 'said: AB, 2026-12-20', code=1)
        self.assertIn('cafes-get-whole-beans-only', out)
        self.lw('retire', 'cafes-get-whole-beans-only', '--why', 'we grind now', '--evidence', 'said: AB, 2026-12-20')
        self.lw('decide', 'status', 'sell-only-whole-beans', 'overtaken', '--evidence', 'said: AB, 2026-12-20')
        self.lw('decide', 'status', 'sell-only-whole-beans', 'accepted', '--evidence', 'said: AB, 2026-12-21', code=1)

    def test_a_task_closes_when_its_decision_reaches_the_status_it_names(self):
        self.lw('decide', 'add', '--title', 'Choose the second importer', '--owner', 'ab', '--body', 'Two offers.')
        self.lw('task', 'add', '--title', 'Settle the second importer', '--owner', 'ab',
                '--done-when', 'decision: choose-the-second-importer accepted')
        self.assertIn('Decisions waiting for a person', self.read('STATE.md'))
        self.commit('A decision and its task')
        self.lw('decide', 'status', 'choose-the-second-importer', 'accepted', '--evidence', 'said: AB, 2026-12-20')
        self.commit('Accepted')
        self.assertTrue(self.exists('tasks/closed/settle-the-second-importer.md'))


class Numbers(Wiki):
    def test_a_number_is_shown_named_when_old_and_never_removed_without_a_replacement(self):
        self.lw('fact', 'set', 'stock.green-kg', '420', '--unit', 'kg', '--ttl', '14', '--source', 'said: CD, 2026-12-20',
                '--label', 'Green coffee in stock')
        self.assertIn('- **Green coffee in stock**: 420 kg _(as of 2026-12-20, check by 2027-01-03)_', self.read('STATE.md'))
        self.commit('A number')
        self.assertIn('stock.green-kg = 420 (15 day(s) over)', self.lw('brief', env=dict(self.env, LEANWIKI_TODAY='2027-01-18')))
        facts = self.root / 'facts.yaml'
        facts.write_text('{}\n')
        out = self.lw('check', code=1)
        self.assertIn('stock.green-kg was removed from facts.yaml without a record', out)
        self.commit('Remove it quietly', code=1)
        self.git('checkout', 'HEAD', '--', 'facts.yaml')
        self.lw('fact', 'retire', 'stock.green-kg', '--why', 'obsolete', '--reason', 'stock lives in the shop now',
                '--source', 'commit: abcdef1', code=1)
        self.lw('fact', 'set', 'stock.green-kg-warehouse', '300', '--source', 'said: CD, 2026-12-20')
        self.lw('fact', 'retire', 'stock.green-kg', '--why', 'replaced', '--by', 'stock.green-kg-warehouse',
                '--reason', 'counted per warehouse now', '--source', 'said: CD, 2026-12-20')
        self.lw('check')
        self.commit('Replace the number')

    def test_verify_runs_the_command_and_records_what_it_prints(self):
        self.lw('fact', 'set', 'orders.open', '3', '--source', 'said: AB, 2026-12-20')
        facts = self.root / 'facts.yaml'
        facts.write_text(facts.read_text().replace('value: 3', 'value: 3\n  verify: echo 5'))
        self.lw('fact', 'verify')
        self.assertIn('value: 5', facts.read_text())
        self.assertIn('source: \'verify: echo 5\'', facts.read_text())
