from catalog.revisions import get_revision, list_revisions
from catalog.terminals import BusinessError, identifier

BENCH_SCHEMA = '''
CREATE TABLE IF NOT EXISTS benches (
    bench_id TEXT PRIMARY KEY NOT NULL,
    model TEXT NOT NULL,
    revision TEXT NOT NULL,
    FOREIGN KEY (model, revision) REFERENCES revisions(model, revision)
)'''


def _get_bench(db, bench_id):
    row = db.execute('SELECT * FROM benches WHERE bench_id=?', (bench_id,)).fetchone()
    if row is None:
        raise BusinessError(404, '查无台位。')
    return dict(row)


def register_bench(db, bench_id, model, revision):
    bench_id = identifier(bench_id, '台位号')
    model = identifier(model, '型号')
    revision = identifier(revision, '修订号')
    get_revision(db, model, revision)
    cursor = db.execute('INSERT INTO benches VALUES (?, ?, ?) ON CONFLICT(bench_id) DO NOTHING',
                        (bench_id, model, revision))
    if cursor.rowcount != 1:
        raise BusinessError(409, '台位已经登记。')
    return _get_bench(db, bench_id)


def list_benches(db):
    return [dict(row) for row in db.execute('SELECT * FROM benches ORDER BY bench_id')]


def list_usable_revisions(db, bench_id=None):
    if bench_id is None:
        return list_revisions(db)
    bench = _get_bench(db, bench_id)
    return [get_revision(db, bench['model'], bench['revision'])]


def check_bench_compatibility(db, bench_id, model, revision):
    bench = _get_bench(db, bench_id)
    if (bench['model'], bench['revision']) != (model, revision):
        raise BusinessError(409, '施工单的板型修订不适用于此台位。')
    return bench
