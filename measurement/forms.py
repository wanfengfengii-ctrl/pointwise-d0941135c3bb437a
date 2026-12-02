from board.loading import get_board_binding
from board.occupancy import get_board_occupant
from board.presentation import Page, check_fields, continuity, form, h, link, pair_text, select, table
from catalog.terminals import BusinessError
from measurement.attempts import finish_attempt, get_attempt, start_attempt
from measurement.pairs import list_measurement_pairs

_OUTCOMES = {'active': '在测', 'matched': '合格', 'mismatch': '读值不符'}


def render_measurement_page(db, board_id, *, values=None):
    binding = get_board_binding(db, board_id)
    pairs = list_measurement_pairs(db, board_id)
    occupant = get_board_occupant(db, board_id)
    body = f"<p>{link(f'/boards/{board_id}', '返回实板')} · {h(binding['class_name'])}</p>"
    if occupant:
        body += f"<p>正在办理 {link(f'/attempts/{occupant}', occupant)}，收测后可开下一项。</p>"
    else:
        options = [(' '.join(pair), pair_text(pair)) for pair in pairs]
        controls = select('pair', '施工单测点', options, (values or {}).get('pair', ''))
        body += form(f'/boards/{board_id}/measure', controls, '独占开测')
    return Page(f'实板 {board_id} 验通', body, {'binding': binding, 'pairs': pairs, 'occupant': occupant})


def render_opening_edges(edges):
    return table(('跳线', '接入原号'), ((h(pair_text(item['pair'])), link(f"/wire/{item['receipt']}", item['receipt']))
                                        for item in edges), empty='开测时无普通实接。')


def render_attempt(db, number):
    attempt = get_attempt(db, number)
    board_id = attempt['board_id']
    body = (f"<p>{link(f'/boards/{board_id}/measure', '返回实板验通')} · 测点 {h(pair_text(attempt['pair']))}</p>"
            f"<dl><dt>开测预期</dt><dd>{h(continuity(attempt['expected']))}</dd>"
            f"<dt>正式读值</dt><dd>{h(continuity(attempt['reading']))}</dd>"
            f"<dt>测项状态</dt><dd>{h(_OUTCOMES[attempt['outcome']])}</dd></dl>")
    body += '<h2>开测实接</h2>' + render_opening_edges(attempt['opening_edges'])
    if attempt['outcome'] == 'active':
        controls = select('reading', '实际读值', [('1', '导通'), ('0', '断开')])
        body += form(f'/attempts/{number}/finish', controls, '登记读值并收测')
    if attempt['outcome'] == 'matched':
        body += form(f'/attempts/{number}/sign', '', '签出')
    return Page(f'测项 {number}', body, attempt)


def handle_attempt_open(db, board_id, values):
    check_fields(values, ('pair',))
    attempt = start_attempt(db, board_id, values['pair'].split())
    return Page('已开测', '', attempt, 201, f"/attempts/{attempt['number']}")


def handle_attempt_finish(db, number, values):
    check_fields(values, ('reading',))
    if values['reading'] not in ('0', '1'):
        raise BusinessError(422, '请明确选择导通或断开。')
    attempt = finish_attempt(db, number, int(values['reading']))
    return Page('已收测', '', attempt, 200, f'/attempts/{number}')
