from rehearse import scenario
from tests import LiveSchool


class PreparationTests(LiveSchool):
    def test_preview_transitive_path(self):
        self.revision()
        draft = self.preview(measurement_pairs='C A\nA D\nE E')
        expected = [{'pair': ['A', 'C'], 'continuity': 1}, {'pair': ['A', 'D'], 'continuity': 0},
                    {'pair': ['E', 'E'], 'continuity': 1}]
        self.assertEqual(draft['expectations'], expected)
        self.assertIn('计划通断', self.get(f"/drafts/{draft['draft_id']}", html=True))
        issued = self.issue(draft)
        recalled = self.get(f"/instructions/{issued['instruction_id']}")
        self.assertEqual(recalled, issued)
        self.assertEqual(recalled['plan_edges'], [['A', 'B'], ['B', 'C']])
        self.assertEqual(recalled['expectations'], expected)
        scenario('n1', {'plan_edges': recalled['plan_edges'], 'input_pairs': [['C', 'A'], ['A', 'D'], ['E', 'E']]},
                 expected, draft['expectations'], expected, recalled['expectations'],
                 ['lesson/circuit_preview.py', 'catalog/connectivity.py', 'lesson/issue.py'],
                 '手工沿 A–B–C 找到路径。D 孤立。E 到同一 E 为零步。')

    def test_frozen_copy(self):
        self.revision()
        old_draft = self.preview()
        issued = self.issue(old_draft)
        edited = self.preview(draft_id=old_draft['draft_id'], plan_edges='', class_name='周日通断课')
        self.assertEqual(edited['edition'], old_draft['edition'] + 1)
        self.assertEqual(edited['plan_edges'], [])
        self.assertTrue(all(item['continuity'] == 0 for item in edited['expectations']))
        self.post('/instructions/issue', {'draft_id': old_draft['draft_id'], 'edition': old_draft['edition']}, 409)
        self.assertEqual(self.get('/instructions/I-1'), issued)
        self.assertEqual(self.get('/instructions/I-1')['class_name'], '周六通断课')
        self.assertEqual(self.get('/instructions/I-2', 404)['error']['message'], '查无冻结施工单。')

    def test_illegal_edge_keeps_revision(self):
        definition = self.revision()
        draft = self.preview()
        issued = self.issue(draft)
        response = self.preview(422, draft_id=draft['draft_id'], plan_edges='A C')
        self.assertIn('不许可', response['error']['message'])
        self.preview(422, plan_edges='A A')
        self.preview(422, measurement_pairs='A Q')
        self.post('/instructions/issue', {'draft_id': draft['draft_id'], 'edition': 1, 'plan_edges': 'A C'}, 422)
        self.assertEqual(self.get('/catalog/revisions/Bridge/1')['revision'], definition)
        self.assertEqual(self.get('/instructions/I-1'), issued)
        self.get('/instructions/I-2', 404)
        self.assertEqual(self.get('/drafts/D-1')['edition'], 1)

    def test_catalog_rejects_bad_revision(self):
        baseline = self.revision()
        path = '/catalog/revisions'
        self.post(path, {'model': 'Bridge', 'revision': '2', 'terminals': 'A A', 'allowed_edges': ''}, 422)
        self.post(path, {'model': 'Bridge', 'revision': '2', 'terminals': 'A B', 'allowed_edges': 'A Z'}, 422)
        self.post(path, {'model': 'Bridge', 'revision': '1', 'terminals': 'A B', 'allowed_edges': 'A B'}, 409)
        self.assertEqual(self.get('/catalog')['revisions'], [baseline])
        self.assertEqual(self.get('/catalog/revisions/Bridge/1')['revision'], baseline)
