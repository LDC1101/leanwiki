"""The views: what each one shows, that each fits its budget, and that a hand edit is caught."""

import json

from helpers import Wiki


class Memory(Wiki):
    def test_core_records_in_full_and_the_rest_one_line_each(self):
        self.add('Every price is quoted before tax', 'sales', 'Prices exclude VAT everywhere.', 'said: AB, 2026-12-18',
                 '--scope', 'core')
        self.add('The roastery ships wholesale orders on Tuesdays')
        memory = self.read('knowledge/MEMORY.md')
        self.assertIn('**Every price is quoted before tax.** Prices exclude VAT everywhere.', memory)
        self.assertIn('- The roastery ships wholesale orders on Tuesdays `the-roastery-ships-wholesale-orders-on-tuesdays`',
                      memory)

    def test_a_state_record_is_on_the_state_page_and_nowhere_else_loaded(self):
        self.add('AB is at the trade fair until Friday', 'sales', 'Mail in the evening only.', 'said: AB, 2026-12-20',
                 '--scope', 'state')
        self.assertIn('AB is at the trade fair until Friday', self.read('STATE.md'))
        self.assertIn('_(check by 2027-01-03)_', self.read('STATE.md'))
        self.assertNotIn('trade fair', self.read('knowledge/MEMORY.md'))

    def test_a_hand_edit_of_a_view_fails_the_gate_and_the_commit(self):
        self.add('The roastery ships wholesale orders on Tuesdays')
        path = self.root / 'knowledge' / 'MEMORY.md'
        path.write_text(path.read_text() + '\nA line typed by hand.\n')
        self.assertIn('knowledge/MEMORY.md is generated and differs', self.lw('check', code=1))
        self.commit('Sneak a hand edit in', code=1)
        self.lw('generate', '--quiet')
        self.lw('check')


class Budgets(Wiki):
    def setUp(self):
        super().setUp()
        cfg = self.root / 'leanwiki.yaml'
        cfg.write_text(cfg.read_text().replace('knowledge/MEMORY.md: 40.0', 'knowledge/MEMORY.md: 2.0'))

    def test_memory_folds_its_longest_domain_into_the_full_index_and_stays_inside_its_budget(self):
        for i in range(25):
            self.add(f'Roast profile {i} runs at a different charge temperature', 'product',
                     f'Profile {i}: charge at {180 + i} degrees.', 'said: AB, 2026-12-18', '--new')
        memory = self.read('knowledge/MEMORY.md')
        self.assertIn('25 record(s), listed in `knowledge/INDEX.md` § Product', memory)
        self.assertLessEqual(len(memory.encode()) / 1024, 2.0)
        self.assertEqual(self.read('knowledge/INDEX.md').count('Roast profile'), 25)
        self.lw('check')


class DomainDoc(Wiki):
    def setUp(self):
        super().setUp()
        cfg = self.root / 'leanwiki.yaml'
        cfg.write_text(cfg.read_text().replace("- id: logistics\n  title: Logistics\n",
                                               "- id: logistics\n  title: Logistics\n  doc: docs/logistics.md\n"))
        self.lw('generate', '--quiet')
        self.commit('A domain document')

    def test_the_document_has_a_hand_written_head_and_a_generated_block(self):
        doc = self.read('docs/logistics.md')
        self.assertTrue(doc.startswith('# Logistics\n'))
        self.assertIn('<!-- generated:current domain=logistics sha256:', doc)
        self.add('The roastery ships wholesale orders on Tuesdays')
        doc = self.read('docs/logistics.md')
        self.assertIn('### The roastery ships wholesale orders on Tuesdays', doc)
        self.assertIn('1 record(s), every one listed in `docs/logistics.md` § Current', self.read('knowledge/MEMORY.md'))

    def test_the_hand_written_part_survives_and_the_block_is_guarded(self):
        self.add('The roastery ships wholesale orders on Tuesdays')
        path = self.root / 'docs' / 'logistics.md'
        path.write_text(path.read_text().replace('What this domain covers', 'Our carriers, our cut-offs. What this domain covers'))
        self.lw('generate', '--quiet')
        self.assertIn('Our carriers, our cut-offs.', self.read('docs/logistics.md'))
        self.lw('check')

        def guard(old, new):
            payload = {'tool_name': 'Edit', 'tool_input': {'file_path': str(path), 'old_string': old, 'new_string': new}}
            return self.run_lw('guard', stdin=json.dumps(payload)).stdout

        self.assertEqual(guard('Our carriers', 'Our two carriers'), '')
        self.assertIn('"deny"', guard('### The roastery ships wholesale orders on Tuesdays', '### Edited'))


class Guard(Wiki):
    def guard(self, tool, rel, **inp):
        payload = {'tool_name': tool, 'tool_input': {'file_path': str(self.root / rel), **inp}}
        return self.run_lw('guard', stdin=json.dumps(payload)).stdout

    def test_generated_files_are_refused_and_others_are_not(self):
        for rel in ('knowledge/MEMORY.md', 'knowledge/INDEX.md', 'knowledge/HISTORY.md', 'STATE.md'):
            with self.subTest(rel):
                self.assertIn('"permissionDecision": "deny"', self.guard('Edit', rel, old_string='x', new_string='y'))
        self.assertEqual(self.guard('Edit', 'CLAUDE.md', old_string='x', new_string='y'), '')
        self.assertEqual(self.guard('Write', 'notes.md', content='new file'), '')

    def test_a_payload_it_cannot_judge_is_allowed(self):
        for stdin in ('not json', '{}', '{"tool_name": "Bash"}', '{"tool_name": "Edit", "tool_input": {}}'):
            with self.subTest(stdin):
                out = self.run_lw('guard', stdin=stdin)
                self.assertEqual((out.returncode, out.stdout), (0, ''))
