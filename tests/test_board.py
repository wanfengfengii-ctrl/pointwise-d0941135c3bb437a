import json
from contextlib import closing

from board.storage import has_demo_seed, open_database
from board.web import SAMPLE_PATH, initialize_demo
from catalog.terminals import BusinessError
from tests import LiveSchool


class BoardTests(LiveSchool):
    def test_load_connect_disconnect(self):
        self.revision()
        self.bench()
        issued = self.issue(self.preview())
        loaded = self.load(issued['instruction_id'])
        self.assertEqual(loaded['actual_edges'], [])
        self.assertEqual(loaded['binding']['instruction_id'], issued['instruction_id'])
        first = self.wire('A', 'B')['receipt']
        self.assertEqual(self.get('/wire/' + first['receipt']), first)
        after = self.wire('B', 'A', 'disconnect')
        second = after['receipt']
        self.assertEqual(self.get('/wire/' + second['receipt']), second)
        self.assertEqual([first['ordinal'], second['ordinal']], [1, 2])
        self.assertNotEqual(first['receipt'], second['receipt'])
        self.assertEqual(after['actual_edges'], [])
        self.assertEqual(after['binding'], loaded['binding'])
        self.assertIn(second['receipt'], self.get('/boards/P01', html=True))

    def test_incompatible_instruction_keeps_bench(self):
        self.revision()
        self.revision('Other', '2')
        self.bench()
        wrong = self.issue(self.preview(board_type='Other/2'))
        denied = self.load(wrong['instruction_id'], status=409)
        self.assertEqual(denied['current']['boards'], [])
        self.assertEqual(self.get('/boards')['boards'], [])
        valid = self.issue(self.preview())
        self.load(valid['instruction_id'])
        original = self.get('/boards/P01')
        self.load(valid['instruction_id'], board='P02', status=409)
        self.assertEqual(self.get('/boards/P01'), original)
        self.get('/boards/P02', 404)

    def test_same_revision_label(self):
        self.revision()
        self.revision('Other', '1')
        self.bench()
        wrong = self.issue(self.preview(board_type='Other/1'))
        self.load(wrong['instruction_id'], status=409)
        self.assertEqual(self.get('/boards')['boards'], [])
        valid = self.issue(self.preview())
        result = self.load(valid['instruction_id'])
        self.assertEqual(result['binding']['model'], 'Bridge')
        self.assertEqual(result['binding']['revision'], '1')

    def test_reverse_duplicate(self):
        self.classroom()
        connected = self.wire('A', 'B')
        rejected = self.wire('B', 'A', status=409)['current']
        self.assertEqual(rejected['actual_edges'], connected['actual_edges'])
        self.assertEqual(rejected['receipts'], [connected['receipt']])
        removed = self.wire('B', 'A', 'disconnect')
        self.assertEqual(removed['receipt']['pair'], ['A', 'B'])
        self.assertEqual(removed['receipt']['ordinal'], 2)
        self.wire('A', 'B', 'disconnect', 409)
        current = self.get('/boards/P01')
        self.assertEqual(current['receipts'], [connected['receipt'], removed['receipt']])
        self.assertEqual(current['actual_edges'], [])
        self.get('/wire/W-3', 404)

    def test_seed_preserves_user_state(self):
        self.boot(demo=True)
        self.assertEqual(self.seed, 'created')
        seeded = self.get('/instructions/I-1')
        self.load(seeded['instruction_id'])
        wire = self.wire('A', 'B')['receipt']
        added = self.issue(self.preview(class_name='自选练习'))
        finished = self.finish(self.start())
        signed = self.sign(finished)
        self.boot(demo=True)
        self.assertEqual(self.seed, 'existing')
        self.assertEqual(self.get('/instructions/I-1'), seeded)
        self.assertEqual(self.get('/instructions/' + added['instruction_id']), added)
        board = self.get('/boards/P01')
        self.assertEqual(board['binding']['instruction_id'], seeded['instruction_id'])
        self.assertEqual(board['binding']['bench_id'], 'T01')
        self.assertEqual(board['actual_edges'], [{'pair': ['A', 'B'], 'receipt': wire['receipt']}])
        self.assertEqual(self.get('/wire/' + wire['receipt']), wire)
        self.assertEqual(self.get('/attempts/' + finished['number']), finished)
        self.assertEqual(self.get('/certificates/' + signed['number']), signed)
        self.assertEqual(len(self.get('/lesson')['instructions']), 2)

    def test_demo_does_not_seed_user_database(self):
        instruction = self.classroom()
        self.boot(demo=True)
        self.assertEqual(self.seed, 'skipped')
        self.assertEqual(self.get('/instructions/I-1'), instruction)
        self.assertEqual(len(self.get('/catalog')['benches']), 1)
        self.get('/instructions/I-2', 404)

    def test_demo_failed_initialization_can_retry(self):
        self.stop()
        data = json.loads(SAMPLE_PATH.read_text(encoding='utf-8'))
        data['benches'].append(data['benches'][0])
        broken = self.database.with_name('sample.json')
        broken.write_text(json.dumps(data), encoding='utf-8')
        with closing(open_database(self.database)) as db:
            with self.assertRaises(BusinessError) as raised:
                initialize_demo(db, broken)
            self.assertEqual(raised.exception.status, 409)
            self.assertFalse(has_demo_seed(db))
            for query in ('SELECT COUNT(*) FROM revisions', 'SELECT COUNT(*) FROM benches',
                          'SELECT COUNT(*) FROM drafts', 'SELECT COUNT(*) FROM instructions'):
                self.assertEqual(db.execute(query).fetchone()[0], 0)
        self.boot(demo=True)
        self.assertEqual(self.seed, 'created')
        self.assertEqual(self.get('/instructions/I-1')['instruction_id'], 'I-1')
