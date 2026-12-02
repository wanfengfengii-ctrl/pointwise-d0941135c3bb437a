import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlencode

from rehearse import running_server, send_form


class LiveSchool(unittest.TestCase):
    def setUp(self):
        workspace = TemporaryDirectory(prefix='classroom-tests-')
        self.addCleanup(workspace.cleanup)
        self.database = Path(workspace.name) / 'school.sqlite3'
        self.running = None
        self.addCleanup(self.stop)
        self.boot()

    def boot(self, *, demo=False):
        self.stop()
        running = running_server(self.database, demo=demo)
        self.base, self.seed = running.__enter__()
        self.running = running

    def stop(self):
        if self.running is not None:
            running, self.running = self.running, None
            running.__exit__(None, None, None)

    def get(self, path, status=200, *, html=False):
        actual_status, payload = send_form(self.base, path, html=html)
        self.assertEqual(actual_status, status, payload)
        return payload

    def post(self, path, values, status, *, html=False):
        actual_status, payload = send_form(self.base, path, values, html=html)
        self.assertEqual(actual_status, status, payload)
        return payload

    def revision(self, model='Bridge', revision='1', **changes):
        params = {'model': model, 'revision': revision, 'terminals': 'A B C D E',
                  'allowed_edges': 'A B\nB C\nC D\nB E\nE C'}
        return self.post('/catalog/revisions', {**params, **changes}, 201)

    def bench(self, name='T01', board_type='Bridge/1'):
        return self.post('/catalog/benches', {'bench_id': name, 'board_type': board_type}, 201)

    def preview(self, status=200, **changes):
        form = {'board_type': 'Bridge/1', 'class_name': '周六通断课', 'plan_edges': 'A B\nB C',
                'measurement_pairs': 'A C\nA D\nC D'}
        return self.post('/drafts/preview', {**form, **changes}, status)

    def issue(self, draft):
        return self.post('/instructions/issue', {'draft_id': draft['draft_id'], 'edition': draft['edition']}, 201)

    def load(self, instruction='I-1', *, bench='T01', board='P01', status=201):
        return self.post('/boards/load', {'instruction_id': instruction, 'bench_id': bench, 'board_id': board}, status)

    def classroom(self):
        self.revision()
        self.bench()
        instruction = self.issue(self.preview())
        self.load(instruction['instruction_id'])
        return instruction

    def wire(self, a, b, action='connect', status=201, *, board='P01'):
        return self.post(f'/boards/{board}/wire', {'action': action, 'a': a, 'b': b}, status)

    def start(self, pair='A C', status=201, *, board='P01'):
        return self.post(f'/boards/{board}/measure', {'pair': pair}, status)

    def finish(self, attempt, reading=0, status=200):
        return self.post(f"/attempts/{attempt['number']}/finish", {'reading': reading}, status)

    def sign(self, attempt, status=201):
        return self.post(f"/attempts/{attempt['number']}/sign", {}, status)

    def class_log(self, name='周六通断课'):
        return self.get('/handover?' + urlencode({'class_name': name}))['certificates']
