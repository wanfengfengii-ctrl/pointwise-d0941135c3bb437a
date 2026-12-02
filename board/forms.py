from board.loading import get_board_binding, list_board_bindings, load_board
from board.occupancy import get_board_occupant
from board.presentation import Page, check_fields, field, form, h, link, pair_text, select, table
from board.receipts import get_wire_receipt, list_board_wire_receipts
from board.wiring import apply_wire_event, get_actual_edges
from catalog.benches import list_benches
from lesson.issue import list_instructions

_ACTIONS = {'connect': '接入', 'disconnect': '拆除'}


def _render_benches(db, values):
    benches = list_benches(db)
    boards = list_board_bindings(db)
    instructions = list_instructions(db)
    by_bench = {item['bench_id']: item['board_id'] for item in boards}
    cells = []
    for bench in benches:
        bench_id = bench['bench_id']
        board_id = by_bench.get(bench_id)
        relevant = link(f'/boards/{board_id}', board_id) if board_id else '空闲'
        cells.append((h(bench_id), h(f"{bench['model']}/{bench['revision']}"), relevant))
    body = table(('台位', '适配修订', '实板'), cells)
    if benches and instructions:
        choices = [(item['instruction_id'], f"{item['instruction_id']} · {item['class_name']} · "
                    f"{item['model']}/{item['revision']}") for item in instructions]
        controls = (select('bench_id', '台位', [(b['bench_id'], b['bench_id']) for b in benches], values.get('bench_id', ''))
                    + field('board_id', '空板号', values.get('board_id', ''))
                    + select('instruction_id', '冻结施工单', choices, values.get('instruction_id', '')))
        body += '<h2>装板</h2>' + form('/boards/load', controls, '确认装板')
    else:
        body += '<p>装板需要已登记台位和已签施工单。</p>'
    return Page('接线台', body, {'benches': benches, 'boards': boards, 'instructions': instructions})


def _board_view(db, board_id):
    return {'binding': get_board_binding(db, board_id), 'occupant': get_board_occupant(db, board_id),
            'actual_edges': get_actual_edges(db, board_id), 'receipts': list_board_wire_receipts(db, board_id)}


def render_board_page(db, board_id=None, *, values=None):
    values = values or {}
    if board_id is None:
        return _render_benches(db, values)
    data = _board_view(db, board_id)
    binding, occupant = data['binding'], data['occupant']
    instruction_id = binding['instruction_id']
    body = (f"<p>台位 {h(binding['bench_id'])} · {link(f'/instructions/{instruction_id}', instruction_id)}"
            f" · {link(f'/boards/{board_id}/measure', '进入验通')}</p>")
    body += f"<p>当前占用 {link(f'/attempts/{occupant}', occupant) if occupant else '空闲'}</p>"
    body += '<h2>普通实接</h2>'
    body += table(('跳线', '接入原号'), ((h(pair_text(item['pair'])), link(f"/wire/{item['receipt']}", item['receipt']))
                                         for item in data['actual_edges']), empty='当前无普通实接。')
    controls = (select('action', '实际动作', list(_ACTIONS.items()), values.get('action', ''))
                + field('a', '端子一', values.get('a', '')) + field('b', '端子二', values.get('b', '')))
    body += form(f'/boards/{board_id}/wire', controls, '登记接拆')
    body += '<h2>接拆原据</h2>'
    body += table(('板内顺序', '原号', '动作', '跳线'), (
        (h(item['ordinal']), f'<span id="{h(item["receipt"])}">'
         + link(f"/wire/{item['receipt']}", item['receipt']) + '</span>',
         h(_ACTIONS[item['action']]), h(pair_text(item['pair']))) for item in data['receipts']))
    return Page(f'实板 {board_id}', body, data)


def handle_load(db, values):
    check_fields(values, ('bench_id', 'board_id', 'instruction_id'))
    binding = load_board(db, values['bench_id'], values['board_id'], values['instruction_id'])
    board_id = binding['board_id']
    return Page('已装板', '', _board_view(db, board_id), 201, f'/boards/{board_id}')


def handle_wire_event(db, board_id, values):
    check_fields(values, ('action', 'a', 'b'))
    receipt = apply_wire_event(db, board_id, values['action'], (values['a'], values['b']))
    data = _board_view(db, board_id)
    data['receipt'] = receipt
    return Page('已登记接拆', '', data, 201, f"/boards/{board_id}#{receipt['receipt']}")


def render_wire_receipt(db, receipt_id):
    item = get_wire_receipt(db, receipt_id)
    board_id = item['board_id']
    body = (f"<p>{h(_ACTIONS[item['action']])} {h(pair_text(item['pair']))} · 板内第 {h(item['ordinal'])} 笔</p>"
            f"<p>实板 {link(f'/boards/{board_id}', board_id)}</p>")
    return Page(f'接拆原据 {receipt_id}', body, item)
