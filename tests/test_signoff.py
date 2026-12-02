from rehearse import scenario
from tests import LiveSchool


class SignoffTests(LiveSchool):
    def test_refuse_mismatched_reading(self):
        self.classroom()
        attempt = self.start()
        finished = self.finish(attempt, 1)
        self.assertEqual((finished['expected'], finished['reading'], finished['outcome']), (0, 1, 'mismatch'))
        self.sign(finished, 409)
        self.assertEqual(self.get('/attempts/' + attempt['number']), finished)
        self.get('/certificates/C-1', 404)
        self.assertEqual(self.class_log(), [])
        self.assertIsNone(self.get('/boards/P01')['occupant'])
        self.assertEqual(self.start()['outcome'], 'active')

    def test_active_attempt(self):
        self.classroom()
        active = self.start()
        self.sign(active, 409)
        self.assertEqual(self.class_log(), [])
        self.assertEqual(self.get('/boards/P01')['occupant'], active['number'])
        self.assertEqual(self.sign(self.finish(active))['number'], 'C-1')

    def test_receipt_survives_reopen_and_rewire(self):
        instruction = self.classroom()
        wire = self.wire('A', 'B')['receipt']
        finished = self.finish(self.start())
        certificate = self.sign(finished)
        current = self.wire('B', 'A', 'disconnect')
        self.assertEqual(current['actual_edges'], [])
        self.boot()
        path = '/certificates/' + certificate['number']
        retrieved = self.get(path)
        self.assertEqual(retrieved, certificate)
        self.assertEqual(retrieved['attempt']['reading'], 0)
        self.assertEqual(retrieved['attempt']['opening_edges'], [{'pair': ['A', 'B'], 'receipt': wire['receipt']}])
        self.assertEqual(retrieved['instruction'], instruction)
        self.assertEqual([row['number'] for row in self.class_log()], [certificate['number']])
        page = self.get(path, html=True)
        for text in (wire['receipt'], instruction['instruction_id'], '开测实接', '断开'):
            self.assertIn(text, page)
        scenario('n8', {'pair': finished['pair'], 'connected': wire['pair'], 'after_rewire': current['actual_edges']},
                 {'opening_pairs': [['A', 'B']], 'reading': 0},
                 {'opening_pairs': [edge['pair'] for edge in retrieved['attempt']['opening_edges']],
                  'reading': retrieved['attempt']['reading']},
                 [certificate['number']], [row['number'] for row in self.class_log()],
                 ['measurement/attempts.py', 'signoff/history.py', 'signoff/class_summary.py'],
                 '唯一实边在开测时是 A–B，之后虽拆除仍属于原签开测截面。')

    def test_delayed_issue(self):
        self.classroom()
        wire = self.wire('A', 'B')['receipt']
        done = self.finish(self.start())
        self.wire('A', 'B', 'disconnect')
        self.wire('B', 'C')
        certificate = self.sign(done)
        self.assertEqual(certificate['attempt']['opening_edges'], [{'pair': ['A', 'B'], 'receipt': wire['receipt']}])
        self.assertEqual(self.get('/certificates/' + certificate['number']), certificate)

    def test_repeat_issue(self):
        self.classroom()
        done = self.finish(self.start())
        first = self.sign(done)
        self.assertEqual(self.sign(done, 200), first)
        self.boot()
        self.assertEqual(self.sign(done, 200), first)
        self.assertEqual(self.get('/certificates/' + first['number']), first)
        self.assertEqual([entry['number'] for entry in self.class_log()], [first['number']])
        self.get('/certificates/C-2', 404)

    def test_class_scope(self):
        self.classroom()
        self.bench('T02')
        other = self.issue(self.preview(class_name='周日通断课'))
        self.load(other['instruction_id'], bench='T02', board='P02')
        one = self.sign(self.finish(self.start()))
        elsewhere = self.sign(self.finish(self.start(board='P02')))
        two = self.sign(self.finish(self.start()))
        saturday = self.class_log()
        self.assertEqual([item['number'] for item in saturday], [one['number'], two['number']])
        self.assertEqual([item['pair'] for item in saturday], [['A', 'C'], ['A', 'C']])
        self.assertNotEqual(saturday[0]['attempt_number'], saturday[1]['attempt_number'])
        self.assertEqual([item['number'] for item in self.class_log('周日通断课')], [elsewhere['number']])
        self.assertEqual(self.class_log('第三班'), [])
