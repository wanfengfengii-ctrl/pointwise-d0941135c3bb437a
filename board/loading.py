from board.storage import public_id, record_id
from catalog.benches import check_bench_compatibility
from catalog.terminals import BusinessError, identifier
from lesson.issue import get_instruction

BOARD_SCHEMA = '''
CREATE TABLE IF NOT EXISTS boards (
    board_id TEXT PRIMARY KEY NOT NULL,
    bench_id TEXT UNIQUE NOT NULL REFERENCES benches(bench_id),
    instruction_id INTEGER NOT NULL REFERENCES instructions(id)
)'''

_BINDINGS = '''
    SELECT b.board_id, b.bench_id, b.instruction_id, i.model, i.revision, i.class_name
      FROM boards b JOIN instructions i ON i.id=b.instruction_id
'''


def _binding(row):
    result = dict(row)
    result['instruction_id'] = public_id('I', result['instruction_id'])
    return result


def load_board(db, bench_id, board_id, instruction_id):
    bench_id = identifier(bench_id, '台位号')
    board_id = identifier(board_id, '板号')
    instruction = get_instruction(db, instruction_id)
    check_bench_compatibility(db, bench_id, instruction['model'], instruction['revision'])
    cursor = db.execute('INSERT INTO boards VALUES (?, ?, ?) ON CONFLICT DO NOTHING',
                        (board_id, bench_id, record_id(instruction_id, 'I')))
    if cursor.rowcount != 1:
        raise BusinessError(409, '台位已有板或板号已经使用。')
    return get_board_binding(db, board_id)


def get_board_binding(db, board_id):
    row = db.execute(_BINDINGS + ' WHERE b.board_id=?', (board_id,)).fetchone()
    if row is None:
        raise BusinessError(404, '查无已装板。')
    return _binding(row)


def list_board_bindings(db):
    return [_binding(row) for row in db.execute(_BINDINGS + ' ORDER BY b.bench_id')]
