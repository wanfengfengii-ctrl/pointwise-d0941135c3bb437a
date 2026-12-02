from board.loading import get_board_binding
from board.storage import public_id, record_id
from catalog.terminals import BusinessError

OCCUPANCY_SCHEMA = '''
CREATE TABLE IF NOT EXISTS board_occupancy (
    board_id TEXT PRIMARY KEY NOT NULL REFERENCES boards(board_id),
    attempt_id INTEGER UNIQUE NOT NULL REFERENCES attempts(id)
)'''


def get_board_occupant(db, board_id):
    row = db.execute('SELECT attempt_id FROM board_occupancy WHERE board_id=?', (board_id,)).fetchone()
    return None if row is None else public_id('M', row['attempt_id'])


def require_board_idle(db, board_id):
    occupant = get_board_occupant(db, board_id)
    if occupant is not None:
        raise BusinessError(409, f'实板由测项 {occupant} 独占。')


def claim_board(db, board_id, attempt):
    get_board_binding(db, board_id)
    require_board_idle(db, board_id)
    db.execute('INSERT INTO board_occupancy VALUES (?, ?)', (board_id, record_id(attempt, 'M')))


def release_board(db, board_id, attempt):
    cursor = db.execute('DELETE FROM board_occupancy WHERE board_id=? AND attempt_id=?',
                        (board_id, record_id(attempt, 'M')))
    if cursor.rowcount != 1:
        raise BusinessError(409, '此测项未持有当前占用。')
