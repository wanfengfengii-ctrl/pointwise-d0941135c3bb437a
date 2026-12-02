from board.storage import public_id, record_id
from catalog.terminals import BusinessError

WIRE_RECEIPT_SCHEMA = '''
CREATE TABLE IF NOT EXISTS wire_receipts (
    id INTEGER PRIMARY KEY,
    board_id TEXT NOT NULL REFERENCES boards(board_id),
    ordinal INTEGER NOT NULL,
    action TEXT NOT NULL CHECK (action IN ('connect', 'disconnect')),
    a TEXT NOT NULL,
    b TEXT NOT NULL CHECK (a < b),
    UNIQUE (board_id, ordinal)
)'''


def _receipt(row):
    return {'receipt': public_id('W', row['id']), 'board_id': row['board_id'],
            'ordinal': row['ordinal'], 'action': row['action'], 'pair': [row['a'], row['b']]}


def append_wire_receipt(db, board_id, action, pair):
    ordinal, = db.execute('SELECT COALESCE(MAX(ordinal), 0)+1 FROM wire_receipts WHERE board_id=?',
                          (board_id,)).fetchone()
    cursor = db.execute('INSERT INTO wire_receipts (board_id, ordinal, action, a, b) VALUES (?, ?, ?, ?, ?)',
                        (board_id, ordinal, action, *pair))
    return get_wire_receipt(db, public_id('W', cursor.lastrowid))


def get_wire_receipt(db, receipt):
    row = db.execute('SELECT * FROM wire_receipts WHERE id=?', (record_id(receipt, 'W'),)).fetchone()
    if row is None:
        raise BusinessError(404, '查无接拆原号。')
    return _receipt(row)


def list_board_wire_receipts(db, board_id):
    rows = db.execute('SELECT * FROM wire_receipts WHERE board_id=? ORDER BY ordinal', (board_id,))
    return [_receipt(row) for row in rows]
