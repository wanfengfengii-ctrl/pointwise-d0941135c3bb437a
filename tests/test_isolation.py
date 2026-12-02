"""双板隔离联练的端到端与求解器测试。

覆盖 ISOLATION.md 样例：教师台发单分配、三库手工转交领件/原执、
桌端离线实办与幂等复领、串桌/改报/排除动作 409、持板挡住普通接拆与
开测、点收幂等、缺件/未拔 409、交班落两笔实办、重开按原号复领，
以及无解 409 不占板与 422 格式错误。
"""
import json
import unittest
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from isolation.safety import BoardTopology, plan_round
from isolation_fixture import seed_teacher
from rehearse import running_server, send_form


SAMPLE_FORM = {
    'left_board': 'P01',
    'right_board': 'P02',
    'jumper': 'C A',
    'protected': 'A B',
    'left_required': 'disconnect A B',
    'right_required': 'connect C D',
    'left_options': 'connect B C\nconnect C E\nconnect C D',
    'right_options': 'connect A B',
}


class IsolationFlowTests(unittest.TestCase):
    def setUp(self):
        self._tmp = TemporaryDirectory(prefix='iso-tests-')
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.teacher_db = self.root / 'teacher.sqlite3'
        self.left_db = self.root / 'left.sqlite3'
        self.right_db = self.root / 'right.sqlite3'
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.teacher, self._ = self.stack.enter_context(
            running_server(self.teacher_db, demo=True))
        self.left, self._ = self.stack.enter_context(
            running_server(self.left_db, desk='left'))
        self.right, self._ = self.stack.enter_context(
            running_server(self.right_db, desk='right'))
        seed_teacher(self.teacher)

    def post(self, base, path, fields, status=200):
        actual, payload = send_form(base, path, fields)
        self.assertEqual(actual, status, f'{path}: {actual} {payload!r}')
        return payload

    def get(self, base, path, status=200, *, html=False):
        actual, payload = send_form(base, path, html=html)
        self.assertEqual(actual, status, f'GET {path}: {actual} {payload!r}')
        return payload

    def sample_issue(self, **overrides):
        form = dict(SAMPLE_FORM)
        form.update(overrides)
        return self.post(self.teacher, '/isolation', form, 201)

    def test_sample_allocation_and_full_handoff_flow(self):
        view = self.sample_issue()
        rid = view['round_id']
        self.assertRegex(rid, r'^R-[1-9][0-9]*$')
        self.assertEqual(view['status'], 'issued')
        self.assertTrue(view['maximal'])
        self.assertTrue(view['safety']['all_safe'])

        def decision(desk, text):
            for item in view['decisions'][desk]:
                if item['text'] == text:
                    return item
            raise AssertionError(f'{desk} 缺少决策 {text}')

        self.assertTrue(decision('left', 'disconnect A B')['approved'])
        self.assertTrue(decision('right', 'connect C D')['approved'])
        self.assertTrue(decision('left', 'connect C D')['approved'])
        self.assertFalse(decision('left', 'connect B C')['approved'])
        self.assertFalse(decision('left', 'connect C E')['approved'])
        self.assertTrue(decision('right', 'connect A B')['approved'])
        self.assertIn('接通', decision('left', 'connect B C')['reason'])
        self.assertIn('P01/A', decision('left', 'connect B C')['reason'])
        self.assertEqual([a['text'] for a in view['menus']['left']],
                         ['disconnect A B', 'connect C D'])
        self.assertEqual([a['text'] for a in view['menus']['right']],
                         ['connect C D', 'connect A B'])

        # 领件原文可从教师台 JSON 读回，且包含本桌获准名单。
        left_permit = self.get(self.teacher, f'/isolation/{rid}/permit/left')
        right_permit = self.get(self.teacher, f'/isolation/{rid}/permit/right')
        self.assertEqual(left_permit['desk'], 'left')
        self.assertEqual(left_permit['board_id'], 'P01')
        self.assertEqual({a['text'] for a in left_permit['approved_actions']},
                         {'disconnect A B', 'connect C D'})
        self.assertEqual(right_permit['fingerprint'], view['fingerprints']['right'])

        # 网页版领件页可打开并回显 JSON 原文。
        status, page = send_form(self.teacher, f'/isolation/{rid}/permit/left', html=True)
        self.assertEqual(status, 200)
        self.assertIn('bridge-isolation-permit', page)
        self.assertIn('connect C D', page)

        # 两桌分别用独立库载入本桌领件；重复载入同件幂等并保留（尚无）原执。
        imported = self.post(self.left, '/isolation/import',
                             {'permit': json.dumps(left_permit)}, 201)
        self.assertEqual(imported['round_id'], rid)
        self.post(self.left, '/isolation/import',
                  {'permit': json.dumps(left_permit)}, 200)
        self.post(self.right, '/isolation/import',
                  {'permit': json.dumps(right_permit)}, 201)

        # 串桌：把另一桌领件载入本桌 → 409。
        cross = self.post(self.left, '/isolation/import',
                          {'permit': json.dumps(right_permit)}, 409)
        self.assertIn('串桌', cross['error']['message'])
        self.post(self.right, '/isolation/import',
                  {'permit': json.dumps(left_permit)}, 409)
        # 坏材料 → 422。
        bad = self.post(self.left, '/isolation/import', {'permit': 'not-json{'}, 422)
        self.assertIn('JSON', bad['error']['message'])

        # 左桌按请求号实办必留：拆 A–B。
        left_receipt = self.post(self.left, f'/isolation/{rid}/act', {
            'request_id': 'L-REQ-1', 'action': 'disconnect', 'a': 'A', 'b': 'B'}, 201)
        self.assertEqual(left_receipt['kind'], 'bridge-isolation-receipt')
        self.assertEqual(left_receipt['round_id'], rid)
        self.assertEqual(left_receipt['desk'], 'left')
        self.assertEqual(left_receipt['board_id'], 'P01')
        self.assertEqual(left_receipt['pair'], ['A', 'B'])
        receipt_again = self.post(self.left, f'/isolation/{rid}/act', {
            'request_id': 'L-REQ-1', 'action': 'disconnect', 'a': 'B', 'b': 'A'}, 200)
        self.assertEqual(receipt_again, left_receipt)
        # 同号改动作 → 409。
        self.post(self.left, f'/isolation/{rid}/act', {
            'request_id': 'L-REQ-1', 'action': 'connect', 'a': 'A', 'b': 'B'}, 409)
        # 已实办后用新请求另办 → 409。
        self.post(self.left, f'/isolation/{rid}/act', {
            'request_id': 'L-REQ-2', 'action': 'connect', 'a': 'C', 'b': 'D'}, 409)
        # 名单上被排除的动作 → 409（即使换请求号）。
        excluded = self.post(self.left, f'/isolation/{rid}/act', {
            'request_id': 'L-REQ-X', 'action': 'connect', 'a': 'B', 'b': 'C'}, 409)
        self.assertIn('获准', excluded['error']['message'])
        # 桌端可按联练号复领原执。
        self.assertEqual(self.get(self.left, f'/isolation/{rid}/receipt'), left_receipt)

        # 右桌实办必留：接 C–D。
        right_receipt = self.post(self.right, f'/isolation/{rid}/act', {
            'request_id': 'R-REQ-1', 'action': 'connect', 'a': 'C', 'b': 'D'}, 201)

        # 教师台点收左执，重复点收同件不增记。
        received = self.post(self.teacher, f'/isolation/{rid}/receive',
                            {'receipt': json.dumps(left_receipt)}, 201)
        self.assertEqual(received['receipts']['left']['state'], 'received')
        repeat = self.post(self.teacher, f'/isolation/{rid}/receive',
                           {'receipt': json.dumps(left_receipt)}, 200)
        self.assertEqual(repeat['receipts']['left']['receipt_no'],
                         left_receipt['receipt_no'])
        # 点收格式错误 → 422；串单 → 409。
        self.post(self.teacher, f'/isolation/{rid}/receive', {'receipt': '{bad'}, 422)
        forged = dict(left_receipt, round_id='R-999')
        self.post(self.teacher, f'/isolation/{rid}/receive',
                 {'receipt': json.dumps(forged)}, 409)

        # 仍欠右执：交班、普通接拆、开测全部 409，板仍持。
        self.post(self.teacher, f'/isolation/{rid}/complete', {'unplugged': '1'}, 409)
        wire_blocked = self.post(self.teacher, '/boards/P01/wire',
                                 {'action': 'disconnect', 'a': 'B', 'b': 'E'}, 409)
        self.assertIn('持板', wire_blocked['error']['message'])
        self.post(self.teacher, '/boards/P02/measure', {'pair': 'C D'}, 409)

        # 点收右执；未拔登记交班 → 409；非法值 → 422。
        self.post(self.teacher, f'/isolation/{rid}/receive',
                  {'receipt': json.dumps(right_receipt)}, 201)
        self.post(self.teacher, f'/isolation/{rid}/complete', {'unplugged': '0'}, 409)
        self.post(self.teacher, f'/isolation/{rid}/complete', {'unplugged': '2'}, 422)

        done = self.post(self.teacher, f'/isolation/{rid}/complete',
                         {'unplugged': '1'}, 200)
        self.assertEqual(done['status'], 'completed')
        self.assertEqual(done['handover']['actual']['left']['action']['text'],
                         'disconnect A B')
        self.assertEqual(done['handover']['actual']['right']['action']['text'],
                         'connect C D')
        edges = {bid: [e['pair'] for e in items]
                 for bid, items in done['handover']['board_edges'].items()}
        self.assertEqual(edges['P01'], [['B', 'E']])
        self.assertEqual(edges['P02'], [['C', 'D']])
        self.assertFalse(done['handover']['protected_after']['connected'])

        # 持板解除：右板新开普通 C–D 验通，实际有 C–D 故预期导通。
        opened = self.post(self.teacher, '/boards/P02/measure', {'pair': 'C D'}, 201)
        self.assertEqual(opened['expected'], 1)
        finished = self.post(self.teacher, f"/attempts/{opened['number']}/finish",
                             {'reading': '1'}, 200)
        self.assertEqual(finished['outcome'], 'matched')
        cert = self.post(self.teacher, f"/attempts/{opened['number']}/sign", {}, 201)
        self.assertEqual(self.get(self.teacher, f"/certificates/{cert['number']}")['number'],
                         cert['number'])
        # 普通接拆恢复。
        self.post(self.teacher, '/boards/P01/wire',
                  {'action': 'connect', 'a': 'A', 'b': 'B'}, 201)

        # 网页详情页包含名单、待收/实收与交班结果。
        _, page = send_form(self.teacher, f'/isolation/{rid}', html=True)
        for needle in ('发定名单与逐项结论', '采用的分配规则', '交班结果',
                       'disconnect A B', 'connect C D', left_receipt['receipt_no']):
            self.assertIn(needle, page)
        _, home = send_form(self.teacher, '/isolation', html=True)
        self.assertIn('开双板隔离联练单', home)
        _, desk_home = send_form(self.left, '/isolation', html=True)
        self.assertIn('左桌端', desk_home)
        _, desk_page = send_form(self.left, f'/isolation/{rid}', html=True)
        self.assertIn('实办原执', desk_page)

        # 重开教师台：按联练号查交班与两份原执。
        self.stack.close()
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.teacher, _ = self.stack.enter_context(
            running_server(self.teacher_db, demo=True))
        reopened = self.get(self.teacher, f'/isolation/{rid}')
        self.assertEqual(reopened['status'], 'completed')
        self.assertEqual(reopened['receipts']['left']['receipt_no'],
                         left_receipt['receipt_no'])
        self.assertEqual(reopened['receipts']['right']['receipt_no'],
                         right_receipt['receipt_no'])
        self.assertEqual([e['pair'] for e in self.get(self.teacher, '/boards/P01')['actual_edges']],
                         [['A', 'B'], ['B', 'E']])

        # 重开左桌端：按原号复领，原请求号原动作重投返回同一原执。
        self.left, _ = self.stack.enter_context(
            running_server(self.left_db, desk='left'))
        self.assertEqual(self.get(self.left, f'/isolation/{rid}/receipt'), left_receipt)
        replay = self.post(self.left, f'/isolation/{rid}/act', {
            'request_id': 'L-REQ-1', 'action': 'disconnect', 'a': 'A', 'b': 'B'}, 200)
        self.assertEqual(replay, left_receipt)


class IsolationNoSolutionTests(unittest.TestCase):
    def setUp(self):
        self._tmp = TemporaryDirectory(prefix='iso-no-solution-')
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.teacher, _ = self.stack.enter_context(
            running_server(self.root / 'teacher.sqlite3', demo=True))
        seed_teacher(self.teacher)

    def post(self, path, fields, status):
        actual, payload = send_form(self.teacher, path, fields)
        self.assertEqual(actual, status, payload)
        return payload

    def test_unsafe_required_pair_returns_409_and_keeps_boards_normal(self):
        form = dict(SAMPLE_FORM)
        form.update({'left_required': 'connect B C', 'right_required': 'connect A B',
                     'left_options': '', 'right_options': ''})
        denied = self.post('/isolation', form, 409)
        self.assertIn('无安全发单方案', denied['error']['message'])
        rounds = send_form(self.teacher, '/isolation')[1]['rounds']
        self.assertEqual(rounds, [])
        # 两板仍可普通办理：左拆 A–B（样例原接）成功。
        wire = self.post('/boards/P01/wire',
                          {'action': 'disconnect', 'a': 'A', 'b': 'B'}, 201)
        self.assertEqual([e['pair'] for e in wire['actual_edges']], [['B', 'E']])

    def test_format_errors_return_422(self):
        bad_action = dict(SAMPLE_FORM, left_required='frob A B')
        self.post('/isolation', bad_action, 422)
        missing = dict(SAMPLE_FORM)
        del missing['jumper']
        self.post('/isolation', missing, 422)
        bad_pair = dict(SAMPLE_FORM, jumper='C')
        self.post('/isolation', bad_pair, 422)
        same_board = dict(SAMPLE_FORM, right_board='P01')
        self.post('/isolation', same_board, 422)


class PlannerUnitTests(unittest.TestCase):
    def _topos(self, left_edges, right_edges):
        terms = ['A', 'B', 'C', 'D', 'E']
        allowed = frozenset({('A', 'B'), ('B', 'C'), ('B', 'E'), ('C', 'D'), ('C', 'E')})
        return (BoardTopology('left', 'P01', 'Bridge', '1', tuple(terms), allowed,
                              frozenset(left_edges)),
                BoardTopology('right', 'P02', 'Bridge', '1', tuple(terms), allowed,
                              frozenset(right_edges)))

    def test_reversed_and_duplicate_options_count_once(self):
        left, right = self._topos({('A', 'B'), ('B', 'E')}, set())
        plan = plan_round(
            left_board_id='P01', right_board_id='P02', left_topo=left, right_topo=right,
            jumper=('C', 'A'), protected=('A', 'B'),
            left_required_text='disconnect A B', right_required_text='connect C D',
            left_options_text='connect B C\nconnect C B\nconnect B C\n',
            right_options_text='')
        options = [d for d in plan['decisions']['left'] if d['kind'] == 'option']
        self.assertEqual(len(options), 1)
        self.assertEqual(options[0]['text'], 'connect B C')
        self.assertTrue(plan['maximal'])

    def test_baseline_already_connected_is_no_solution(self):
        # 左原况含 B–C（接头端 C 已连到保护端 A 所在分量），
        # 右原况含 A–B（接头端 A 即保护端 B 的对端），原况即接通。
        left, right = self._topos({('A', 'B'), ('B', 'C')}, {('A', 'B')})
        with self.assertRaises(Exception) as caught:
            plan_round(
                left_board_id='P01', right_board_id='P02', left_topo=left, right_topo=right,
                jumper=('C', 'A'), protected=('A', 'B'),
                left_required_text='disconnect A B', right_required_text='disconnect A B',
                left_options_text='', right_options_text='')
        self.assertEqual(caught.exception.status, 409)


if __name__ == '__main__':
    unittest.main()
