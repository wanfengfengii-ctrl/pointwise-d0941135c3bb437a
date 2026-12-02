"""双板隔离联练：单步接拆动作的解析、规范化与本板资格。

动作在表单中写成 ``connect B C`` / ``disconnect A B``；``action`` 与两个
端子也可以分别提交（桌端实办）。边按无向处理，端子对一律按板型修订的
端子键排序规范化，因此 ``connect B A`` 与 ``connect A B`` 是同一动作。
"""
import re

from catalog.terminals import BusinessError, canonical_pair

ACTION_CONNECT = 'connect'
ACTION_DISCONNECT = 'disconnect'
ACTIONS = (ACTION_CONNECT, ACTION_DISCONNECT)
_ACTION_WORDS = {
    'connect': ACTION_CONNECT,
    'connection': ACTION_CONNECT,
    'join': ACTION_CONNECT,
    'disconnect': ACTION_DISCONNECT,
    'remove': ACTION_DISCONNECT,
    'unplug': ACTION_DISCONNECT,
    # 网页中文措辞的宽容别名
    '接入': ACTION_CONNECT,
    '连接': ACTION_CONNECT,
    '接上': ACTION_CONNECT,
    '拆除': ACTION_DISCONNECT,
    '拆下': ACTION_DISCONNECT,
    '拔除': ACTION_DISCONNECT,
}

_REQUEST_ID = re.compile(r'^[^\s\x00-\x1f]{1,128}$')
_ROUND_ID = re.compile(r'R-[1-9][0-9]{0,18}')
_RECEIPT_NO = re.compile(r'IR-[1-9][0-9]{0,18}-(left|right)-[1-9][0-9]{0,18}')


def normalize_action_word(word):
    if not isinstance(word, str):
        raise BusinessError(422, '动作须为 connect 或 disconnect。')
    key = word.strip().lower()
    action = _ACTION_WORDS.get(key)
    if action is None:
        raise BusinessError(422, f'无法识别的接拆动作 {word!r}，只接受 connect 或 disconnect。')
    return action


def build_action(action, pair, index, *, raw=None):
    """把动作词与两个端子规范成动作字典，并做同端/已知端子校验。"""
    action = normalize_action_word(action)
    edge = canonical_pair(index, pair)
    if edge[0] == edge[1]:
        raise BusinessError(422, '单步接拆须连接两个不同端子。')
    return {'action': action, 'a': edge[0], 'b': edge[1], 'pair': [edge[0], edge[1]],
            'text': f'{action} {edge[0]} {edge[1]}', 'raw': raw if raw is not None else f'{action} {edge[0]} {edge[1]}'}


def parse_action_text(text, index, *, where='动作'):
    """解析一行 ``connect A B`` 形式的动作文本。

    格式错误（空行由调用方跳过；词数不对、动作词非法、端子未知、同端）
    统一返回 422。
    """
    if not isinstance(text, str):
        raise BusinessError(422, f'{where}格式错误。')
    tokens = text.split()
    if len(tokens) != 3:
        raise BusinessError(422, f'{where}须写成“connect 端子 端子”或“disconnect 端子 端子”：{text.strip()!r}')
    return build_action(tokens[0], (tokens[1], tokens[2]), index, raw=text.strip())


def parse_action_parts(action, a, b, index, *, where='实办动作'):
    for name, value in (('action', action), ('a', a), ('b', b)):
        if not isinstance(value, str) or not value.strip():
            raise BusinessError(422, f'{where}缺少字段 {name}。')
    return build_action(action, (a.strip(), b.strip()), index)


def action_key(item):
    """跨对象比较用的规范键：(动作, 规范端子一, 规范端子二)。"""
    return item['action'], item['a'], item['b']


def action_label(item):
    return item['text']


def validate_request_id(value):
    if not isinstance(value, str) or _REQUEST_ID.fullmatch(value.strip()) is None:
        raise BusinessError(422, '请求号须为 1–128 位非空文本（不含空白与控制字符）。')
    return value.strip()


def validate_round_id(value):
    if not isinstance(value, str) or _ROUND_ID.fullmatch(value.strip()) is None:
        raise BusinessError(422, '联练号格式错误。')
    return value.strip()


def validate_receipt_no(value):
    return isinstance(value, str) and _RECEIPT_NO.fullmatch(value) is not None


def eligibility(action, edge, allowed_edges, present_edges):
    """按原板况判定单步动作的本板办理资格。

    返回 ``(eligible, reason_code, reason)``；``allowed_edges`` 与
    ``present_edges`` 都是规范二元组的集合。
    """
    edge = (edge[0], edge[1])
    if edge not in allowed_edges:
        return False, 'not_allowed', f'本板型修订不许可 {edge[0]}–{edge[1]} 这一接线'
    if action == ACTION_CONNECT:
        if edge in present_edges:
            return False, 'already_present', f'{edge[0]}–{edge[1]} 在原板况下已经接在板上，connect 无办理资格'
        return True, None, None
    if edge not in present_edges:
        return False, 'absent', f'{edge[0]}–{edge[1]} 在原板况下不在板上，disconnect 无办理资格'
    return True, None, None


def edges_set(edges):
    """把 [[a,b], ...] 或 [{pair:[a,b]}] 归一成规范元组集合。"""
    result = set()
    for edge in edges:
        pair = edge['pair'] if isinstance(edge, dict) else edge
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise BusinessError(422, '板况边数据格式错误。')
        left, right = pair[0], pair[1]
        result.add((left, right) if left <= right else (right, left))
    return result
