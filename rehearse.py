import argparse
import json
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

from board.web import SAMPLE_PATH, make_server


@contextmanager
def running_server(database, *, demo=False):
    with make_server(database, port=0, demo=demo) as server:
        worker = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.05}, daemon=True)
        worker.start()
        try:
            yield f'http://127.0.0.1:{server.server_port}', server.seed_state
        finally:
            server.shutdown()
            worker.join()


def send_form(base, path, fields=None, *, html=False):
    route = urlsplit(path)
    if route.scheme or route.netloc or not route.path.startswith('/'):
        raise ValueError('演练动作须使用本服务的绝对路径。')
    headers = {'Accept': 'text/html' if html else 'application/json'}
    data = None
    if fields is not None:
        data = urlencode(fields).encode('ascii')
        headers['Content-Type'] = 'application/x-www-form-urlencoded'
    request = Request(base.rstrip('/') + path, data=data, headers=headers)
    try:
        response = urlopen(request, timeout=5)
    except HTTPError as error:
        response = error
    with response:
        text = response.read().decode('utf-8')
        return response.status, text if html else json.loads(text)


def scenario(case_id, inputs, expected, actual, downstream_expected, downstream_actual, code_paths, oracle):
    evidence = {'case_id': case_id, 'input': inputs, 'expected': expected, 'actual': actual,
                'downstream_expected': downstream_expected, 'downstream_actual': downstream_actual,
                'code_paths': code_paths, 'oracle': oracle}
    print('POINTWISE_SCENARIO ' + json.dumps(evidence, ensure_ascii=False, sort_keys=True), flush=True)


def _equal(actual, expected):
    if actual != expected:
        raise AssertionError(f'实际 {actual!r}，预期 {expected!r}')


def _normal_demo(sample):
    actions = sample['actions']
    with TemporaryDirectory(prefix='classroom-demo-') as directory:
        database = Path(directory) / 'demo.sqlite3'
        with running_server(database, demo=True) as (base, seed):
            _equal(seed, 'created')
            status, instruction = send_form(base, '/instructions/I-1')
            _equal(status, 200)
            planned = next(item['continuity'] for item in instruction['expectations'] if item['pair'] == ['A', 'C'])
            _equal(planned, 1)
            results = [send_form(base, action['path'], action.get('fields')) for action in actions]
            _equal([status for status, _ in results], [201, 201, 201, 200, 201])
            _, wire, opened, finished, cert = [body for _, body in results]
            receipt = wire['receipt']['receipt']
            _equal(wire['receipt']['pair'], ['A', 'B'])
            _equal(opened['pair'], ['A', 'C'])
            _equal(opened['opening_edges'], [{'pair': ['A', 'B'], 'receipt': receipt}])
            _equal(opened['expected'], 0)
            _equal(finished['outcome'], 'matched')
            _equal(finished['reading'], 0)
            _equal(cert['attempt'], finished)
            status, rewired = send_form(base, '/boards/P01/wire', {'action': 'disconnect', 'a': 'B', 'b': 'A'})
            _equal(status, 201)
            _equal(rewired['actual_edges'], [])
        with running_server(database, demo=True) as (base, seed):
            _equal(seed, 'existing')
            cert_url = f"/certificates/{cert['number']}"
            status, retrieved = send_form(base, cert_url)
            _equal(status, 200)
            _equal(retrieved, cert)
            _, page = send_form(base, cert_url, html=True)
            if cert['number'] not in page or receipt not in page or '开测实接' not in page:
                raise AssertionError('签件网页未回显原号和开测证据。')
    actual = {'plan': planned, 'real': opened['expected']}
    downstream = {'outcome': retrieved['attempt']['outcome'], 'reading': retrieved['attempt']['reading'],
                  'opening_edges': [edge['pair'] for edge in retrieved['attempt']['opening_edges']]}
    scenario('n5', {'plan_edges': [['A', 'B'], ['B', 'C']], 'actual_edges': [['A', 'B']], 'pair': ['A', 'C']},
             {'plan': 1, 'real': 0}, actual, {'outcome': 'matched', 'reading': 0, 'opening_edges': [['A', 'B']]},
             downstream, ['lesson/circuit_preview.py', 'measurement/attempts.py', 'signoff/history.py'],
             '手工沿计划走 A–B–C。实接只有 A–B，C 孤立。拆板重开后旧签件仍列 A–B。')
    print(f"施工单 I-1 计划 A–C 导通。实接预期断开，读值相符；签件 {retrieved['number']} 已在重开后复领。")


def main():
    parser = argparse.ArgumentParser(description='运行正常课程演示或提交原始表单动作')
    parser.add_argument('--url', help='已启动的本地课堂入口')
    parser.add_argument('--actions', type=Path, help='包含 actions 列表的原始表单文件')
    options = parser.parse_args()
    sample = json.loads((options.actions or SAMPLE_PATH).read_text(encoding='utf-8'))
    if options.url:
        for action in sample['actions']:
            status, result = send_form(options.url, action['path'], action.get('fields'))
            print(json.dumps({'path': action['path'], 'status': status, 'result': result}, ensure_ascii=False))
        return
    if options.actions:
        parser.error('--actions 需与 --url 一起使用')
    _normal_demo(sample)


if __name__ == '__main__':
    main()
