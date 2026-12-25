"""Setup, the search, storage pointers and the start-up budget."""

import json

from helpers import LW, Wiki


class Setup(Wiki):
    def test_init_lays_out_the_wiki_and_the_gate_passes(self):
        for rel in ('leanwiki.yaml', 'CLAUDE.md', 'STATE.md', 'knowledge/MEMORY.md', 'knowledge/INDEX.md',
                    'knowledge/HISTORY.md', 'knowledge/ledger.jsonl', '.leanwiki/lw.py', '.claude/settings.json'):
            with self.subTest(rel):
                self.assertTrue(self.exists(rel))
        claude = self.read('CLAUDE.md')
        self.assertIn('@knowledge/MEMORY.md', claude)
        self.assertIn('@STATE.md', claude)
        hooks = json.loads(self.read('.claude/settings.json'))['hooks']
        self.assertEqual(sorted(hooks), ['PreToolUse', 'SessionStart', 'Stop'])
        self.assertEqual(self.git('config', '--get', 'core.hooksPath').stdout.strip(), '.leanwiki/githooks')
        self.lw('check')

    def test_init_twice_changes_nothing_and_keeps_what_a_person_wrote(self):
        claude = self.root / 'CLAUDE.md'
        claude.write_text('# Our project\n\nHand-written rules.\n\n' + claude.read_text())
        settings = self.root / '.claude' / 'settings.json'
        data = json.loads(settings.read_text())
        data['permissions'] = {'deny': ['Bash(rm:*)']}
        settings.write_text(json.dumps(data))
        out = self.run_lw(str(LW), 'init', '.', raw=True)
        self.assertEqual(out.returncode, 0, out.stdout)
        self.assertIn('Hand-written rules.', claude.read_text())
        self.assertEqual(claude.read_text().count('<!-- leanwiki:start -->'), 1)
        data = json.loads(settings.read_text())
        self.assertEqual(data['permissions'], {'deny': ['Bash(rm:*)']})
        self.assertEqual(len(data['hooks']['Stop']), 1)

    def test_the_first_init_copies_the_whole_repo_first_and_a_second_does_not(self):
        copies = list(self.root.parent.glob('wiki-before-leanwiki-*'))
        self.assertEqual(len(copies), 1)
        self.assertTrue((copies[0] / '.git').is_dir())
        self.assertFalse((copies[0] / 'leanwiki.yaml').exists(), 'the copy must be the repo as it was')
        out = self.run_lw(str(LW), 'init', '.', raw=True)
        self.assertEqual(out.returncode, 0, out.stdout)
        self.assertEqual(len(list(self.root.parent.glob('wiki-before-leanwiki-*'))), 1)

    def test_the_copy_holds_uncommitted_work_and_setup_stops_before_touching_anything_without_domains(self):
        other = self.root.parent / 'project'
        other.mkdir()
        self.git('init', '-q', str(other))
        (other / 'draft.md').write_text('work in progress\n')
        out = self.run_lw(str(LW), 'init', str(other), raw=True)
        self.assertEqual(out.returncode, 1)
        self.assertEqual(sorted(p.name for p in other.iterdir()), ['.git', 'draft.md'])
        self.assertFalse(list(self.root.parent.glob('project-before-leanwiki-*')))
        out = self.run_lw(str(LW), 'init', str(other), '--domains', 'product', raw=True)
        self.assertEqual(out.returncode, 0, out.stdout)
        copy = next(self.root.parent.glob('project-before-leanwiki-*'))
        self.assertEqual((copy / 'draft.md').read_text(), 'work in progress\n')
        self.assertIn('backup of the repo as it was', out.stdout)

    def test_init_stops_before_overwriting_a_file_it_did_not_write(self):
        other = self.root.parent / 'has-state'
        other.mkdir()
        self.git('init', '-q', str(other))
        (other / 'STATE.md').write_text('# Our own state file\n')
        out = self.run_lw(str(LW), 'init', str(other), '--domains', 'product', raw=True)
        self.assertEqual(out.returncode, 1)
        self.assertIn('STATE.md already exists and LeanWiki did not write it', out.stdout)
        self.assertEqual((other / 'STATE.md').read_text(), '# Our own state file\n')
        self.assertFalse((other / 'leanwiki.yaml').exists())
        self.assertFalse(list(self.root.parent.glob('has-state-before-leanwiki-*')))

    def test_init_refuses_a_folder_that_is_not_a_git_repo(self):
        plain = self.root.parent / 'plain'
        plain.mkdir()
        out = self.run_lw(str(LW), 'init', str(plain), '--domains', 'product', raw=True)
        self.assertEqual(out.returncode, 1)
        self.assertIn('not a git repo', out.stdout)

    def test_a_fresh_clone_installs_its_hooks_with_one_command(self):
        clone = self.root.parent / 'clone'
        self.assertEqual(self.git('clone', '-q', str(self.root), str(clone)).returncode, 0)
        import subprocess
        import sys
        out = subprocess.run([sys.executable, str(clone / '.leanwiki' / 'lw.py'), 'brief'], cwd=clone,
                             env=self.env, capture_output=True, text=True)
        self.assertIn('init --hooks', out.stdout)
        subprocess.run([sys.executable, str(clone / '.leanwiki' / 'lw.py'), 'init', '--hooks'], cwd=clone,
                       env=self.env, check=True, capture_output=True)
        out = subprocess.run(['git', 'config', '--get', 'core.hooksPath'], cwd=clone, capture_output=True, text=True,
                             env=self.env)
        self.assertEqual(out.stdout.strip(), '.leanwiki/githooks')


class Search(Wiki):
    def setUp(self):
        super().setUp()
        self.add('The roastery ships wholesale orders on Tuesdays', '--governs', 'wholesale.shipping-day',
                 '--first-seen', '2026-11-02')
        self.commit('A record')
        self.lw('supersede', 'the-roastery-ships-wholesale-orders-on-tuesdays',
                '--title', 'Wholesale orders ship on Thursdays', '--source', 'said: CD, 2026-12-19',
                '--body', 'Thursdays from January.')
        (self.root / 'docs').mkdir()
        (self.root / 'docs' / 'carriers.md').write_text('# Carriers\n\nWholesale pallets go with the regional carrier.\n')
        self.commit('Supersede, and a document')

    def hits(self, *args):
        return json.loads(self.lw('search', *args, '--json', code=None) or '[]')

    def test_one_search_finds_current_and_closed_records_and_documents_with_labels(self):
        hits = self.hits('wholesale')
        kinds = {(h['path'], h['kind']) for h in hits}
        self.assertIn(('knowledge/logistics/wholesale-orders-ship-on-thursdays.md', 'live'), kinds)
        self.assertIn(('knowledge/logistics/closed/the-roastery-ships-wholesale-orders-on-tuesdays.md', 'history'), kinds)
        self.assertIn(('docs/carriers.md', 'live'), kinds)
        closed = next(h for h in hits if h['kind'] == 'history')
        self.assertEqual(closed['status'], 'superseded → wholesale-orders-ship-on-thursdays')
        self.assertNotEqual(hits[0]['kind'], 'ledger')

    def test_the_generated_views_are_not_searched_twice(self):
        paths = {h['path'] for h in self.hits('wholesale', '-k', '50')}
        self.assertFalse(paths & {'knowledge/MEMORY.md', 'knowledge/INDEX.md', 'knowledge/HISTORY.md', 'STATE.md'})

    def test_as_of_returns_what_held_on_that_day(self):
        ids = {h['id'] for h in self.hits('wholesale', '--as-of', '2026-12-01') if h['id']}
        self.assertIn('the-roastery-ships-wholesale-orders-on-tuesdays', ids)
        self.assertNotIn('wholesale-orders-ship-on-thursdays', ids)

    def test_a_record_written_a_second_ago_is_found(self):
        self.add('Decaf is roasted on Mondays', 'product')
        self.assertTrue(any(h['id'] == 'decaf-is-roasted-on-mondays' for h in self.hits('decaf')))

    def test_a_long_file_takes_one_place_and_the_repos_own_decision_files_are_searched(self):
        (self.root / 'decisions' / 'resolved').mkdir(parents=True, exist_ok=True)
        (self.root / 'decisions' / 'resolved' / 'DR-1-carrier.md').write_text('# DR-1\n\nThe carrier for wholesale pallets is Nordfracht.\n')
        (self.root / 'docs' / 'long.md').write_text(''.join(f'## Part {i}\n\nWholesale pallets, note {i}.\n\n' for i in range(10)))
        self.commit('A decision file of the repo and a long document')
        paths = [h['path'] for h in self.hits('wholesale pallets carrier', '-k', '5')]
        self.assertEqual(len(paths), len(set(paths)), paths)
        self.assertIn('decisions/resolved/DR-1-carrier.md', paths)
        self.lw('check')

    def test_nothing_found_says_so(self):
        out = self.run_lw('search', 'zeppelin')
        self.assertEqual(out.returncode, 1)
        self.assertIn('nothing found', out.stdout)


class Storage(Wiki):
    config_extra = 'storage: ../storage\n'

    def setUp(self):
        super().setUp()
        self.storage = self.root.parent / 'storage'
        (self.storage / 'finance').mkdir(parents=True)
        (self.storage / 'finance' / 'unit-costs.xlsx').write_bytes(b'\0binary')

    def test_a_record_may_point_into_the_storage_folder(self):
        self.add('A bag costs 4.10 to fill', 'product', 'See the unit cost sheet.', 'storage: finance/unit-costs.xlsx')
        self.add('A pallet costs 80 to ship', 'logistics', 'See the sheet.', 'storage: finance/pallets.xlsx', '--new', code=1)
        self.add('An escape through the storage pointer', 'logistics', 'x', 'storage: ../../etc/hosts', '--new', code=1)

    def test_a_pointer_in_a_document_must_resolve(self):
        (self.root / 'docs').mkdir()
        doc = self.root / 'docs' / 'finance.md'
        doc.write_text('The unit costs: `storage:finance/unit-costs.xlsx`.\n')
        self.git('add', 'docs/finance.md')
        self.lw('check')
        doc.write_text('The unit costs: `storage:finance/old-costs.xlsx`.\n')
        self.assertIn('`storage:finance/old-costs.xlsx` does not resolve', self.lw('check', code=1))

    def test_a_storage_folder_that_is_not_on_this_machine_is_no_finding(self):
        self.add('A bag costs 4.10 to fill', 'product', 'See the unit cost sheet.', 'storage: finance/unit-costs.xlsx')
        self.commit('Record')
        (self.storage / 'finance' / 'unit-costs.xlsx').unlink()
        (self.storage / 'finance').rmdir()
        self.storage.rmdir()
        self.lw('check')


class StartupBudget(Wiki):
    def test_a_hand_written_file_every_session_loads_has_a_limit(self):
        cfg = self.root / 'leanwiki.yaml'
        cfg.write_text(cfg.read_text().replace('startup_total: 60.0', 'startup_total: 60.0\n  CLAUDE.md: 2'))
        (self.root / 'CLAUDE.md').write_text(self.read('CLAUDE.md') + '\n' + 'A long rule. ' * 200)
        out = self.lw('check', code=1)
        self.assertIn('CLAUDE.md is', out)
        self.assertIn('over its 2 KB limit', out)


class WithoutPyYAML(Wiki):
    def test_the_engine_runs_on_a_python_with_nothing_installed(self):
        import subprocess
        import sys
        boot = ('import sys, runpy; sys.path = [p for p in sys.path if "-packages" not in p]; '
                f'sys.argv = ["lw.py", "check"]; runpy.run_path({str(self.root / ".leanwiki" / "lw.py")!r}, '
                'run_name="__main__")')
        out = subprocess.run([sys.executable, '-I', '-c', boot], cwd=self.root, env=self.env,
                             capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn('gate: clean', out.stdout)
        probe = subprocess.run([sys.executable, '-I', '-c', boot.replace('run_name="__main__"', 'run_name="probe"')
                                + '; import yaml; print(yaml.__file__)'], cwd=self.root, env=self.env,
                               capture_output=True, text=True)
        self.assertIn('_vendor', probe.stdout, probe.stderr)
