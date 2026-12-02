import re

from board.presentation import (Page, check_fields, continuity, field, form, h, link, pair_text,
                                pairs_from_text, pairs_to_text, select, table)
from catalog.benches import list_usable_revisions
from catalog.forms import revision_choices, revision_url, split_board_type
from catalog.terminals import BusinessError
from lesson.circuit_preview import preview_instruction
from lesson.drafts import get_draft, save_draft
from lesson.issue import get_instruction, issue_instruction, list_instructions


def _preview_table(expectations):
    return table(('测点', '计划通断'), ((h(pair_text(item['pair'])), h(continuity(item['continuity'])))
                                       for item in expectations))


def _draft_fields(revisions, values):
    return (select('board_type', '板型修订', revision_choices(revisions), values.get('board_type', ''))
            + field('class_name', '班次', values.get('class_name', ''))
            + field('plan_edges', '计划边（每行两个端子）', values.get('plan_edges', ''),
                    required=False, multiline=True)
            + field('measurement_pairs', '测点（每行两个端子）', values.get('measurement_pairs', ''), multiline=True))


def render_instruction_page(db, *, instruction_id=None, draft_id=None, values=None):
    if instruction_id is not None:
        instruction = get_instruction(db, instruction_id)
        edges = '、'.join(pair_text(pair) for pair in instruction['plan_edges']) or '无'
        body = (f"<p>班次 {h(instruction['class_name'])} · 板型 "
                f"{link(revision_url(instruction), instruction['model'] + '/' + instruction['revision'])}</p>"
                f'<p>计划边 {h(edges)}</p>' + _preview_table(instruction['expectations'])
                + f"<p>{link('/boards', '到接线台装板')}</p>")
        return Page(f'施工单 {instruction_id}', body, instruction)
    revisions = list_usable_revisions(db)
    frozen = list_instructions(db)
    data = {'instructions': frozen, 'revisions': revisions}
    body = '<section><h2>施工草单</h2>'
    current = {}
    if draft_id is not None:
        draft = get_draft(db, draft_id)
        expectations = preview_instruction(draft)
        data.update(draft, expectations=expectations)
        current.update(board_type=f"{draft['model']}/{draft['revision']}", class_name=draft['class_name'],
                       plan_edges=pairs_to_text(draft['plan_edges']),
                       measurement_pairs=pairs_to_text(draft['measurement_pairs']))
    current.update(values or {})
    if revisions:
        hidden = {'draft_id': draft_id} if draft_id else None
        body += form('/drafts/preview', _draft_fields(revisions, current), '保存并预览', hidden)
    else:
        body += f"<p>请先{link('/catalog', '登记板型修订')}。</p>"
    if draft_id is not None:
        body += '<h2>已保存的预览</h2>' + _preview_table(data['expectations'])
        body += form('/instructions/issue', '', '确认签发', {'draft_id': draft_id, 'edition': data['edition']})
    body += '</section><section><h2>已签施工单</h2>'
    body += table(('施工单', '班次'), ((link(f"/instructions/{item['instruction_id']}", item['instruction_id']),
                                      h(item['class_name'])) for item in frozen))
    return Page('备课与施工单', body + '</section>', data)


def handle_preview(db, values):
    check_fields(values, ('board_type', 'class_name', 'plan_edges', 'measurement_pairs'), ('draft_id',))
    model, revision = split_board_type(values['board_type'])
    draft = save_draft(db, model, revision, values['class_name'], pairs_from_text(values['plan_edges']),
                       pairs_from_text(values['measurement_pairs']), draft_id=values.get('draft_id') or None)
    data = {**draft, 'expectations': preview_instruction(draft)}
    return Page('草单已保存', '', data, 200, f"/drafts/{draft['draft_id']}")


def handle_instruction_issue(db, values):
    check_fields(values, ('draft_id', 'edition'))
    if re.fullmatch(r'[1-9][0-9]{0,18}', values['edition']) is None:
        raise BusinessError(422, '请从已保存的草单预览确认签发。')
    instruction = issue_instruction(db, values['draft_id'], int(values['edition']))
    return Page('施工单已签发', '', instruction, 201, f"/instructions/{instruction['instruction_id']}")
