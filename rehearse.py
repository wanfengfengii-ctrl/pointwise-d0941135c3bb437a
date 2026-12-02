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
def running_server(database, *, demo=False, desk=None):
    with make_server(database, port=0, demo=demo, desk=desk) as server:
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


def _isolation_demo():
    """双板隔离联练样例全流程：发单分配、三库转交、离线实办、点收交班与重开复领。"""
    from isolation_fixture import seed_teacher

    form = {
        'left_board': 'P01', 'right_board': 'P02', 'jumper': 'C A', 'protected': 'A B',
        'left_required': 'disconnect A B', 'right_required': 'connect C D',
        'left_options': 'connect B C\nconnect C E\nconnect C D',
        'right_options': 'connect A B',
    }
    with TemporaryDirectory(prefix='isolation-demo-') as directory:
        root = Path(directory)
        teacher_db, left_db, right_db = root / 'teacher.sqlite3', root / 'left.sqlite3', root / 'right.sqlite3'

        # 阶段零：独立空闲教师库验证无解负例——必留组合本身接通保护端子 → 409，
        # 不建轮次、不占板，两板仍可普通办理。
        with running_server(root / 'negative.sqlite3', demo=True) as (neg_teacher, _):
            seed_teacher(neg_teacher)
            neg = dict(form, left_required='connect B C', right_required='connect A B',
                       left_options='', right_options='')
            neg_status, neg_body = send_form(neg_teacher, '/isolation', neg)
            assert neg_status == 409 and '无安全发单方案' in neg_body['error']['message'], neg_body
            neg_wire_status, neg_wire = send_form(neg_teacher, '/boards/P01/wire',
                                                  {'action': 'disconnect', 'a': 'A', 'b': 'B'})
            assert neg_wire_status == 201 and [e['pair'] for e in neg_wire['actual_edges']] == [['B', 'E']]

        # 阶段一：教师台新演示库装板、接样例实接并发单、导出两桌领件。
        with running_server(teacher_db, demo=True) as (teacher, _):
            seed_teacher(teacher)
            status, view = send_form(teacher, '/isolation', form)
            assert status == 201, (status, view)
            rid = view['round_id']
            assert view['safety']['all_safe'] and view['maximal']
            decisions = {desk: {d['text']: d for d in view['decisions'][desk]}
                         for desk in ('left', 'right')}
            assert decisions['left']['disconnect A B']['approved']
            assert decisions['right']['connect C D']['approved']
            assert decisions['left']['connect C D']['approved']
            assert not decisions['left']['connect B C']['approved']
            assert not decisions['left']['connect C E']['approved']
            assert decisions['right']['connect A B']['approved']
            left_permit = send_form(teacher, f'/isolation/{rid}/permit/left')[1]
            right_permit = send_form(teacher, f'/isolation/{rid}/permit/right')[1]

        # 阶段二：教师台停机；左右桌用各自独立库载件并离线实办。
        with running_server(left_db, desk='left') as (left, _), \
                running_server(right_db, desk='right') as (right, _):
            assert send_form(left, '/isolation/import', {'permit': json.dumps(left_permit)})[0] == 201
            assert send_form(right, '/isolation/import', {'permit': json.dumps(right_permit)})[0] == 201
            cross_status, cross_body = send_form(
                left, '/isolation/import', {'permit': json.dumps(right_permit)})
            assert cross_status == 409 and '串桌' in cross_body['error']['message']
            left_status, left_receipt = send_form(left, f'/isolation/{rid}/act', {
                'request_id': 'L-DEMO-1', 'action': 'disconnect', 'a': 'A', 'b': 'B'})
            assert left_status == 201 and left_receipt['receipt_no']
            replay_status, replay = send_form(left, f'/isolation/{rid}/act', {
                'request_id': 'L-DEMO-1', 'action': 'disconnect', 'a': 'B', 'b': 'A'})
            assert replay_status == 200 and replay == left_receipt
            changed_status, _ = send_form(left, f'/isolation/{rid}/act', {
                'request_id': 'L-DEMO-1', 'action': 'connect', 'a': 'A', 'b': 'B'})
            assert changed_status == 409
            excluded_status, excluded_body = send_form(left, f'/isolation/{rid}/act', {
                'request_id': 'L-DEMO-X', 'action': 'connect', 'a': 'B', 'b': 'C'})
            assert excluded_status == 409 and '获准' in excluded_body['error']['message']
            right_status, right_receipt = send_form(right, f'/isolation/{rid}/act', {
                'request_id': 'R-DEMO-1', 'action': 'connect', 'a': 'C', 'b': 'D'})
            assert right_status == 201

        # 阶段三：重开教师台，点收两桌原执、登记拔接头并交班。
        with running_server(teacher_db, demo=True) as (teacher, seed_state):
            assert seed_state == 'existing'
            assert send_form(teacher, f'/isolation/{rid}/receive',
                             {'receipt': json.dumps(left_receipt)})[0] == 201
            repeat_status, repeat_view = send_form(teacher, f'/isolation/{rid}/receive',
                                                   {'receipt': json.dumps(left_receipt)})
            assert repeat_status == 200
            assert repeat_view['receipts']['left']['receipt_no'] == left_receipt['receipt_no']
            hold_status, hold_body = send_form(teacher, f'/isolation/{rid}/complete',
                                                {'unplugged': '1'})
            assert hold_status == 409 and '缺件' in hold_body['error']['message']
            wire_blocked, wire_blocked_body = send_form(teacher, '/boards/P01/wire',
                                                       {'action': 'connect', 'a': 'B', 'b': 'C'})
            assert wire_blocked == 409 and '持板' in wire_blocked_body['error']['message']
            assert send_form(teacher, f'/isolation/{rid}/receive',
                             {'receipt': json.dumps(right_receipt)})[0] == 201
            unplug0_status, unplug0 = send_form(teacher, f'/isolation/{rid}/complete',
                                                {'unplugged': '0'})
            assert unplug0_status == 409 and '未拔' in unplug0['error']['message']
            done_status, done = send_form(teacher, f'/isolation/{rid}/complete',
                                          {'unplugged': '1'})
            assert done_status == 200 and done['status'] == 'completed'
            edges = {bid: [e['pair'] for e in items]
                     for bid, items in done['handover']['board_edges'].items()}
            assert edges == {'P01': [['B', 'E']], 'P02': [['C', 'D']]}, edges
            assert not done['handover']['protected_after']['connected']
            opened_status, opened = send_form(teacher, '/boards/P02/measure', {'pair': 'C D'})
            assert opened_status == 201 and opened['expected'] == 1
            _, finished = send_form(teacher, f"/attempts/{opened['number']}/finish",
                                    {'reading': '1'})
            assert finished['outcome'] == 'matched'
            reopened = send_form(teacher, f'/isolation/{rid}')[1]
            assert reopened['status'] == 'completed'
            assert reopened['receipts']['left']['receipt_no'] == left_receipt['receipt_no']

        # 阶段四：重开左桌库，按原号复领原执。
        with running_server(left_db, desk='left') as (left_again, _):
            retrieved = send_form(left_again, f'/isolation/{rid}/receipt')[1]
            assert retrieved == left_receipt

    scenario('i1',
             {'form': form, 'jumper': ['C', 'A'], 'protected': ['A', 'B'],
              'boards': {'P01': ['A-B', 'B-E'], 'P02': []}},
             {'approved': {'left_required': 'disconnect A B', 'left_option_CD': True,
                           'left_BC': False, 'left_CE': False, 'right_AB': True,
                           'right_required_CD': True},
              'flow': ['issue-201', 'cross-desk-409', 'act-left-201', 'replay-200',
                       'changed-409', 'excluded-409', 'receive', 'missing-409',
                       'hold-wire-409', 'unplugged0-409', 'complete-200',
                       'P01=[B,E]', 'P02=[C,D]', 'measure-CD-expected-1', 'reopen-receipt']},
             {'round_id': rid, 'final_edges': edges,
              'left_receipt': left_receipt['receipt_no'], 'right_receipt': right_receipt['receipt_no']},
             {'reopened_status': 'completed', 'receipts_persisted': True, 'reopen_receipt_equal': True},
             {'reopened_status': reopened['status'],
              'receipts_persisted': reopened['receipts']['left']['receipt_no'] == left_receipt['receipt_no'],
              'reopen_receipt_equal': retrieved == left_receipt},
             ['isolation/safety.py', 'isolation/flow.py', 'isolation/web.py', 'tests/test_isolation.py'],
             '贪心规范序分配得到 α 名单：右接 A–B 获准，左接 B–C/C–E 因组合回路排除，左接 C–D 获准；'
             '两笔必留实办落板后 P01 只余 B–E、P02 实接 C–D，保护端子对保持断开。')
    print(f"双板联练 {rid} 全流程通过：名单分配、三库转交、离线实办、409 拦截、点收交班与重开复领均符合样例。",
          flush=True)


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
    _isolation_demo()


if __name__ == '__main__':
    main()
