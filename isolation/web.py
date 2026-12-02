"""双板隔离联练的网页与 JSON 办理层。

路由由 board.web 分发到这里；JSON 协商与 303 跳转仍由 board.web 统一处理，
本层只返回 :class:`board.presentation.Page`。
"""
import json

from board.presentation import (Page, check_fields, field, form, h, link,
                                pair_text, table)
from catalog.terminals import BusinessError
from isolation import flow
from isolation.safety import DESK_LABEL, RULE_TEXT


# ---------------------------------------------------------------------------
# 小部件
# ---------------------------------------------------------------------------

def json_text(obj):
    return json.dumps(obj, ensure_ascii=False, indent=2)


def raw_json_box(obj, *, name=None, rows=16, readonly=True, hint=''):
    attrs = f' name="{h(name)}"' if name else ''
    ro = ' readonly' if readonly else ''
    hint_html = f'<p class="muted">{h(hint)}</p>' if hint else ''
    return (f'{hint_html}<textarea class="json-box"{attrs} rows="{rows}"{ro} '
            f'spellcheck="false" aria-label="JSON 交接原文">{h(json_text(obj))}</textarea>')


def raw_text_box(text, *, name, rows=14, required=True, placeholder=''):
    needed = ' required' if required else ''
    return (f'<textarea class="json-box" name="{h(name)}" rows="{rows}"{needed} '
            f'spellcheck="false" placeholder="{h(placeholder)}">{h(text or "")}</textarea>')


def badge(text, kind=''):
    return f'<span class="badge {h(kind)}">{h(text)}</span>'


def action_cell(item):
    return h(item.get('text') or f"{item.get('action')} {item.get('a')} {item.get('b')}")


def _board_option_select(name, boards, values):
    options = ['<option value="">请选择两块中的一块</option>']
    current = (values or {}).get(name, '')
    for item in boards:
        binding = item['binding']
        bid = binding['board_id']
        notes = []
        if item['occupant']:
            notes.append(f"测项 {item['occupant']} 独占")
        if item['held_by']:
            notes.append(f"联练 {item['held_by']} 持板")
        edges = '、'.join(pair_text(edge['pair']) for edge in item['edges']) or '空板'
        label = f"{bid} · 台位 {binding['bench_id']} · {binding['model']}/{binding['revision']} · 原接 {edges}"
        if notes:
            label += ' · 不可选：' + '，'.join(notes)
        disabled = ' disabled' if (item['occupant'] or item['held_by']) else ''
        selected = ' selected' if current == bid else ''
        options.append(f'<option value="{h(bid)}"{disabled}{selected}>{h(label)}</option>')
    return f'<label>{("左桌实板" if name == "left_board" else "右桌实板")}<select name="{h(name)}" required>{"".join(options)}</select></label>'


def _decision_table(decisions):
    rows = []
    for decision in decisions:
        kind = '必留' if decision['kind'] == 'required' else '备选'
        if decision['approved'] is True:
            verdict = badge('获准', 'ok')
        elif decision['approved'] is False:
            verdict = badge('排除', 'no')
        else:
            verdict = badge('待定', '')
        reason = decision.get('reason') or ('必留锚点，随单保留' if decision['kind'] == 'required' else '')
        conflicts = decision.get('conflicts_with') or []
        if conflicts:
            reason += '；冲突对桌动作：' + '、'.join(f"{DESK_LABEL[c['desk']]} {c['text']}" for c in conflicts)
        rows.append((h(kind), action_cell(decision), h(decision['text']), verdict, h(reason)))
    return table(('类别', '填报动作', '规范单步', '结论', '分配/排除原因'), rows)


def _safety_block(safety):
    base = safety['baseline']
    base_verdict = badge('断开' if base['safe'] else '接通', 'ok' if base['safe'] else 'no')
    body = f'<p>原板况（含固定跨板接头）保护端子：{base_verdict}'
    if base.get('path_text'):
        body += f" 通路：{h(base['path_text'])}"
    body += '</p>'
    single_rows = [(h(DESK_LABEL[s['desk']]), action_cell(s),
                    badge('断开' if s['safe'] else '接通', 'ok' if s['safe'] else 'no'),
                    h(s.get('path_text') or '无路径')) for s in safety['singles']]
    body += '<h3>只做一桌（逐项核验）</h3>' + table(('桌', '该桌单步', '保护对', '回路'), single_rows)
    combo_rows = [(h(c['left']), h(c['right']),
                   badge('断开' if c['safe'] else '接通', 'ok' if c['safe'] else 'no'),
                   h(c.get('path_text') or '无路径')) for c in safety['combinations']]
    body += (f'<h3>两桌各选一项（共 {safety["combinations_checked"]} 对组合）</h3>'
             + table(('左桌动作', '右桌动作', '保护对', '回路'), combo_rows))
    return body


# ---------------------------------------------------------------------------
# 教师台首页（开单 + 查单）
# ---------------------------------------------------------------------------

def render_teacher_home(data, values=None):
    values = values or {}
    boards = data['boards']
    rounds = data['rounds']
    available = [item for item in boards if not item['occupant'] and not item['held_by']]
    body = (
        '<section><h2>开双板隔离联练单</h2>'
        '<p>选择两块空闲实板、一个固定跨板接头和一对分属两板的保护端子；为每桌报一项'
        '<strong>必留</strong>与若干<strong>备选</strong>单步接拆。系统沿用各板型端子与许可边'
        '资格，并按下方分配规则给出发定名单与逐项排除原因。</p>'
        f'<details><summary>分配规则与安全口径</summary><p>{h(RULE_TEXT)}</p>'
        '<p>安全核验覆盖：原板况、只做一桌（名单内任一项）、两桌各选一项的任意获准组合；'
        '板号是端子身份的一部分，边按无向处理。无解返回 409 且不占用实板。</p></details>'
    )
    if len(available) < 2:
        body += '<p class="error">当前可用于联练的空闲实板不足两块；请先在接线台装板并确保板未被测项或其他联练持有。</p>'
    controls = (
        _board_option_select('left_board', boards, values)
        + _board_option_select('right_board', boards, values)
        + field('jumper', '固定跨板接头（左板端子 右板端子）', values.get('jumper', ''),
                placeholder='C A')
        + field('protected', '保护端子对（左板端子 右板端子）', values.get('protected', ''),
                placeholder='A B')
        + field('left_required', '左桌必留单步（connect/disconnect 端子 端子）',
                values.get('left_required', ''), placeholder='disconnect A B')
        + field('right_required', '右桌必留单步', values.get('right_required', ''),
                placeholder='connect C D')
        + field('left_options', '左桌备选（每行一个单步，可空）', values.get('left_options', ''),
                required=False, multiline=True)
        + field('right_options', '右桌备选（每行一个单步，可空）', values.get('right_options', ''),
                required=False, multiline=True)
    )
    body += form('/isolation', controls, '核对并发单') + '</section>'
    rows = []
    for item in rounds:
        status = badge('办理中·中央持板' if item['status'] == 'issued' else '已交班',
                       'ok' if item['status'] == 'completed' else 'warn')
        recv = '左' + ('已收' if item['received']['left'] else '待收') + '／右' + (
            '已收' if item['received']['right'] else '待收')
        rows.append((link(f"/isolation/{item['round_id']}", item['round_id']), status,
                     h(f"{item['left_board']} ↔ {item['right_board']}"), h(recv),
                     h(item['created_at'] or '')))
    body += ('<section><h2>联练单</h2>'
             + table(('联练号', '状态', '实板', '两桌点收', '发单时间'), rows,
                     empty='尚未发出联练单。') + '</section>')
    return Page('双板隔离联练（教师台）', body, data)


# ---------------------------------------------------------------------------
# 教师台联练详情（名单 / 领件 / 待收 / 实收 / 交班）
# ---------------------------------------------------------------------------

def _teacher_round_body(db, view, values=None):
    values = values or {}
    rid = view['round_id']
    status = badge('办理中 · 两板中央持板' if view['status'] == 'issued' else '已交班 · 普通办理恢复',
                   'ok' if view['status'] == 'completed' else 'warn')
    lj, rj = view['jumper']['pair']
    lp, rp = view['protected']['pair']
    body = f'<p>{link("/isolation", "返回联练列表")} · 联练号 <strong>{h(rid)}</strong> {status}</p>'
    body += table(('项目', '左桌（先）', '右桌（后）'), (
        ('实板', h(f"{view['left_board']} · {view['boards']['left']['model']}/{view['boards']['left']['revision']}"),
         h(f"{view['right_board']} · {view['boards']['right']['model']}/{view['boards']['right']['revision']}")),
        ('原板况实接', h('、'.join(pair_text(p) for p in view['boards']['left']['actual_edges']) or '空板'),
         h('、'.join(pair_text(p) for p in view['boards']['right']['actual_edges']) or '空板')),
        ('固定跨板接头', h(f"{view['left_board']}.{lj}"), h(f"{view['right_board']}.{rj}")),
        ('保护端子对', h(f"{view['left_board']}.{lp}"), h(f"{view['right_board']}.{rp}")),
    ))
    body += f'<section><h2>采用的分配规则</h2><p>{h(view["allocation_rule"])}</p>'
    body += f'<p>名单极大性复核：{badge("通过：被排除备选均不可再安全增补", "ok" if view["maximal"] else "no")}</p></section>'

    body += '<section><h2>发定名单与逐项结论</h2>'
    for desk in ('left', 'right'):
        body += f'<h3>{DESK_LABEL[desk]}（{h(view[f"{desk}_board"])}）</h3>'
        body += _decision_table(view['decisions'][desk])
    body += '<h3>隔离安全核验</h3>' + _safety_block(view['safety']) + '</section>'

    body += '<section><h2>桌端领件（手工转交）</h2>'
    body += '<p>分别打开或复制下列完整 JSON 领件，粘贴到对应桌端网页的“载入本桌领件”框。</p>'
    for desk in ('left', 'right'):
        permit = flow.permit_object(db, rid, desk)
        body += f'<h3>{DESK_LABEL[desk]}领件 · {h(view[f"{desk}_board"])}</h3>'
        body += (f'<p>{link(f"/isolation/{rid}/permit/{desk}", f"JSON 读回 {DESK_LABEL[desk]} 领件")}</p>')
        body += raw_json_box(permit, rows=12, hint='原文可全选复制；桌端库重开后按联练号仍可查。')
    body += '</section>'

    body += '<section><h2>两桌原执点收（待收 / 实收）</h2>'
    for desk in ('left', 'right'):
        rec = view['receipts'][desk]
        body += f'<h3>{DESK_LABEL[desk]} · {h(view[f"{desk}_board"])}</h3>'
        if rec['state'] == 'received':
            r = rec['receipt']
            body += (f'<p>{badge("已点收", "ok")} 原执号 {h(rec["receipt_no"])} · 请求号 {h(rec["request_id"])}'
                     f' · 实办 {h(r["text"])} · 点收时间 {h(rec["received_at"] or "")}</p>')
            body += raw_json_box(r, rows=10)
        else:
            body += f'<p>{badge("待收", "warn")} 尚未收到{DESK_LABEL[desk]}实办原执。</p>'
        body += form(f'/isolation/{rid}/receive',
                     raw_text_box('receipt', name='receipt', rows=8,
                                  placeholder=f'粘贴{DESK_LABEL[desk]}网页“复领原执”取得的完整 JSON'),
                     f'点收{DESK_LABEL[desk]}原执（同件重收不增记）')
    body += '</section>'

    if view['status'] == 'issued':
        body += '<section><h2>交班登记</h2>'
        body += ('<p>须两桌原执齐备且助教当面确认固定跨板接头已拔，才能按两笔实办恢复普通办理；'
                 '缺件、错件或未拔接头均返回 409 并继续持两板。</p>')
        controls = ('<label>接头拔下登记<select name="unplugged">'
                    '<option value="0" selected>0 · 尚未拔下</option>'
                    '<option value="1">1 · 已拔（助教当面告知）</option></select></label>')
        body += form(f'/isolation/{rid}/complete', controls, '登记并交班')
        body += '</section>'
    else:
        handover = view['handover']
        body += '<section><h2>交班结果</h2>'
        actual_rows = []
        for desk in ('left', 'right'):
            item = handover['actual'][desk]
            actual_rows.append((h(DESK_LABEL[desk]), h(view[f'{desk}_board']),
                               action_cell(item['action']), h(item['receipt_no']),
                               h(item['request_id'])))
        body += table(('桌', '实板', '两笔实办', '原执号', '请求号'), actual_rows)
        edge_rows = []
        for board_id, edges in handover['board_edges'].items():
            edge_rows.append((h(board_id), h('、'.join(pair_text(e['pair']) for e in edges) or '空板'),
                              link(f'/boards/{board_id}', '普通板页'),
                              link(f'/boards/{board_id}/measure', '验通')))
        body += table(('实板', '交班后普通板况', '办理'), edge_rows)
        after = handover['protected_after']
        body += (f'<p>拔接头并落两笔实办后，保护端子对：{badge("保持断开", "ok")}'
                 + (f"（{h(after.get('path_text') or '无路径')}）" if after.get('connected') else '（图中无路径）')
                 + f' · 交班时间 {h(handover.get("completed_at") or "")}</p>')
        body += f'<p>{link("/handover", "班末交接（普通签件）")} · {link("/boards", "接线台")}</p></section>'
    return body


def render_teacher_round(db, view, values=None):
    body = _teacher_round_body(db, view, values)
    return Page(f'联练 {view["round_id"]}', body, view)


def render_permit_page(permit):
    desk_label = DESK_LABEL.get(permit['desk'], permit['desk'])
    body = (f'<p>{link("/isolation", "返回联练列表")}</p>'
            f'<p>联练 {h(permit["round_id"])} · {desk_label}领件 · 实板 {h(permit["board_id"])} '
            f'· 指纹 {h(permit["fingerprint"])}</p>'
            f'<p class="muted">把下面完整 JSON 原文粘贴到{desk_label}桌端的载件表单；'
            '重复载入同一领件会保留已办原执。</p>'
            + raw_json_box(permit, rows=20, readonly=True))
    return Page(f'领件 {permit["round_id"]} {permit["desk"]}', body, permit)


def render_receipt_page(receipt):
    body = (f'<p>联练 {h(receipt["round_id"])} · {DESK_LABEL.get(receipt["desk"], receipt["desk"])} '
            f'实办原执 {h(receipt["receipt_no"])} · 请求号 {h(receipt["request_id"])}</p>'
            f'<p>实办 {h(receipt["text"])}；重开桌端后可用同一请求号、同一动作复领。</p>'
            + raw_json_box(receipt, rows=16, readonly=True))
    return Page(f'原执 {receipt["receipt_no"]}', body, receipt)


# ---------------------------------------------------------------------------
# 桌端首页（载件 + 本桌联练）
# ---------------------------------------------------------------------------

def render_desk_home(data, values=None):
    values = values or {}
    role = data.get('desk')
    role_text = {'left': '左桌端（固定 --desk left）', 'right': '右桌端（固定 --desk right）'}.get(
        role, '桌端库（未用 --desk 固定桌位）')
    body = (f'<section><h2>桌端载件与办理 · {h(role_text)}</h2>'
            '<p>从教师台联练页取得本桌领件 JSON 原文，粘贴到下方载入。领件只指定本桌桌位、'
            '实板与联练；载妥后即使教师台和另一桌停机，也可按请求号实办一项获准动作并领取原执。</p>'
            + form('/isolation/import', raw_text_box('permit', name='permit', rows=10,
                                                       placeholder='粘贴教师台 /isolation/<round_id>/permit/<desk> 的完整 JSON'),
                   '载入本桌领件') + '</section>')
    rows = []
    for item in data['permits']:
        if item['has_action']:
            done = badge(f"已实办 {item['action']['text']}", 'ok')
        else:
            done = badge('未实办', 'warn')
        rows.append((link(f"/isolation/{item['round_id']}", item['round_id']),
                     h(DESK_LABEL.get(item['desk'], item['desk'])), h(item['board_id']), done,
                     h(item['created_at'] or '')))
    body += '<section><h2>本桌库已载联练</h2>' + table(('联练号', '桌位', '实板', '实办状态', '载入时间'), rows,
                                                        empty='本桌库尚未载入任何领件。') + '</section>'
    return Page('双板隔离 · 桌端', body, data)


def render_desk_round(view, values=None):
    values = values or {}
    permit = view['permit']
    rid = view['round_id']
    desk = permit['desk']
    board = permit['board']
    body = f'<p>{link("/isolation", "返回桌端首页")} · 联练 <strong>{h(rid)}</strong> · {DESK_LABEL[desk]} · 实板 {h(permit["board_id"])}</p>'
    body += table(('项目', '内容'), (
        ('板型修订', h(f"{board['model']}/{board['revision']}")),
        ('冻结原况实接', h('、'.join(pair_text(p) for p in board['actual_edges']) or '空板')),
        ('固定跨板接头', h(' '.join(permit['jumper_pair']))),
        ('保护端子对', h(' '.join(permit['protected_pair']))),
        ('名单指纹', h(permit['fingerprint'])),
    ))
    approved_rows = []
    executed_key = None
    if view['action']:
        executed_key = (view['action']['action'], view['action']['a'], view['action']['b'])
    for item in permit['approved_actions']:
        key = (item['action'], item['a'], item['b'])
        mark = badge('已实办' if key == executed_key else '获准可办',
                     'ok' if key == executed_key else '')
        approved_rows.append((action_cell(item), h(item['text']), mark))
    body += '<h2>本桌获准动作（每轮只实办一项）</h2>'
    body += table(('单步动作', '规范写法', '状态'), approved_rows)
    excluded = [d for d in permit.get('options', []) if not d.get('approved')]
    if excluded:
        body += '<h2>本桌被排除备选（办理会返回 409）</h2>'
        body += _decision_table(excluded)

    if view['action'] is None:
        controls = (field('request_id', '请求号（同号同动作可复领）', values.get('request_id', ''),
                          placeholder='例如 L-REQ-1')
                    + '<label>单步动作<select name="action">'
                    + ''.join(f'<option value="{h(v)}"{" selected" if values.get("action") == v else ""}>{h(v)}</option>'
                              for v in ('connect', 'disconnect')) + '</select></label>'
                    + field('a', '端子一', values.get('a', ''))
                    + field('b', '端子二', values.get('b', '')))
        body += form(f'/isolation/{rid}/act', controls, '实办一项并领原执')
        body += '<p class="muted">板号以本桌领件为准，无需填写；动作必须与获准名单中的规范单步一致。</p>'
    else:
        receipt = view['receipt']
        body += '<section><h2>实办原执</h2>'
        body += (f'<p>{badge("已实办", "ok")} 原执号 {h(receipt["receipt_no"])} · 请求号 {h(receipt["request_id"])}'
                 f' · 动作 {h(receipt["text"])}</p>')
        body += f'<p>{link(f"/isolation/{rid}/receipt", "JSON 复领完整原执")}（重开桌端后用原请求号、原动作重投亦可复领）</p>'
        body += raw_json_box(receipt, rows=16)
    return Page(f'桌端联练 {rid}', body, view)


# ---------------------------------------------------------------------------
# 分发
# ---------------------------------------------------------------------------

def handle_get(db, route, query, *, desk):
    if route == ('isolation',):
        if desk in ('left', 'right'):
            data = flow.desk_home_view(db, desk)
            return render_desk_home(data)
        data = {'boards': flow.boards_overview(db), 'rounds': flow.list_round_summaries(db),
                'rule': RULE_TEXT}
        return render_teacher_home(data)
    if len(route) == 2 and route[0] == 'isolation':
        rid = route[1]
        if desk in ('left', 'right'):
            return render_desk_round(flow.desk_round_view(db, rid))
        row = flow.get_round_row(db, rid)
        return render_teacher_round(db, flow.round_view(db, row))
    if len(route) == 4 and route[0] == 'isolation' and route[2] == 'permit':
        rid, desk_name = route[1], route[3]
        permit = flow.permit_object(db, rid, desk_name)
        return render_permit_page(permit)
    if len(route) == 3 and route[0] == 'isolation' and route[2] == 'receipt':
        receipt = flow.desk_receipt(db, route[1])
        return render_receipt_page(receipt)
    return None


def handle_post(db, route, values, *, desk):
    if route == ('isolation',):
        check_fields(values,
                     ('left_board', 'right_board', 'jumper', 'protected',
                      'left_required', 'right_required'),
                     ('left_options', 'right_options'))
        view = flow.create_round(db, values)
        body = _teacher_round_body(db, view, values)
        return Page('联练单已发', body, view, 201, f"/isolation/{view['round_id']}")
    if route == ('isolation', 'import'):
        check_fields(values, ('permit',))
        view, created = flow.import_permit(db, values.get('permit', ''), desk)
        page = render_desk_round(view, values={})
        page.status = 201 if created else 200
        page.location = f"/isolation/{view['round_id']}"
        return page
    if len(route) == 3 and route[0] == 'isolation' and route[2] == 'act':
        check_fields(values, ('request_id', 'action', 'a', 'b'))
        receipt, created = flow.desk_act(db, route[1], values, desk)
        return Page('已实办并领原执', '', receipt, 201 if created else 200,
                    f"/isolation/{route[1]}")
    if len(route) == 3 and route[0] == 'isolation' and route[2] == 'receive':
        check_fields(values, ('receipt',))
        view, created = flow.receive_receipt(db, route[1], values.get('receipt', ''))
        return Page('原执已点收', _teacher_round_body(db, view), view,
                    201 if created else 200, f"/isolation/{route[1]}")
    if len(route) == 3 and route[0] == 'isolation' and route[2] == 'complete':
        check_fields(values, ('unplugged',))
        view, _created = flow.complete_round(db, route[1], values.get('unplugged', ''))
        return Page('联练交班结果', _teacher_round_body(db, view), view, 200,
                    f"/isolation/{route[1]}")
    return None


def handle_recover(db, route, values, *, desk):
    try:
        if route == ('isolation',):
            data = {'boards': flow.boards_overview(db), 'rounds': flow.list_round_summaries(db),
                    'rule': RULE_TEXT}
            return render_teacher_home(data, values=values)
        if route == ('isolation', 'import'):
            data = flow.desk_home_view(db, desk if desk in ('left', 'right') else None)
            return render_desk_home(data, values=values)
        if len(route) == 2 and route[0] == 'isolation':
            rid = route[1]
            if desk in ('left', 'right'):
                return render_desk_round(flow.desk_round_view(db, rid), values=values)
            row = flow.get_round_row(db, rid)
            return render_teacher_round(db, flow.round_view(db, row), values=values)
        if len(route) == 3 and route[0] == 'isolation' and route[2] in ('act', 'receive', 'complete'):
            rid = route[1]
            if route[2] == 'act' and desk in ('left', 'right'):
                return render_desk_round(flow.desk_round_view(db, rid), values=values)
            row = flow.get_round_row(db, rid)
            return render_teacher_round(db, flow.round_view(db, row), values=values)
    except BusinessError:
        return None
    return None
