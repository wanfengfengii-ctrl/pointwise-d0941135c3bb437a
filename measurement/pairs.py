from board.loading import get_board_binding
from catalog.revisions import get_revision
from catalog.terminals import BusinessError, build_terminal_index, canonical_pair
from lesson.issue import get_instruction


def _instruction(db, board_id):
    binding = get_board_binding(db, board_id)
    return get_instruction(db, binding['instruction_id'])


def list_measurement_pairs(db, board_id):
    return _instruction(db, board_id)['measurement_pairs']


def require_instruction_pair(db, board_id, pair):
    instruction = _instruction(db, board_id)
    revision = get_revision(db, instruction['model'], instruction['revision'])
    canonical = canonical_pair(build_terminal_index(revision['terminals']), pair)
    if list(canonical) not in instruction['measurement_pairs']:
        raise BusinessError(422, '施工单未登记这一测点。')
    return canonical
