from board.storage import public_id
from signoff.history import get_certificate


def build_class_summary(db, class_name):
    rows = db.execute('''
        SELECT c.id FROM certificates c JOIN instructions i ON i.id=c.instruction_id
         WHERE i.class_name=? ORDER BY c.id
        ''', (class_name,))
    summary = []
    for row in rows:
        certificate = get_certificate(db, public_id('C', row['id']))
        attempt = certificate['attempt']
        summary.append({'number': certificate['number'], 'attempt_number': attempt['number'],
                        'instruction_id': attempt['instruction_id'], 'board_id': attempt['board_id'],
                        'pair': attempt['pair'], 'reading': attempt['reading']})
    return summary
