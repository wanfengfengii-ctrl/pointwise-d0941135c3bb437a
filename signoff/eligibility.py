from catalog.terminals import BusinessError
from measurement.attempts import get_attempt


def require_eligible_attempt(db, attempt_id):
    attempt = get_attempt(db, attempt_id)
    if attempt['outcome'] != 'matched':
        raise BusinessError(409, '只有已收测且合格的测项可以签出。')
    return attempt
