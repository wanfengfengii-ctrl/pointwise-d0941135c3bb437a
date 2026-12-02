from board.loading import get_board_binding
from board.occupancy import require_board_idle
from board.receipts import append_wire_receipt
from board.storage import public_id, record_id
from catalog.edge_rules import require_allowed_edge
from catalog.revisions import get_revision
from catalog.terminals import BusinessError, build_terminal_index
from isolation.holds import require_board_not_isolation_held

ACTUAL_EDGE_SCHEMA = '''
CREATE TABLE IF NOT EXISTS actual_edges (
    board_id TEXT NOT NULL REFERENCES boards(board_id),
    a TEXT NOT NULL,
    b TEXT NOT NULL CHECK (a < b),
    receipt_id INTEGER UNIQUE NOT NULL REFERENCES wire_receipts(id),
    PRIMARY KEY (board_id, a, b)
)'''


def get_actual_edges(db, board_id):
    rows = db.execute('SELECT a, b, receipt_id FROM actual_edges WHERE board_id=? ORDER BY a, b', (board_id,))
    return [{'pair': [row['a'], row['b']], 'receipt': public_id('W', row['receipt_id'])} for row in rows]


def apply_wire_event(db, board_id, action, pair):
    if action not in ('connect', 'disconnect'):
        raise BusinessError(422, '请选择实际接入或实际拆除。')
    require_board_not_isolation_held(db, board_id)
    binding = get_board_binding(db, board_id)
    require_board_idle(db, board_id)
    definition = get_revision(db, binding['model'], binding['revision'])
    index = build_terminal_index(definition['terminals'])
    allowed = {tuple(edge) for edge in definition['allowed_edges']}
    edge = require_allowed_edge(index, allowed, pair)
    key = (board_id, *edge)
    exists = db.execute('SELECT 1 FROM actual_edges WHERE board_id=? AND a=? AND b=?', key).fetchone()
    if action == 'connect' and exists is not None:
        raise BusinessError(409, '这条跳线已经在板。')
    if action == 'disconnect' and exists is None:
        raise BusinessError(409, '这条跳线当前不在板。')
    receipt = append_wire_receipt(db, board_id, action, edge)
    if action == 'connect':
        db.execute('INSERT INTO actual_edges VALUES (?, ?, ?, ?)', (*key, record_id(receipt['receipt'], 'W')))
    else:
        db.execute('DELETE FROM actual_edges WHERE board_id=? AND a=? AND b=?', key)
    return receipt
