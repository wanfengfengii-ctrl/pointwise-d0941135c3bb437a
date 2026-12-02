import json

from board.storage import public_id, record_id
from signoff.eligibility import require_eligible_attempt
from signoff.history import get_certificate

CERTIFICATE_SCHEMA = '''
CREATE TABLE IF NOT EXISTS certificates (
    id INTEGER PRIMARY KEY,
    attempt_id INTEGER UNIQUE NOT NULL REFERENCES attempts(id),
    instruction_id INTEGER NOT NULL REFERENCES instructions(id),
    attempt_snapshot TEXT NOT NULL
)'''


def issue_certificate(db, attempt_id):
    attempt = require_eligible_attempt(db, attempt_id)
    attempt_number = record_id(attempt_id, 'M')
    existing = db.execute('SELECT id FROM certificates WHERE attempt_id=?', (attempt_number,)).fetchone()
    if existing is not None:
        return get_certificate(db, public_id('C', existing['id'])), False
    cursor = db.execute('''
        INSERT INTO certificates (attempt_id, instruction_id, attempt_snapshot) VALUES (?, ?, ?)
        ''', (attempt_number, record_id(attempt['instruction_id'], 'I'), json.dumps(attempt)))
    return get_certificate(db, public_id('C', cursor.lastrowid)), True
