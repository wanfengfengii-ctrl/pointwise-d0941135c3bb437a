from board.presentation import Page, check_fields, field, form, h, link, pair_text, pairs_from_text, select, table
from catalog.benches import list_benches, register_bench
from catalog.revisions import get_revision, list_revisions, register_revision


def revision_url(revision):
    return f"/catalog/revisions/{revision['model']}/{revision['revision']}"


def revision_choices(revisions):
    return [(f"{rev['model']}/{rev['revision']}", f"{rev['model']} / {rev['revision']}")
            for rev in revisions]


def render_catalog_page(db, *, target=None, values=None, editing='revision'):
    values = values or {}
    revision_values = values if editing == 'revision' else {}
    bench_values = values if editing == 'bench' else {}
    revisions = list_revisions(db)
    benches = list_benches(db)
    data = {'revisions': revisions, 'benches': benches}
    body = ''
    if target is not None:
        current = get_revision(db, *target)
        data['revision'] = current
        edges = '、'.join(pair_text(edge) for edge in current['allowed_edges']) or '无'
        body += (f"<section><h2>{h(current['model'])} / {h(current['revision'])}</h2>"
                 f"<p>端子 {h('、'.join(current['terminals']))}</p><p>可接边 {h(edges)}</p></section>")
    body += '<section><h2>板型修订</h2>'
    body += table(('冻结修订', '端子'), ((link(revision_url(item), f"{item['model']} / {item['revision']}"),
                                                    h('、'.join(item['terminals']))) for item in revisions))
    entries = ''.join(field(name, title, revision_values.get(name, ''), required=required, multiline=multiline)
                      for name, title, required, multiline in (
                          ('model', '型号', True, False), ('revision', '修订号', True, False),
                          ('terminals', '端子（空白分隔）', True, True),
                          ('allowed_edges', '许可边（每行两个端子）', False, True)))
    body += form('/catalog/revisions', entries, '登记修订') + '</section><section><h2>台位</h2>'
    body += table(('台位', '适配修订'), ((h(item['bench_id']), link(revision_url(item),
                                       f"{item['model']} / {item['revision']}")) for item in benches))
    if revisions:
        controls = field('bench_id', '台位号', bench_values.get('bench_id', ''))
        controls += select('board_type', '适配修订', revision_choices(revisions), bench_values.get('board_type', ''))
        body += form('/catalog/benches', controls, '登记台位')
    return Page('板型与台位', body + '</section>', data)


def handle_board_type(db, action, values):
    if action == 'revision':
        check_fields(values, ('model', 'revision', 'terminals', 'allowed_edges'))
        result = register_revision(db, values['model'], values['revision'], values['terminals'].split(),
                                   pairs_from_text(values['allowed_edges']))
        return Page('已登记修订', '', result, 201, revision_url(result))
    check_fields(values, ('bench_id', 'board_type'))
    model, revision = split_board_type(values['board_type'])
    result = register_bench(db, values['bench_id'], model, revision)
    return Page('已登记台位', '', result, 201, '/catalog')


def split_board_type(value):
    from catalog.terminals import BusinessError, identifier

    parts = value.split('/')
    if len(parts) != 2:
        raise BusinessError(422, '请选择已登记的板型修订。')
    return identifier(parts[0], '型号'), identifier(parts[1], '修订号')
