import json

from board.storage import public_id, record_id
from catalog.terminals import BusinessError
from lesson.circuit_preview import preview_instruction
from lesson.drafts import get_draft, validate_draft

INSTRUCTION_SCHEMA = '''
CREATE TABLE IF NOT EXISTS instructions (
    id INTEGER PRIMARY KEY,
    draft_id INTEGER NOT NULL REFERENCES drafts(id),
    edition INTEGER NOT NULL,
    model TEXT NOT NULL,
    revision TEXT NOT NULL,
    class_name TEXT NOT NULL,
    plan_edges TEXT NOT NULL,
    measurement_pairs TEXT NOT NULL,
    expectations TEXT NOT NULL,
    FOREIGN KEY (model, revision) REFERENCES revisions(model, revision)
)'''


def issue_instruction(db, draft_id, edition):
    draft = get_draft(db, draft_id)
    if draft['edition'] != edition:
        raise BusinessError(409, '草单已更新，请重新核对当前预览。')
    content = validate_draft(db, draft['model'], draft['revision'], draft['class_name'],
                             draft['plan_edges'], draft['measurement_pairs'])
    expectations = preview_instruction(content)
    cursor = db.execute('''
        INSERT INTO instructions (draft_id, edition, model, revision, class_name,
                                  plan_edges, measurement_pairs, expectations)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ''', (record_id(draft_id, 'D'), edition, content['model'], content['revision'], content['class_name'],
              json.dumps(content['plan_edges']), json.dumps(content['measurement_pairs']), json.dumps(expectations)))
    return get_instruction(db, public_id('I', cursor.lastrowid))


def get_instruction(db, instruction_id):
    row = db.execute('SELECT * FROM instructions WHERE id=?', (record_id(instruction_id, 'I'),)).fetchone()
    if row is None:
        raise BusinessError(404, '查无冻结施工单。')
    result = dict(row)
    result['instruction_id'] = public_id('I', result.pop('id'))
    result['draft_id'] = public_id('D', result['draft_id'])
    for key in ('plan_edges', 'measurement_pairs', 'expectations'):
        result[key] = json.loads(result[key])
    return result


def list_instructions(db):
    rows = db.execute('SELECT id, model, revision, class_name FROM instructions ORDER BY id DESC')
    return [{**dict(row), 'instruction_id': public_id('I', row['id'])} for row in rows]
