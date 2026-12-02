from rehearse import scenario
from tests import LiveSchool


class MeasurementTests(LiveSchool):
    def test_expected_uses_actual_edges(self):
        instruction = self.classroom()
        wire = self.wire('A', 'B')['receipt']
        attempt = self.start('C A')
        self.assertEqual(attempt['pair'], ['A', 'C'])
        self.assertEqual(attempt['expected'], 0)
        self.assertEqual(attempt['opening_edges'], [{'pair': ['A', 'B'], 'receipt': wire['receipt']}])
        self.assertIn('断开', self.get('/attempts/' + attempt['number'], html=True))
        completed = self.finish(attempt)
        self.assertEqual(completed['reading'], 0)
        self.assertEqual(completed['outcome'], 'matched')
        self.assertIsNone(self.get('/boards/P01')['occupant'])
        signed = self.sign(completed)
        self.assertEqual(signed['attempt'], completed)
        scenario('n5', {'plan_edges': instruction['plan_edges'], 'actual_edges': [wire['pair']], 'pair': attempt['pair']},
                 {'expected': 0}, {'expected': attempt['expected']}, {'reading': 0, 'outcome': 'matched'},
                 {'reading': signed['attempt']['reading'], 'outcome': signed['attempt']['outcome']},
                 ['board/wiring.py', 'measurement/attempts.py', 'signoff/issue.py'],
                 '实板仅 A–B，C 孤立，人工所读断开应被签出。')

    def test_undeclared_pair(self):
        self.classroom()
        self.start('A E', 422)
        self.get('/attempts/M-1', 404)
        self.assertIsNone(self.get('/boards/P01')['occupant'])
        self.assertEqual(self.start()['number'], 'M-1')

    def test_active_attempt_freezes_board(self):
        self.classroom()
        original = self.wire('A', 'B')
        active = self.start()
        wiring = self.wire('B', 'C', status=409)['current']
        self.assertEqual(wiring['actual_edges'], original['actual_edges'])
        self.assertEqual(wiring['receipts'], original['receipts'])
        self.assertEqual(wiring['occupant'], active['number'])
        rejected = self.start('C D', 409)['current']
        self.assertEqual(rejected['occupant'], active['number'])
        page = self.post('/boards/P01/wire', {'action': 'disconnect', 'a': 'B', 'b': 'A'}, 409, html=True)
        self.assertIn(original['receipt']['receipt'], page)
        self.assertIn(active['number'], page)
        self.get('/wire/W-2', 404)
        self.get('/attempts/M-2', 404)
        self.assertEqual(self.get('/attempts/' + active['number']), active)
        self.assertEqual(self.finish(active)['outcome'], 'matched')
        self.assertIsNone(self.get('/boards/P01')['occupant'])

    def test_closed_retry(self):
        self.classroom()
        first = self.start()
        completed = self.finish(first)
        second = self.start('C D')
        self.assertEqual(self.finish(first, 1, 409)['current'], completed)
        self.assertEqual(self.get('/attempts/' + first['number']), completed)
        self.assertEqual(self.get('/attempts/' + second['number']), second)
        self.assertEqual(self.get('/boards/P01')['occupant'], second['number'])
        self.finish(second)

    def test_blank_reading_keeps_attempt_open(self):
        self.classroom()
        attempt = self.start()
        self.finish(attempt, reading='', status=422)
        self.assertEqual(self.get('/attempts/' + attempt['number']), attempt)
        self.assertEqual(self.get('/boards/P01')['occupant'], attempt['number'])
        self.assertEqual(self.finish(attempt)['reading'], 0)
