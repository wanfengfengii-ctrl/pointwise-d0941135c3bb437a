from urllib.parse import urlencode

from board.presentation import Page, check_fields, continuity, field, h, link, pair_text, table
from catalog.forms import revision_url
from lesson.issue import list_instructions
from measurement.forms import render_opening_edges
from signoff.class_summary import build_class_summary
from signoff.history import get_certificate
from signoff.issue import issue_certificate


def handle_certificate_issue(db, attempt_id, values):
    check_fields(values, ())
    receipt, created = issue_certificate(db, attempt_id)
    return Page('签件', '', receipt, 201 if created else 200, f"/certificates/{receipt['number']}")


def render_certificate(db, number):
    data = get_certificate(db, number)
    attempt, instruction, revision = data['attempt'], data['instruction'], data['revision']
    instruction_id, attempt_id = instruction['instruction_id'], attempt['number']
    handover = '/handover?' + urlencode({'class_name': instruction['class_name']})
    revision_label = f"{revision['model']}/{revision['revision']}"
    body = (f"<p>{link(handover, instruction['class_name'])} · 实板 {h(attempt['board_id'])}"
            f" · 测点 {h(pair_text(attempt['pair']))}</p>"
            f"<dl><dt>开测预期</dt><dd>{h(continuity(attempt['expected']))}</dd>"
            f"<dt>正式读值</dt><dd>{h(continuity(attempt['reading']))}</dd>"
            f"<dt>测项</dt><dd>{link(f'/attempts/{attempt_id}', attempt_id)}</dd>"
            f"<dt>施工单</dt><dd>{link(f'/instructions/{instruction_id}', instruction_id)}</dd>"
            f"<dt>板型修订</dt><dd>{link(revision_url(revision), revision_label)}</dd></dl>")
    body += '<h2>开测实接</h2>' + render_opening_edges(attempt['opening_edges'])
    return Page(f'签件 {number}', body, data)


def render_class_handover(db, class_name=''):
    class_name = class_name.strip()
    classes = sorted({item['class_name'] for item in list_instructions(db)})
    summary = build_class_summary(db, class_name) if class_name else []
    body = ('<form method="get" action="/handover">' + field('class_name', '班次', class_name)
            + '<button type="submit">查询班次</button></form>')
    if classes:
        urls = (link('/handover?' + urlencode({'class_name': name}), name) for name in classes)
        body += '<p>' + ' · '.join(urls) + '</p>'
    if class_name:
        body += f'<h2>{h(class_name)}</h2>'
        body += table(('签件', '实板', '测点', '读值', '施工单'), (
            (link(f"/certificates/{item['number']}", item['number']), h(item['board_id']), h(pair_text(item['pair'])),
             h(continuity(item['reading'])), link(f"/instructions/{item['instruction_id']}", item['instruction_id']))
            for item in summary), empty='本班次尚无签件。')
    return Page('班末交接', body, {'class_name': class_name, 'classes': classes, 'certificates': summary})
