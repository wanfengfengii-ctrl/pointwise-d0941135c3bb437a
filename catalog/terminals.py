import re


class BusinessError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


_IDENTIFIER = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,63}')


def identifier(value, label):
    if not isinstance(value, str) or _IDENTIFIER.fullmatch(value) is None:
        raise BusinessError(422, f'{label}须为 1–64 位字母、数字、点、下划线或短横线，且以字母或数字开头。')
    return value


def build_terminal_index(terminals):
    if not isinstance(terminals, (list, tuple)) or not terminals:
        raise BusinessError(422, '至少登记一个端子。')
    index = {}
    for terminal in terminals:
        terminal = identifier(terminal, '端子')
        if terminal in index:
            raise BusinessError(422, f'重复端子 {terminal}。')
        index[terminal] = terminal
    return index


def require_known_terminal(index, terminal):
    terminal = identifier(terminal, '端子')
    if terminal not in index:
        raise BusinessError(422, f'本修订未登记端子 {terminal}。')
    return index[terminal]


def canonical_pair(index, pair):
    if not isinstance(pair, (list, tuple)) or len(pair) != 2:
        raise BusinessError(422, '每条边或测点须填写两个端子。')
    left = require_known_terminal(index, pair[0])
    right = require_known_terminal(index, pair[1])
    return (left, right) if left <= right else (right, left)
