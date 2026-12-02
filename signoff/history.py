import json

from board.storage import public_id, record_id
from catalog.revisions import get_revision
from catalog.terminals import BusinessError
from lesson.issue import get_instruction


def get_certificate(db, number):
    row = db.execute('SELECT * FROM certificates WHERE id=?', (record_id(number, 'C'),)).fetchone()
    if row is None:
        raise BusinessError(404, '查无签件。')
    instruction = get_instruction(db, public_id('I', row['instruction_id']))
    revision = get_revision(db, instruction['model'], instruction['revision'])
    return {'number': public_id('C', row['id']), 'attempt': json.loads(row['attempt_snapshot']),
            'instruction': instruction, 'revision': revision}
