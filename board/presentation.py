from dataclasses import dataclass
from html import escape

from catalog.terminals import BusinessError


@dataclass
class Page:
    title: str
    body: str
    data: dict
    status: int = 200
    location: str = ''


def h(value):
    return escape(str(value), quote=True)


def link(path, label):
    return f'<a href="{h(path)}">{h(label)}</a>'


def field(name, label, value='', *, required=True, multiline=False, placeholder=''):
    needed = ' required' if required else ''
    placeholder_attr = f' placeholder="{h(placeholder)}"' if placeholder else ''
    if multiline:
        control = f'<textarea name="{h(name)}" rows="4"{needed}{placeholder_attr}>{h(value)}</textarea>'
    else:
        control = (f'<input name="{h(name)}" value="{h(value)}"{needed}{placeholder_attr}>'
                   )
    return f'<label>{h(label)}{control}</label>'


def select(name, label, choices, selected='', *, prompt='请选择'):
    options = [f'<option value="">{h(prompt)}</option>']
    for value, text in choices:
        option = ' selected' if value == selected else ''
        options.append(f'<option value="{h(value)}"{option}>{h(text)}</option>')
    return f'<label>{h(label)}<select name="{h(name)}" required>{"".join(options)}</select></label>'


def form(action, controls, submit, hidden=None):
    hidden_inputs = ''.join(f'<input type="hidden" name="{h(name)}" value="{h(value)}">'
                            for name, value in (hidden or {}).items())
    return (f'<form method="post" action="{h(action)}">{hidden_inputs}{controls}'
            f'<button type="submit">{h(submit)}</button></form>')


def check_fields(values, required, optional=()):
    allowed = set(required) | set(optional)
    if not set(required) <= values.keys() or values.keys() - allowed:
        raise BusinessError(422, '表单缺少必需字段或包含未识别字段。')


def pairs_from_text(text):
    return [line.split() for line in text.splitlines() if line.strip()]


def pairs_to_text(pairs):
    return '\n'.join(' '.join(pair) for pair in pairs)


def pair_text(pair):
    return '–'.join(pair)


def continuity(value):
    return {0: '断开', 1: '导通', None: '未收测'}[value]


def table(headings, rows, *, empty='暂无记录。'):
    rows = list(rows)
    if not rows:
        return f'<p>{h(empty)}</p>'
    header = ''.join(f'<th scope="col">{h(title)}</th>' for title in headings)
    body = ''.join('<tr>' + ''.join(f'<td>{cell}</td>' for cell in row) + '</tr>' for row in rows)
    return f'<table><thead><tr>{header}</tr></thead><tbody>{body}</tbody></table>'
