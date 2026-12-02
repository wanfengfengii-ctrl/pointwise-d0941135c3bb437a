import json

from board.loading import get_board_binding
from board.occupancy import claim_board, release_board, require_board_idle
from board.storage import public_id, record_id
from board.wiring import get_actual_edges
from catalog.terminals import BusinessError
from isolation.holds import require_board_not_isolation_held
from measurement.expectations import expected_continuity
from measurement.pairs import require_instruction_pair

ATTEMPT_SCHEMA = '''
CREATE TABLE IF NOT EXISTS attempts (
    id INTEGER PRIMARY KEY,
    board_id TEXT NOT NULL REFERENCES boards(board_id),
    instruction_id INTEGER NOT NULL REFERENCES instructions(id),
    a TEXT NOT NULL,
    b TEXT NOT NULL CHECK (a <= b),
    expected INTEGER NOT NULL CHECK (expected IN (0, 1)),
    opening_edges TEXT NOT NULL,
    reading INTEGER CHECK (reading IN (0, 1)),
    outcome TEXT NOT NULL DEFAULT 'active',
    CHECK ((outcome='active' AND reading IS NULL)
        OR (outcome='matched' AND reading IS NOT NULL AND reading=expected)
        OR (outcome='mismatch' AND reading IS NOT NULL AND reading<>expected))
)'''


def get_attempt(db, number):
    row = db.execute('SELECT * FROM attempts WHERE id=?', (record_id(number, 'M'),)).fetchone()
    if row is None:
        raise BusinessError(404, '查无测项。')
    return {'number': public_id('M', row['id']), 'board_id': row['board_id'],
            'instruction_id': public_id('I', row['instruction_id']), 'pair': [row['a'], row['b']],
            'expected': row['expected'], 'opening_edges': json.loads(row['opening_edges']),
            'reading': row['reading'], 'outcome': row['outcome']}


def start_attempt(db, board_id, pair):
    binding = get_board_binding(db, board_id)
    require_board_not_isolation_held(db, board_id)
    require_board_idle(db, board_id)
    pair = require_instruction_pair(db, board_id, pair)
    opening_edges = get_actual_edges(db, board_id)
    expected = expected_continuity(opening_edges, pair)
    cursor = db.execute('''
        INSERT INTO attempts (board_id, instruction_id, a, b, expected, opening_edges)
        VALUES (?, ?, ?, ?, ?, ?)
        ''', (board_id, record_id(binding['instruction_id'], 'I'), *pair, expected, json.dumps(opening_edges)))
    number = public_id('M', cursor.lastrowid)
    claim_board(db, board_id, number)
    return get_attempt(db, number)


def finish_attempt(db, number, reading):
    attempt = get_attempt(db, number)
    if attempt['outcome'] != 'active':
        raise BusinessError(409, '测项已收测，正式读值已固定。')
    if type(reading) is not int or reading not in (0, 1):
        raise BusinessError(422, '请明确选择导通或断开。')
    outcome = 'matched' if reading == attempt['expected'] else 'mismatch'
    db.execute('UPDATE attempts SET reading=?, outcome=? WHERE id=?',
               (reading, outcome, record_id(number, 'M')))
    release_board(db, attempt['board_id'], number)
    return get_attempt(db, number)
