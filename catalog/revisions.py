import json

from catalog.edge_rules import build_allowed_edges
from catalog.terminals import BusinessError, build_terminal_index, identifier

REVISION_SCHEMA = '''
CREATE TABLE IF NOT EXISTS revisions (
    model TEXT NOT NULL,
    revision TEXT NOT NULL,
    terminals TEXT NOT NULL,
    allowed_edges TEXT NOT NULL,
    PRIMARY KEY (model, revision)
)'''


def _revision(row):
    result = dict(row)
    result['terminals'] = json.loads(result['terminals'])
    result['allowed_edges'] = json.loads(result['allowed_edges'])
    return result


def register_revision(db, model, revision, terminals, allowed_edges):
    model = identifier(model, '型号')
    revision = identifier(revision, '修订号')
    index = build_terminal_index(terminals)
    edges = build_allowed_edges(index, allowed_edges)
    cursor = db.execute('''
        INSERT INTO revisions VALUES (?, ?, ?, ?)
        ON CONFLICT(model, revision) DO NOTHING
        ''', (model, revision, json.dumps(list(index)), json.dumps(edges)))
    if cursor.rowcount != 1:
        raise BusinessError(409, '此板型修订已经登记且冻结。')
    return get_revision(db, model, revision)


def get_revision(db, model, revision):
    row = db.execute('SELECT * FROM revisions WHERE model=? AND revision=?',
                     (model, revision)).fetchone()
    if row is None:
        raise BusinessError(404, '查无板型修订。')
    return _revision(row)


def list_revisions(db):
    return [_revision(row) for row in db.execute('SELECT * FROM revisions ORDER BY model, revision')]
