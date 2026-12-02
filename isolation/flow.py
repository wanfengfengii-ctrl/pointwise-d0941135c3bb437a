"""隔离联练的业务流程：教师台发单/点收/交班，桌端载件/实办/复领。

所有函数都在调用方已开启的写事务内执行（与 board.forms 等既有模块一致），
不自行管理事务。
"""
import json

from board.loading import get_board_binding, list_board_bindings
from board.occupancy import get_board_occupant
from board.storage import public_id
from board.wiring import apply_wire_event, get_actual_edges
from catalog.revisions import get_revision
from catalog.terminals import BusinessError
from isolation.actions import (ACTION_CONNECT, action_key, parse_action_parts,
                                validate_request_id, validate_round_id)
from isolation.holds import isolation_hold_round
from isolation.safety import (BoardTopology, handover_protected_state, plan_round)
from isolation.storage import (DESKS, DESK_BOARD_COLUMN, get_desk_action_row,
                                get_permit_row, get_receipt_row, get_round_row,
                                list_desk_permit_rows, list_receipt_rows,
                                list_round_rows, parse_json_column)

PERMIT_KIND = 'bridge-isolation-permit'
RECEIPT_KIND = 'bridge-isolation-receipt'
HANDOFF_FORMAT = 1


# ---------------------------------------------------------------------------
# 教师台：发单
# ---------------------------------------------------------------------------

def _topology(db, board_id, desk):
    binding = get_board_binding(db, board_id)
    revision = get_revision(db, binding['model'], binding['revision'])
    edges = get_actual_edges(db, board_id)
    return BoardTopology.from_record(desk, board_id, binding, revision, edges)


def _split_pair_text(text, label):
    if not isinstance(text, str):
        raise BusinessError(422, f'{label}须为两个端子键。')
    parts = text.split()
    if len(parts) != 2 or not all(part.strip() for part in parts):
        raise BusinessError(422, f'{label}须用空格分开两个端子键（左板、右板顺序），例如 `C A`。')
    return parts[0].strip(), parts[1].strip()


def create_round(db, values):
    left_board = (values.get('left_board') or '').strip()
    right_board = (values.get('right_board') or '').strip()
    if not left_board or not right_board:
        raise BusinessError(422, '请选择两块实板。')
    if left_board == right_board:
        raise BusinessError(422, '左、右桌须选择两块不同的实板。')
    jumper = _split_pair_text(values.get('jumper', ''), '固定跨板接头')
    protected = _split_pair_text(values.get('protected', ''), '保护端子对')

    for board_id in (left_board, right_board):
        get_board_binding(db, board_id)  # 未知实板按既有约定 404
        occupant = get_board_occupant(db, board_id)
        if occupant is not None:
            raise BusinessError(409, f'实板 {board_id} 正由测项 {occupant} 独占，不能开联练。')
        held = isolation_hold_round(db, board_id)
        if held is not None:
            raise BusinessError(409, f'实板 {board_id} 已被联练 {held} 持有，不能重复发单。')

    left_topo = _topology(db, left_board, 'left')
    right_topo = _topology(db, right_board, 'right')

    plan = plan_round(
        left_board_id=left_board, right_board_id=right_board,
        left_topo=left_topo, right_topo=right_topo,
        jumper=jumper, protected=protected,
        left_required_text=values.get('left_required', ''),
        right_required_text=values.get('right_required', ''),
        left_options_text=values.get('left_options', '') or '',
        right_options_text=values.get('right_options', '') or '',
    )

    cursor = db.execute('''
        INSERT INTO iso_rounds
            (round_id, status, left_board, right_board, jumper_l, jumper_r,
             protected_l, protected_r, left_topology, right_topology,
             submission, plan, unplugged)
        VALUES ('', 'issued', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)
        ''', (left_board, right_board, plan['jumper']['left'], plan['jumper']['right'],
              plan['protected']['left'], plan['protected']['right'],
              json.dumps(left_topo.public(), ensure_ascii=False),
              json.dumps(right_topo.public(), ensure_ascii=False),
              json.dumps({
                  'left_board': left_board, 'right_board': right_board,
                  'jumper': ' '.join(jumper), 'protected': ' '.join(protected),
                  'left_required': values.get('left_required', ''),
                  'right_required': values.get('right_required', ''),
                  'left_options': values.get('left_options', '') or '',
                  'right_options': values.get('right_options', '') or '',
              }, ensure_ascii=False),
              json.dumps(plan, ensure_ascii=False)))
    round_id = public_id('R', cursor.lastrowid)
    db.execute('UPDATE iso_rounds SET round_id=? WHERE id=?', (round_id, cursor.lastrowid))
    return round_view(db, get_round_row(db, round_id))


def list_round_summaries(db):
    result = []
    for row in list_round_rows(db):
        receipts = list_receipt_rows(db, row['round_id'])
        result.append({'round_id': row['round_id'], 'status': row['status'],
                       'left_board': row['left_board'], 'right_board': row['right_board'],
                       'created_at': row['created_at'], 'completed_at': row['completed_at'],
                       'received': {desk: desk in receipts for desk in DESKS}})
    return result


# ---------------------------------------------------------------------------
# 教师台：查单视图与领件
# ---------------------------------------------------------------------------

def _action_from_material(material):
    return {'action': material['action'], 'a': material['a'], 'b': material['b'],
            'pair': [material['a'], material['b']],
            'text': f"{material['action']} {material['a']} {material['b']}"}


def round_view(db, row=None):
    if row is None:
        raise BusinessError(404, '查无联练。')
    plan = parse_json_column(row, 'plan', '发单方案')
    submission = parse_json_column(row, 'submission', '发单表单')
    left_topo_data = parse_json_column(row, 'left_topology', '左板原况')
    right_topo_data = parse_json_column(row, 'right_topology', '右板原况')
    receipt_rows = list_receipt_rows(db, row['round_id'])

    receipts = {}
    for desk in DESKS:
        rrow = receipt_rows.get(desk)
        receipts[desk] = {
            'state': 'received' if rrow is not None else 'pending',
            'receipt_no': rrow['receipt_no'] if rrow else None,
            'request_id': rrow['request_id'] if rrow else None,
            'received_at': rrow['created_at'] if rrow else None,
            'receipt': json.loads(rrow['material']) if rrow else None,
        }

    handover = None
    if row['status'] == 'completed':
        actions = {}
        for desk in DESKS:
            rrow = receipt_rows[desk]
            material = json.loads(rrow['material'])
            actions[desk] = _action_from_material(material)
        left_topo = _topology_from_stored(left_topo_data, 'left', row['left_board'])
        right_topo = _topology_from_stored(right_topo_data, 'right', row['right_board'])
        final_state = handover_protected_state(
            left_topo, right_topo, plan['protected']['pair'],
            actions['left'], actions['right'])
        handover = {
            'completed_at': row['completed_at'],
            'actual': {desk: {'action': actions[desk],
                              'receipt_no': receipts[desk]['receipt_no'],
                              'request_id': receipts[desk]['request_id']}
                       for desk in DESKS},
            'board_edges': {row['left_board']: get_actual_edges(db, row['left_board']),
                            row['right_board']: get_actual_edges(db, row['right_board'])},
            'protected_after': final_state,
        }

    return {
        'round_id': row['round_id'],
        'status': row['status'],
        'created_at': row['created_at'],
        'completed_at': row['completed_at'],
        'left_board': row['left_board'],
        'right_board': row['right_board'],
        'boards': {'left': left_topo_data, 'right': right_topo_data},
        'submission': submission,
        'allocation_rule': plan['allocation_rule'],
        'rule_key': plan['rule_key'],
        'jumper': plan['jumper'],
        'protected': plan['protected'],
        'decisions': plan['decisions'],
        'menus': plan['menus'],
        'safety': plan['safety'],
        'maximal': plan['maximal'],
        'fingerprints': plan['fingerprints'],
        'unplugged': row['unplugged'],
        'receipts': receipts,
        'handover': handover,
    }


def _topology_from_stored(data, desk, board_id):
    return BoardTopology(
        desk=desk, board_id=board_id, model=data['model'], revision=data['revision'],
        terminals=tuple(data['terminals']),
        allowed_edges=frozenset(tuple(e) for e in data['allowed_edges']),
        original_edges=frozenset(tuple(e) for e in data['actual_edges']))


def permit_object(db, round_id, desk):
    if desk not in DESKS:
        raise BusinessError(404, '查无此桌位领件。')
    row = get_round_row(db, validate_round_id(round_id))
    view = round_view(db, row)
    board_data = view['boards'][desk]
    other = 'right' if desk == 'left' else 'left'
    approved_actions = [
        {k: decision[k] for k in ('action', 'a', 'b', 'pair', 'text')}
        for decision in view['decisions'][desk] if decision['approved']
    ]
    options = [decision for decision in view['decisions'][desk] if decision['kind'] == 'option']
    permit = {
        'kind': PERMIT_KIND,
        'format': HANDOFF_FORMAT,
        'round_id': view['round_id'],
        'desk': desk,
        'board_id': view[f'{desk}_board'],
        'counterpart_desk': other,
        'counterpart_board_id': view[f'{other}_board'],
        'board': board_data,
        'jumper': view['jumper'],
        'jumper_pair': view['jumper']['pair'],
        'protected': view['protected']['pair'],
        'protected_pair': view['protected']['pair'],
        'required': next(d for d in view['decisions'][desk] if d['kind'] == 'required'),
        'approved_actions': approved_actions,
        'options': options,
        'allocation_rule': view['allocation_rule'],
        'rule_key': view['rule_key'],
        'fingerprint': view['fingerprints'][desk],
        'issued_at': view['created_at'],
    }
    return permit


# ---------------------------------------------------------------------------
# 桌端：载入领件
# ---------------------------------------------------------------------------

def _load_handoff(text, kind, label):
    if not isinstance(text, str) or not text.strip():
        raise BusinessError(422, f'{label}内容为空，请粘贴完整 JSON 原文。')
    try:
        obj = json.loads(text)
    except ValueError as error:
        raise BusinessError(422, f'{label}不是有效 JSON：{error.msg}') from error
    if not isinstance(obj, dict):
        raise BusinessError(422, f'{label}须为 JSON 对象。')
    if obj.get('kind') != kind or obj.get('format') != HANDOFF_FORMAT:
        raise BusinessError(422, f'{label}类型或版本标识不正确，须由本台联练流程完整转出。')
    return obj


def import_permit(db, permit_text, desk_role):
    permit = _load_handoff(permit_text, PERMIT_KIND, '领件')
    round_id = validate_round_id(permit.get('round_id', ''))
    desk = permit.get('desk')
    if desk not in DESKS:
        raise BusinessError(422, '领件中的桌位标识只能是 left 或 right。')
    if desk_role in DESKS and desk != desk_role:
        raise BusinessError(409, f'本桌端固定为 {desk_role} 桌，不能载入 {desk} 桌的领件（串桌）。')
    board = permit.get('board')
    if not isinstance(board, dict) or not isinstance(board.get('terminals'), list) \
            or not isinstance(board.get('allowed_edges'), list) or not isinstance(board.get('actual_edges'), list):
        raise BusinessError(422, '领件缺少完整的本板端子、许可边或原况实接。')
    if not isinstance(permit.get('approved_actions'), list) or not permit['approved_actions']:
        raise BusinessError(422, '领件缺少本桌获准动作名单。')
    if not isinstance(permit.get('fingerprint'), str) or not permit['fingerprint']:
        raise BusinessError(422, '领件缺少名单指纹。')
    # 结构层面复算每个获准动作可解析、端子已知。
    index = build_index(board['terminals'])
    for item in permit['approved_actions']:
        if not isinstance(item, dict):
            raise BusinessError(422, '领件获准动作格式错误。')
        parse_action_parts(item.get('action'), item.get('a'), item.get('b'), index,
                           where='领件获准动作')

    existing = db.execute('SELECT * FROM iso_desk_permits WHERE round_id=?', (round_id,)).fetchone()
    if existing is not None:
        stored = json.loads(existing['permit_json'])
        if stored == permit:
            return desk_round_view(db, round_id), False
        raise BusinessError(409, f'本桌库已有联练 {round_id} 的不同领件，不能改载另一份。')

    cursor = db.execute('''
        INSERT INTO iso_desk_permits (round_id, desk, board_id, permit_json)
        VALUES (?, ?, ?, ?)
        ''', (round_id, desk, str(permit.get('board_id') or board.get('board_id') or ''),
              json.dumps(permit, ensure_ascii=False, sort_keys=True)))
    return desk_round_view(db, round_id), True


def build_index(terminals):
    from catalog.terminals import build_terminal_index
    return build_terminal_index(terminals)


def desk_round_view(db, round_id):
    rid = validate_round_id(round_id)
    row = get_permit_row(db, rid)
    permit = json.loads(row['permit_json'])
    action_row = get_desk_action_row(db, rid)
    receipt = json.loads(action_row['receipt_json']) if action_row is not None else None
    return {'round_id': rid, 'desk': row['desk'], 'board_id': row['board_id'],
            'permit': permit, 'action': receipt, 'receipt': receipt,
            'has_action': action_row is not None}


def desk_home_view(db, desk_role):
    permits = []
    for row in list_desk_permit_rows(db):
        permit = json.loads(row['permit_json'])
        action_row = get_desk_action_row(db, row['round_id'])
        permits.append({'round_id': row['round_id'], 'desk': row['desk'],
                        'board_id': row['board_id'], 'created_at': row['created_at'],
                        'has_action': action_row is not None,
                        'action': json.loads(action_row['receipt_json']) if action_row else None,
                        'fingerprint': permit.get('fingerprint')})
    return {'desk': desk_role, 'permits': permits}


# ---------------------------------------------------------------------------
# 桌端：按请求号实办一项获准动作并领原执
# ---------------------------------------------------------------------------

def desk_act(db, round_id, values, desk_role):
    rid = validate_round_id(round_id)
    prow = get_permit_row(db, rid)
    permit = json.loads(prow['permit_json'])
    if desk_role in DESKS and permit['desk'] != desk_role:
        raise BusinessError(409, '桌端身份与领件桌位不符（串桌）。')

    request_id = validate_request_id(values.get('request_id', ''))
    board = permit['board']
    index = build_index(board['terminals'])
    action = parse_action_parts(values.get('action', ''), values.get('a', ''),
                                values.get('b', ''), index)

    approved_keys = {action_key(item) for item in permit['approved_actions']}
    if action_key(action) not in approved_keys:
        raise BusinessError(409, '所报动作不在本桌发定名单的获准项内（被排除动作或改报），不予实办。')

    from isolation.actions import eligibility, edges_set
    allowed = edges_set(board['allowed_edges'])
    present = edges_set(board['actual_edges'])
    ok, _code, reason = eligibility(action['action'], (action['a'], action['b']), allowed, present)
    if not ok:
        raise BusinessError(409, f'领件冻结原板况下该动作无办理资格：{reason}。')

    existing = get_desk_action_row(db, rid)
    if existing is not None:
        same_action = (existing['action'] == action['action']
                       and existing['a'] == action['a'] and existing['b'] == action['b'])
        if existing['request_id'] == request_id and same_action:
            return json.loads(existing['receipt_json']), False
        if existing['request_id'] == request_id:
            raise BusinessError(409, '同一请求号已按另一动作实办，属于改报，拒绝重复办理。')
        raise BusinessError(409, '本桌在该联练每轮只实办一项，已有实办原执，不能另办。')

    receipt_no = f'IR-{prow["id"]}-{permit["desk"]}-1'
    receipt = {
        'kind': RECEIPT_KIND,
        'format': HANDOFF_FORMAT,
        'round_id': rid,
        'desk': permit['desk'],
        'board_id': permit['board_id'],
        'request_id': request_id,
        'receipt_no': receipt_no,
        'action': action['action'],
        'a': action['a'],
        'b': action['b'],
        'pair': action['pair'],
        'text': action['text'],
        'permit_fingerprint': permit['fingerprint'],
        'ordinal': 1,
    }
    try:
        db.execute('''
            INSERT INTO iso_desk_actions
                (round_id, request_id, receipt_no, action, a, b, receipt_json)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ''', (rid, request_id, receipt_no, action['action'], action['a'], action['b'],
                  json.dumps(receipt, ensure_ascii=False, sort_keys=True)))
    except Exception as error:
        # 并发同请求重投：回读已存原执，按幂等/改报规则处理。
        existing = get_desk_action_row(db, rid)
        if existing is None:
            raise BusinessError(409, '实办登记冲突，请用原请求号复领。') from error
        same_action = (existing['action'] == action['action']
                       and existing['a'] == action['a'] and existing['b'] == action['b'])
        if existing['request_id'] == request_id and same_action:
            return json.loads(existing['receipt_json']), False
        raise BusinessError(409, '同一联练本桌已有实办或同请求号改报，拒绝重复办理。') from error
    return receipt, True


def desk_receipt(db, round_id):
    view = desk_round_view(db, round_id)
    if view['receipt'] is None:
        raise BusinessError(404, f'联练 {round_id} 本桌尚未实办，无原执可领。')
    return view['receipt']


# ---------------------------------------------------------------------------
# 教师台：点收两桌原执
# ---------------------------------------------------------------------------

def receive_receipt(db, round_id, receipt_text):
    rid = validate_round_id(round_id)
    row = get_round_row(db, rid)
    receipt = _load_handoff(receipt_text, RECEIPT_KIND, '实办原执')

    required_fields = ('round_id', 'desk', 'request_id', 'receipt_no', 'action', 'a', 'b',
                       'permit_fingerprint')
    missing = [field for field in required_fields if not isinstance(receipt.get(field), str)
               or not receipt[field].strip()]
    if missing:
        raise BusinessError(422, f'原执材料缺少字段：{"、".join(missing)}。')
    if receipt['desk'] not in DESKS:
        raise BusinessError(422, '原执中的桌位标识只能是 left 或 right。')
    if receipt['action'] not in ('connect', 'disconnect'):
        raise BusinessError(422, '原执动作须为 connect 或 disconnect。')
    if receipt['round_id'] != rid:
        raise BusinessError(409, f'原执属于联练 {receipt["round_id"]}，与本单 {rid} 不符（串单）。')

    desk = receipt['desk']
    plan = parse_json_column(row, 'plan', '发单方案')
    topo_data = parse_json_column(row, f'{desk}_topology', f'{desk}桌原况')
    index = build_index(topo_data['terminals'])
    canonical = parse_action_parts(receipt['action'], receipt['a'], receipt['b'], index,
                                    where='原执动作')
    approved_keys = {action_key(item) for item in plan['menus'][desk]}
    if action_key(canonical) not in approved_keys:
        raise BusinessError(409, '点收材料的动作不在本桌本轮发定名单内（缺件之外的错件/改报）。')
    if receipt.get('permit_fingerprint') != plan['fingerprints'][desk]:
        raise BusinessError(409, '原执与教师台发出的本桌领件指纹不一致，材料可能被改报。')

    existing = get_receipt_row(db, rid, desk)
    if existing is not None:
        old = json.loads(existing['material'])
        same_material = (existing['receipt_no'] == receipt['receipt_no']
                         and existing['request_id'] == receipt['request_id']
                         and existing['action'] == canonical['action']
                         and existing['a'] == canonical['a'] and existing['b'] == canonical['b'])
        if same_material:
            return round_view(db, get_round_row(db, rid)), False
        raise BusinessError(409, f'{desk} 桌该联练已点收另一笔原执；同桌只收一笔，重收不同材料不增记。')

    try:
        db.execute('''
            INSERT INTO iso_receipts
                (round_id, desk, request_id, receipt_no, action, a, b, material)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ''', (rid, desk, receipt['request_id'], receipt['receipt_no'],
                  canonical['action'], canonical['a'], canonical['b'],
                  json.dumps(receipt, ensure_ascii=False, sort_keys=True)))
    except Exception as error:  # 唯一约束冲突等按冲突处理
        raise BusinessError(409, '该原执编号已点收，不能重复登记。') from error
    return round_view(db, get_round_row(db, rid)), True


# ---------------------------------------------------------------------------
# 教师台：登记接头已拔并按两笔实办恢复普通办理
# ---------------------------------------------------------------------------

def complete_round(db, round_id, unplugged):
    rid = validate_round_id(round_id)
    row = get_round_row(db, rid)
    if unplugged not in ('0', '1'):
        raise BusinessError(422, 'unplugged 只接受 1（已拔）或 0（未拔）。')
    if row['status'] == 'completed':
        if unplugged == '1':
            return round_view(db, get_round_row(db, rid)), False
        raise BusinessError(409, f'联练 {rid} 已交班完成。')

    receipt_rows = list_receipt_rows(db, rid)
    missing = [desk for desk in DESKS if desk not in receipt_rows]
    if missing:
        labels = '、'.join('左桌' if desk == 'left' else '右桌' for desk in missing)
        raise BusinessError(409, f'尚缺{labels}原执点收（缺件），两块实板继续持板。')

    for desk in DESKS:
        material = json.loads(receipt_rows[desk]['material'])
        plan = parse_json_column(row, 'plan', '发单方案')
        if material.get('permit_fingerprint') != plan['fingerprints'][desk]:
            raise BusinessError(409, f'{"左桌" if desk == "left" else "右桌"}原执与领件指纹不符（错件）。')

    if unplugged != '1':
        raise BusinessError(409, '固定跨板接头尚未登记为已拔（未拔接头），不能交班；两板继续持板。')

    db.execute("UPDATE iso_rounds SET status='completed', unplugged=1, "
               "completed_at=datetime('now') WHERE id=? AND status='issued'", (row['id'],))

    # 按两笔实办把动作落到教师台真实板况（持板守卫此刻已随状态解除）。
    for desk in DESKS:
        rrow = receipt_rows[desk]
        material = json.loads(rrow['material'])
        board_id = row[DESK_BOARD_COLUMN[desk]]
        apply_wire_event(db, board_id, material['action'], (material['a'], material['b']))

    return round_view(db, get_round_row(db, rid)), True


def boards_overview(db):
    """接线页选板用：已装实板及其原况、占用与联练持板状态。"""
    result = []
    for binding in list_board_bindings(db):
        board_id = binding['board_id']
        result.append({'binding': binding,
                       'edges': get_actual_edges(db, board_id),
                       'occupant': get_board_occupant(db, board_id),
                       'held_by': isolation_hold_round(db, board_id)})
    return result
