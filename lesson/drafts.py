import json

from board.storage import public_id, record_id
from catalog.edge_rules import require_allowed_edge
from catalog.revisions import get_revision
from catalog.terminals import BusinessError, build_terminal_index, canonical_pair, identifier

DRAFT_SCHEMA = '''
CREATE TABLE IF NOT EXISTS drafts (
    id INTEGER PRIMARY KEY,
    edition INTEGER NOT NULL,
    model TEXT NOT NULL,
    revision TEXT NOT NULL,
    class_name TEXT NOT NULL,
    plan_edges TEXT NOT NULL,
    measurement_pairs TEXT NOT NULL,
    FOREIGN KEY (model, revision) REFERENCES revisions(model, revision)
)'''


def validate_draft(db, model, revision, class_name, plan_edges, measurement_pairs):
    model = identifier(model, '型号')
    revision = identifier(revision, '修订号')
    if not isinstance(class_name, str) or not 1 <= len(class_name.strip()) <= 80:
        raise BusinessError(422, '班次须填写 1–80 个字符。')
    if not isinstance(plan_edges, (list, tuple)):
        raise BusinessError(422, '计划边须为端子对列表。')
    if not isinstance(measurement_pairs, (list, tuple)) or not measurement_pairs:
        raise BusinessError(422, '施工单至少需要一个测点。')
    definition = get_revision(db, model, revision)
    index = build_terminal_index(definition['terminals'])
    allowed = {tuple(edge) for edge in definition['allowed_edges']}
    edges = sorted({require_allowed_edge(index, allowed, pair) for pair in plan_edges})
    pairs = sorted({canonical_pair(index, pair) for pair in measurement_pairs})
    return {'model': model, 'revision': revision, 'class_name': class_name.strip(),
            'plan_edges': [list(edge) for edge in edges], 'measurement_pairs': [list(pair) for pair in pairs]}


def get_draft(db, draft_id):
    number = record_id(draft_id, 'D')
    row = db.execute('SELECT * FROM drafts WHERE id=?', (number,)).fetchone()
    if row is None:
        raise BusinessError(404, '查无草单。')
    result = dict(row)
    result['draft_id'] = public_id('D', result.pop('id'))
    for key in ('plan_edges', 'measurement_pairs'):
        result[key] = json.loads(result[key])
    return result


def save_draft(db, model, revision, class_name, plan_edges, measurement_pairs, *, draft_id=None):
    content = validate_draft(db, model, revision, class_name, plan_edges, measurement_pairs)
    params = (content['model'], content['revision'], content['class_name'],
              json.dumps(content['plan_edges']), json.dumps(content['measurement_pairs']))
    if draft_id is None:
        cursor = db.execute('''
            INSERT INTO drafts (edition, model, revision, class_name, plan_edges, measurement_pairs)
            VALUES (1, ?, ?, ?, ?, ?)
            ''', params)
        draft_id = public_id('D', cursor.lastrowid)
    else:
        cursor = db.execute('''
            UPDATE drafts SET edition=edition+1, model=?, revision=?, class_name=?,
                              plan_edges=?, measurement_pairs=? WHERE id=?
            ''', (*params, record_id(draft_id, 'D')))
        if cursor.rowcount != 1:
            raise BusinessError(404, '查无草单。')
    return get_draft(db, draft_id)
