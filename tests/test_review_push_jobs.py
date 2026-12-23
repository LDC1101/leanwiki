"""The weekly review with two agents, the push, the job ledger with its alerts, and the benchmark."""

import json
import subprocess
import sys
from pathlib import Path

import yaml

from helpers import Wiki

FAKE = Path(__file__).resolve().parent / 'fake_agent.py'


class WithAgent(Wiki):
    def setUp(self):
        super().setUp()
        cfg = self.root / 'leanwiki.yaml'
        cfg.write_text(cfg.read_text() + f'agent: [python3, "{FAKE}", "{{prompt}}", "{{settings}}"]\n')
        self.log = self.root.parent / 'agent.log'
        self.env['FAKE_LOG'] = str(self.log)
        self.commit('Use the test agent')


class Review(WithAgent):
    def setUp(self):
        super().setUp()
        self.add('Wholesale orders ship on Tuesdays', 'logistics', 'Tuesdays, cut-off Monday noon.')
        self.add('Wholesale orders go out on Tuesdays', 'logistics', 'Tuesdays, the cut-off is Monday noon.', 'said: AB, 2026-12-18', '--new')
        self.commit('Two records that say the same')

    def test_the_candidates_name_the_duplicate_with_fingerprints(self):
        self.lw('review', 'init')
        data = yaml.safe_load(self.read('reviews/2026-12-20.yaml'))
        dup = data['candidates']['duplicates'][0]
        self.assertEqual(sorted(dup['records']), ['wholesale-orders-go-out-on-tuesdays', 'wholesale-orders-ship-on-tuesdays'])
        self.assertEqual(len(dup['fingerprints']), 2)
        data['declined'] = [{'records': dup['records'], 'fingerprints': dup['fingerprints'], 'why': 'two claims'}]
        (self.root / 'reviews' / '2026-12-20.yaml').write_text(yaml.safe_dump(data))
        self.lw('review', 'init', '--day', '2026-12-27')
        again = yaml.safe_load(self.read('reviews/2026-12-27.yaml'))
        self.assertEqual(again['candidates']['duplicates'], [], 'a declined candidate came back unchanged')

    def test_the_job_merges_what_the_reviewer_kept_turns_a_flag_into_a_task_and_commits(self):
        self.env['FAKE_PROPOSALS'] = json.dumps([{
            'id': 'p01', 'kind': 'learning', 'action': 'merge',
            'records': ['wholesale-orders-ship-on-tuesdays', 'wholesale-orders-go-out-on-tuesdays'],
            'evidence': ['said: AB, 2026-12-18'], 'why': 'Both say the same.',
            'new': {'title': 'Wholesale ships every Tuesday', 'body': 'Every Tuesday; the cut-off is Monday noon.'}}])
        self.env['FAKE_FLAGS'] = json.dumps([{'id': 'f01', 'question': 'Do cafes count as wholesale?', 'owner': 'ab',
                                              'why': 'Two notes disagree.', 'sources': ['NOTES.md']}])
        self.lw('review', 'run')
        self.assertTrue(self.exists('knowledge/logistics/closed/wholesale-orders-ship-on-tuesdays.md'))
        self.assertTrue(self.exists('knowledge/logistics/closed/wholesale-orders-go-out-on-tuesdays.md'))
        self.assertIn('supersedes:', self.read('knowledge/logistics/wholesale-ships-every-tuesday.md'))
        self.assertTrue(self.exists('tasks/decide-do-cafes-count-as-wholesale.md'))
        self.assertIn('1. Do cafes count as wholesale? (AB)', self.read('STATE.md'))
        self.assertTrue(self.head_log(1)[0].startswith('Weekly review 2026-12-20: 1 applied, 0 skipped, 1 flag(s)'))
        self.assertTrue(self.clean(), self.git('status', '--porcelain').stdout)
        calls = [json.loads(line) for line in self.log.read_text().splitlines()]
        self.assertEqual(len(calls), 2)
        perms = calls[0]['settings']['permissions']
        self.assertIn('Bash(rm:*)', perms['deny'])
        self.assertTrue(any(r.startswith('Edit(//') and r.endswith('reviews/2026-12-20.yaml)') for r in perms['allow']))

    def test_a_long_flag_question_still_becomes_a_task(self):
        question = ('Does adopting the new record format supersede the old page template and the earlier decision '
                    'against frontmatter, and if so, should a new decision record that explicitly?')
        self.env['FAKE_FLAGS'] = json.dumps([{'id': 'f01', 'question': question, 'owner': 'ab', 'why': 'w', 'sources': []}])
        self.lw('review', 'run')
        tasks = list((self.root / 'tasks').glob('decide-*.md'))
        self.assertEqual(len(tasks), 1)
        self.assertIn(question, tasks[0].read_text())

    def test_a_dropped_proposal_and_a_stale_fingerprint_are_not_applied(self):
        self.env['FAKE_PROPOSALS'] = json.dumps([{
            'id': 'p01', 'kind': 'learning', 'action': 'retire', 'records': ['wholesale-orders-go-out-on-tuesdays'],
            'evidence': ['said: AB, 2026-12-18'], 'why': 'Duplicate.'}])
        self.env['FAKE_VERDICT'] = 'drop'
        self.lw('review', 'run')
        self.assertTrue(self.exists('knowledge/logistics/wholesale-orders-go-out-on-tuesdays.md'))
        data = yaml.safe_load(self.read('reviews/2026-12-20.yaml'))
        self.assertEqual(data['proposals'][0]['outcome'], 'not applied: dropped by the reviewer')

    def test_a_failing_agent_stops_the_job_before_anything_is_applied(self):
        self.env['FAKE_FAIL'] = '1'
        out = self.lw('review', 'run', code=1)
        self.assertIn('the curator failed', out)
        self.assertEqual(self.head_log(1), ['Two records that say the same'])


class Benchmark(WithAgent):
    def setUp(self):
        super().setUp()
        self.add('Wholesale orders ship on Tuesdays', 'logistics', 'Tuesdays, cut-off Monday noon.')
        (self.root / 'eval').mkdir()
        (self.root / 'eval' / 'questions.yaml').write_text(yaml.safe_dump({'cases': [{
            'id': 'wholesale-day', 'kind': 'fact', 'q': 'On which day do wholesale orders ship?',
            'gold': ['knowledge/logistics/wholesale-orders-ship-on-tuesdays.md'], 'expect': ['tuesday'],
            'forbid': ['thursday'], 'quote': 'Tuesdays, cut-off Monday noon.'}]}))
        self.commit('A record and its question')

    def test_check_retrieval_answers_and_a_lost_case_between_two_runs(self):
        self.lw('eval', 'check')
        self.env['FAKE_ANSWERS'] = json.dumps({'wholesale': 'On Tuesdays (knowledge/logistics/…).'})
        self.assertIn('answers 1/1', self.lw('eval', 'run'))
        self.assertIn('retrieval 1/1', self.lw('eval', 'run', '--retrieval-only'))
        before = sorted((self.root / 'eval' / 'results').glob('*[0-9a-f].json'))[0]
        self.env['FAKE_ANSWERS'] = json.dumps({'wholesale': 'On Thursdays.'})
        (self.root / 'x.md').write_text('x\n')
        self.commit('Another commit')
        self.lw('eval', 'run')
        after = [p for p in sorted((self.root / 'eval' / 'results').glob('*.json')) if 'retrieval' not in p.name and p != before][0]
        out = self.lw('eval', 'compare', str(before), str(after), code=1)
        self.assertIn('lost: wholesale-day', out)

    def test_a_key_that_does_not_match_its_quote_is_refused(self):
        path = self.root / 'eval' / 'questions.yaml'
        path.write_text(path.read_text().replace("- tuesday", "- wednesday"))
        self.assertIn('does not match its own quote', self.lw('eval', 'check', code=1))


class Push(Wiki):
    def setUp(self):
        super().setUp()
        self.remote = self.root.parent / 'remote.git'
        subprocess.run(['git', 'init', '-q', '--bare', '-b', 'main', str(self.remote)], check=True, env=self.env)
        self.git('remote', 'add', 'origin', str(self.remote))
        self.git('push', '-q', '-u', 'origin', 'main')

    def remote_log(self):
        return subprocess.run(['git', '-C', str(self.remote), 'log', '--format=%s', '-3'], capture_output=True,
                              text=True, env=self.env).stdout.splitlines()

    def test_push_sends_new_commits_and_rebases_onto_a_colleagues_work(self):
        other = self.root.parent / 'colleague'
        subprocess.run(['git', 'clone', '-q', str(self.remote), str(other)], check=True, env=self.env)
        (other / 'theirs.md').write_text('theirs\n')
        subprocess.run(['git', '-C', str(other), 'add', '-A'], check=True, env=self.env)
        subprocess.run(['git', '-C', str(other), '-c', 'core.hooksPath=/dev/null', 'commit', '-q', '-m', 'Their commit'],
                       check=True, env=self.env)
        subprocess.run(['git', '-C', str(other), 'push', '-q'], check=True, env=self.env)
        self.add('Wholesale orders ship on Tuesdays')
        self.commit('Our record', env=dict(self.env, LEANWIKI_JOB='test'))
        self.lw('push')
        self.assertEqual(self.remote_log()[:2], ['Our record', 'Their commit'])
        self.assertNotIn('LEFT FOR THIS SESSION', self.lw('brief'))

    def test_two_people_writing_the_same_claim_and_numbers_on_the_same_day_merge_without_a_conflict(self):
        other = self.root.parent / 'colleague'
        subprocess.run(['git', 'clone', '-q', str(self.remote), str(other)], check=True, env=self.env)
        theirs = dict(self.env, LEANWIKI_ACTOR='person:cd', LEANWIKI_JOB='test')
        lw = [sys.executable, '.leanwiki/lw.py']
        subprocess.run(lw + ['init', '--hooks'], cwd=other, check=True, capture_output=True, env=theirs)
        for args in (['add', '--title', 'Wholesale orders ship on Tuesdays', '--domain', 'logistics', '--source',
                      'said: CD, 2026-12-20', '--body', 'Tuesdays.'],
                     ['fact', 'set', 'stock.flour-kg', '300', '--source', 'said: CD, 2026-12-20'],
                     ['fact', 'set', 'staff.count', '4', '--source', 'said: CD, 2026-12-20']):
            subprocess.run(lw + args, cwd=other, check=True, capture_output=True, env=theirs)
        subprocess.run(['git', 'add', '-A'], cwd=other, check=True, env=theirs)
        subprocess.run(['git', 'commit', '-qm', 'Theirs'], cwd=other, check=True, env=theirs)
        subprocess.run(['git', 'push', '-q'], cwd=other, check=True, env=theirs)
        self.add('Wholesale orders ship on Tuesdays', 'logistics', 'Tuesdays.', 'said: AB, 2026-12-20')
        self.lw('fact', 'set', 'stock.flour-kg', '280', '--source', 'said: AB, 2026-12-20')
        self.lw('fact', 'set', 'cash.eur', '1500', '--source', 'said: AB, 2026-12-20')
        self.commit('Ours', env=dict(self.env, LEANWIKI_JOB='test'))
        self.lw('push')
        self.assertTrue(self.clean(), self.git('status', '--porcelain').stdout)
        record = self.read('knowledge/logistics/wholesale-orders-ship-on-tuesdays.md')
        self.assertIn('said: AB', record)
        self.assertIn('said: CD', record)
        facts = self.read('facts.yaml')
        for key in ('stock.flour-kg', 'staff.count', 'cash.eur'):
            self.assertIn(key, facts)
        self.lw('check')

    def test_a_conflict_is_undone_and_left_for_the_next_session(self):
        other = self.root.parent / 'colleague'
        subprocess.run(['git', 'clone', '-q', str(self.remote), str(other)], check=True, env=self.env)
        (other / 'CLAUDE.md').write_text('theirs\n')
        subprocess.run(['git', '-C', str(other), '-c', 'core.hooksPath=/dev/null', 'commit', '-qam', 'Their edit'],
                       check=True, env=self.env)
        subprocess.run(['git', '-C', str(other), 'push', '-q'], check=True, env=self.env)
        (self.root / 'CLAUDE.md').write_text('ours\n')
        self.commit('Our edit', env=dict(self.env, LEANWIKI_JOB='test'))
        self.lw('push', code=1)
        self.assertEqual(self.git('status', '--porcelain').stdout.strip(), '')
        self.assertIn('conflicted, so it was undone', self.lw('brief'))
        self.assertEqual(self.remote_log()[0], 'Their edit')


class Jobs(Wiki):
    def setUp(self):
        super().setUp()
        cfg = self.root / 'leanwiki.yaml'
        self.outbox = self.root.parent / 'outbox.txt'
        cfg.write_text(cfg.read_text() + f'alert: "cat >> {self.outbox}"\njobs:\n  upkeep: {{every_hours: 24}}\n')
        self.commit('Alerts and jobs')

    def test_a_failed_job_is_sent_once_and_a_silent_one_is_named(self):
        self.lw('job', 'run', 'upkeep', '--', 'python3', '-c', 'import sys; sys.exit(2)', code=2)
        out = self.lw('health', code=1)
        self.assertIn('upkeep failed (exit 2)', out)
        self.lw('health', '--alert')
        self.lw('health', '--alert')
        self.assertEqual(self.outbox.read_text().count('upkeep failed'), 1)

    def test_a_job_that_never_ran_is_silent(self):
        self.assertIn('upkeep should run every 24 h and last ran: never', self.lw('health', code=1))

    def test_a_failing_alert_is_kept_for_the_next_try(self):
        cfg = self.root / 'leanwiki.yaml'
        cfg.write_text(cfg.read_text().replace(f'alert: "cat >> {self.outbox}"', 'alert: "exit 1"'))
        self.lw('job', 'run', 'upkeep', '--', 'python3', '-c', 'import sys; sys.exit(2)', code=2)
        self.assertIn('kept 1 for the next try', self.lw('health', '--alert'))

    def test_the_schedules_print(self):
        for kind in ('launchd', 'cron', 'systemd', 'github'):
            with self.subTest(kind):
                self.assertIn('upkeep', self.lw('schedule', kind))
