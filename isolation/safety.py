"""双板隔离的安全判定与发单分配。

图模型
------
* 每个端子的身份是 ``(板号, 端子键)``——即使两板都有 ``A``，也是两个节点。
* 板内实接是各自板型许可的无向边；边按无向处理。
* 固定跨板接头是一条始终存在的跨板无向边，直到交班登记“已拔”。
* 保护端子对是 ``(左板保护端, 右板保护端)``；任何获准组合下二者之间都不得
  存在路径（保持断开）。

法定安全情形（题面与 ISOLATION.md）：
1. 原板况（两桌都不动，含固定接头）；
2. 只做一桌：该桌名单中任一项单步，另一桌维持原况；
3. 两桌各选名单中任一项的任意组合。

分配规则
--------
两桌必留项先作为固定锚点；锚点自身不满足资格或安全底线时无解。其余去重
备选先做资格核验，无资格者排除并记因。有资格的备选按**规范动作键全局
排序**（接入先于拆除，再按规范边端子序，同边按右桌、左桌）逐项贪心试
准入：把候选放入所属桌当前名单后重算全部安全情形，仍断开才获准，否则
排除并记录冲突回路。准入锁定不回溯；由于名单只增不减，被拒候选在最终
名单上仍会破坏隔离，故最终名单对“教师填报的备选”是极大安全名单
（不可再安全增补）。
"""
import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass

from catalog.terminals import BusinessError, build_terminal_index
from isolation.actions import (ACTION_CONNECT, action_key, edges_set,
                                eligibility, parse_action_text)

RULE_KEY = 'bridge-isolation-greedy-v1'
RULE_TEXT = (
    '必留项固定保留为每桌名单锚点并先核验本板资格与隔离底线；备选按“动作（接入先于拆除）、'
    '规范边端子序、同边右桌先于左桌”的顺序逐项试准入，每次都对原板况、只做一桌及两桌各选一项的'
    '全部组合重算保护端子连通性，只有仍保持断开的备选才获准；与已准入动作组合会接通保护端子的备选'
    '被排除并注明冲突回路。名单确定后，任何被排除备选加回都会失去资格或破坏隔离，故不可再安全增补。'
)

DESK_LABEL = {'left': '左桌', 'right': '右桌'}


@dataclass(frozen=True)
class BoardTopology:
    desk: str
    board_id: str
    model: str
    revision: str
    terminals: tuple
    allowed_edges: frozenset
    original_edges: frozenset

    @classmethod
    def from_record(cls, desk, board_id, binding, revision, actual_edges):
        index = build_terminal_index(revision['terminals'])
        allowed = frozenset(tuple(edge) for edge in revision['allowed_edges'])
        original = edges_set(actual_edges)
        for edge in (*allowed, *original):
            for terminal in edge:
                if terminal not in index:
                    raise BusinessError(422, f'板 {board_id} 的边引用了未登记端子 {terminal}。')
        return cls(desk=desk, board_id=board_id, model=binding['model'], revision=binding['revision'],
                   terminals=tuple(revision['terminals']), allowed_edges=allowed, original_edges=original)

    def index(self):
        return build_terminal_index(list(self.terminals))

    def public(self):
        return {'board_id': self.board_id, 'model': self.model, 'revision': self.revision,
                'terminals': list(self.terminals),
                'allowed_edges': sorted([list(e) for e in self.allowed_edges]),
                'actual_edges': sorted([list(e) for e in self.original_edges])}


def _node(board_id, terminal):
    return (board_id, terminal)


def build_graph(left, right, jumper, left_action=None, right_action=None, *, jumper_installed=True):
    """构造评估图。``jumper`` 为 ``(左端子, 右端子)``。

    动作均相对原板况单步：connect 加规范边，disconnect 删规范边。
    """
    adjacency = defaultdict(set)

    def add(desk_topo, edge):
        x, y = edge
        u, v = _node(desk_topo.board_id, x), _node(desk_topo.board_id, y)
        adjacency[u].add(v)
        adjacency[v].add(u)

    for edge in left.original_edges:
        add(left, edge)
    for edge in right.original_edges:
        add(right, edge)
    if left_action is not None:
        edge = (left_action['a'], left_action['b'])
        if left_action['action'] == ACTION_CONNECT:
            add(left, edge)
        else:
            u, v = _node(left.board_id, edge[0]), _node(left.board_id, edge[1])
            adjacency[u].discard(v)
            adjacency[v].discard(u)
    if right_action is not None:
        edge = (right_action['a'], right_action['b'])
        if right_action['action'] == ACTION_CONNECT:
            add(right, edge)
        else:
            u, v = _node(right.board_id, edge[0]), _node(right.board_id, edge[1])
            adjacency[u].discard(v)
            adjacency[v].discard(u)
    if jumper_installed:
        jl, jr = jumper
        u, v = _node(left.board_id, jl), _node(right.board_id, jr)
        adjacency[u].add(v)
        adjacency[v].add(u)
    return adjacency


def find_path(adjacency, start, end):
    """BFS 返回节点列表（含首尾）；无路径返回 None。"""
    if start == end:
        return [start]
    pending = [start]
    parent = {start: None}
    while pending:
        here = pending.pop(0)
        for neighbor in adjacency.get(here, ()):  # 图很小，列表 BFS 足够
            if neighbor in parent:
                continue
            parent[neighbor] = here
            if neighbor == end:
                path = [neighbor]
                cursor = here
                while cursor is not None:
                    path.append(cursor)
                    cursor = parent[cursor]
                return list(reversed(path))
            pending.append(neighbor)
    return None


def format_path(path):
    if not path:
        return None
    return ' — '.join(f'{board}/{terminal}' for board, terminal in path)


def protected_state(left, right, protected, jumper, left_action=None, right_action=None,
                   *, jumper_installed=True):
    adjacency = build_graph(left, right, jumper, left_action, right_action,
                            jumper_installed=jumper_installed)
    start = _node(left.board_id, protected[0])
    end = _node(right.board_id, protected[1])
    path = find_path(adjacency, start, end)
    return {'connected': path is not None, 'path': [list(node) for node in path] if path else None,
            'path_text': format_path(path)}


def _scenario_safe(left, right, protected, jumper, l_action, r_action):
    state = protected_state(left, right, protected, jumper, l_action, r_action)
    return not state['connected'], state


def _check_menus(left, right, protected, jumper, menus):
    """核验名单全部法定情形。返回安全报告。"""
    left_menu, right_menu = menus['left'], menus['right']
    baseline_safe, baseline_state = _scenario_safe(left, right, protected, jumper, None, None)
    singles = []
    for item in left_menu:
        safe, state = _scenario_safe(left, right, protected, jumper, item, None)
        singles.append({'desk': 'left', 'text': item['text'], 'safe': safe,
                        'connected': state['connected'], 'path_text': state['path_text']})
    for item in right_menu:
        safe, state = _scenario_safe(left, right, protected, jumper, None, item)
        singles.append({'desk': 'right', 'text': item['text'], 'safe': safe,
                        'connected': state['connected'], 'path_text': state['path_text']})
    combinations = []
    checked = 0
    for l_item in left_menu:
        for r_item in right_menu:
            checked += 1
            safe, state = _scenario_safe(left, right, protected, jumper, l_item, r_item)
            combinations.append({'left': l_item['text'], 'right': r_item['text'], 'safe': safe,
                                 'connected': state['connected'], 'path_text': state['path_text']})
    all_safe = baseline_safe and all(item['safe'] for item in singles) and all(item['safe'] for item in combinations)
    return {'baseline': {'safe': baseline_safe, 'connected': baseline_state['connected'],
                         'path_text': baseline_state['path_text']},
            'singles': singles, 'combinations_checked': checked, 'combinations': combinations,
            'all_safe': all_safe}


def _conflict_reason(candidate_desk, candidate, other_desk, other_item, left, right, protected, jumper):
    """计算候选与对桌某动作组合时的接通回路，生成排除原因。"""
    if candidate_desk == 'left':
        state = protected_state(left, right, protected, jumper, candidate, other_item)
        pair_text = f"左桌 {candidate['text']} 与右桌 {other_item['text']}"
    else:
        state = protected_state(left, right, protected, jumper, other_item, candidate)
        pair_text = f"右桌 {candidate['text']} 与左桌 {other_item['text']}"
    path = state.get('path_text') or '保护端子之间存在通路'
    return (f'{pair_text} 组合后，保护端子经 {path} 接通，违反任意获准组合必须断开；'
            f'该备选不得入单。'), state


def _fingerprint(left, right, jumper, protected, menus):
    payload = {
        'left_board': left.public(), 'right_board': right.public(),
        'jumper': list(jumper), 'protected': list(protected),
        'menus': {desk: [action_key(item) for item in menus[desk]] for desk in ('left', 'right')},
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()[:16]


def _admission_order(decision):
    action_rank = 0 if decision['action'] == ACTION_CONNECT else 1
    desk_rank = 0 if decision['desk'] == 'right' else 1
    return (action_rank, decision['a'], decision['b'], desk_rank, decision['raw'])


def plan_round(*, left_board_id, right_board_id, left_topo, right_topo,
               jumper, protected,
               left_required_text, right_required_text,
               left_options_text, right_options_text):
    """生成发单方案。锚点无解时抛 BusinessError(409)；格式错误抛 422。

    返回可直接 JSON 序列化的方案字典（不含 round_id）。
    """
    left_index, right_index = left_topo.index(), right_topo.index()
    jl = _known(left_index, jumper[0], '跨板接头左板端')
    jr = _known(right_index, jumper[1], '跨板接头右板端')
    pl = _known(left_index, protected[0], '保护端子左板端')
    pr = _known(right_index, protected[1], '保护端子右板端')
    jumper_pair = (jl, jr)
    protected_pair = (pl, pr)

    left_required = parse_action_text(left_required_text, left_index, where='左桌必留动作')
    right_required = parse_action_text(right_required_text, right_index, where='右桌必留动作')
    left_required['desk'] = 'left'
    right_required['desk'] = 'right'

    decisions = {'left': [_required_decision(left_required, 'left')],
                 'right': [_required_decision(right_required, 'right')]}

    # 备选逐行解析、反写/重复归并（保留首次出现的行作为 raw）。
    candidates = {'left': _parse_options(left_options_text, left_index, 'left', decisions['left']),
                  'right': _parse_options(right_options_text, right_index, 'right', decisions['right'])}

    # 必留项资格：无资格即无解。
    for desk, required, topo in (('left', left_required, left_topo),
                                 ('right', right_required, right_topo)):
        ok, code, reason = eligibility(required['action'], (required['a'], required['b']),
                                       topo.allowed_edges, topo.original_edges)
        if not ok:
            raise BusinessError(409, f'{DESK_LABEL[desk]}必留项 {required["text"]} 无办理资格：{reason}。无法发单，未占用实板。')
        required_decision = decisions[desk][0]
        required_decision['desk'] = desk
        required_decision['eligible'] = True
        required_decision['approved'] = True
        required_decision['reason'] = None

    # 锚点安全底线：原板况、必留单独一桌、必留×必留。
    anchor_menus = {'left': [left_required], 'right': [right_required]}
    anchor_report = _check_menus(left_topo, right_topo, protected_pair, jumper_pair, anchor_menus)
    if not anchor_report['baseline']['safe']:
        raise BusinessError(409, '原板况（含固定跨板接头）下保护端子已经接通：'
                                 f"{anchor_report['baseline']['path_text']}。无安全发单方案，未占用实板。")
    for item in anchor_report['singles']:
        if not item['safe']:
            raise BusinessError(409, f"仅做{DESK_LABEL[item['desk']]}必留 {item['text']} 时保护端子接通："
                                     f"{item['path_text']}。无安全发单方案，未占用实板。")
    for combo in anchor_report['combinations']:
        if not combo['safe']:
            raise BusinessError(409, f"两桌必留组合 {combo['left']} × {combo['right']} 会接通保护端子："
                                     f"{combo['path_text']}。无安全发单方案，未占用实板。")

    # 无资格备选直接排除（不进入贪心准入）。
    eligible_candidates = []
    for desk in ('left', 'right'):
        topo = left_topo if desk == 'left' else right_topo
        for decision in candidates[desk]:
            ok, code, reason = eligibility(decision['action'], (decision['a'], decision['b']),
                                           topo.allowed_edges, topo.original_edges)
            decision['eligible'] = ok
            decision['reason_code'] = None if ok else code
            if ok:
                decision['approved'] = False
                decision['reason'] = None
                eligible_candidates.append(decision)
            else:
                decision['approved'] = False
                decision['reason'] = f'排除：{reason}，该备选在原板况下不能实办。'
                decision['conflicts_with'] = []

    menus = {'left': [left_required], 'right': [right_required]}

    # 全局规范序贪心准入。
    for decision in sorted(eligible_candidates, key=_admission_order):
        desk = decision['desk']
        tentative = {k: list(v) for k, v in menus.items()}
        tentative[desk].append({k: decision[k] for k in ('action', 'a', 'b', 'pair', 'text')})
        report = _check_menus(left_topo, right_topo, protected_pair, jumper_pair, tentative)
        if report['all_safe']:
            decision['approved'] = True
            decision['reason'] = None
            decision['reason_code'] = 'admitted'
            decision['conflicts_with'] = []
            menus[desk].append({k: decision[k] for k in ('action', 'a', 'b', 'pair', 'text')})
        else:
            decision['approved'] = False
            conflict = _first_conflict(decision, menus, left_topo, right_topo,
                                       protected_pair, jumper_pair)
            decision['reason_code'] = 'unsafe'
            if conflict is not None and conflict['item'] is not None:
                reason, _ = _conflict_reason(desk, decision, conflict['desk'], conflict['item'],
                                             left_topo, right_topo, protected_pair, jumper_pair)
                decision['conflicts_with'] = [{'desk': conflict['desk'], 'text': conflict['item']['text']}]
            elif conflict is not None:
                state = protected_state(left_topo, right_topo, protected_pair, jumper_pair,
                                        decision if desk == 'left' else None,
                                        decision if desk == 'right' else None)
                reason = (f'排除：仅做{DESK_LABEL[desk]} {decision["text"]} 一桌时，保护端子就经 '
                          f'{state.get("path_text")} 接通，违反“只做一桌”必须断开。')
                decision['conflicts_with'] = []
            else:
                reason = '排除：加入该备选后存在法定情形使保护端子接通。'
            decision['reason'] = reason

    # 决策表按教师填报顺序输出（必留在前，备选逐行）；候选对象即上面的决策对象。
    decisions = {'left': [decisions['left'][0]], 'right': [decisions['right'][0]]}
    for desk in ('left', 'right'):
        for decision in candidates[desk]:
            decisions[desk].append(decision)

    final_report = _check_menus(left_topo, right_topo, protected_pair, jumper_pair, menus)
    maximal = _verify_maximal(left_topo, right_topo, protected_pair, jumper_pair,
                              menus, candidates)
    fingerprints = {'left': _fingerprint(left_topo, right_topo, jumper_pair, protected_pair, menus),
                     'right': _fingerprint(left_topo, right_topo, jumper_pair, protected_pair, menus)}
    return {
        'rule_key': RULE_KEY,
        'allocation_rule': RULE_TEXT,
        'jumper': {'pair': [jl, jr], 'left': jl, 'right': jr},
        'protected': {'pair': [pl, pr], 'left': pl, 'right': pr},
        'menus': menus,
        'decisions': decisions,
        'safety': final_report,
        'maximal': maximal,
        'fingerprints': fingerprints,
    }


def _known(index, terminal, label):
    if not isinstance(terminal, str) or not terminal.strip():
        raise BusinessError(422, f'{label}须填写端子键。')
    terminal = terminal.strip()
    if terminal not in index:
        raise BusinessError(422, f'{label} {terminal} 不属于所选实板的冻结板型端子。')
    return index[terminal]


def _required_decision(action, desk):
    return {'desk': desk, 'kind': 'required', 'raw': action['raw'], 'action': action['action'],
            'a': action['a'], 'b': action['b'], 'pair': action['pair'], 'text': action['text'],
            'eligible': None, 'approved': None, 'reason_code': None, 'reason': None,
            'conflicts_with': []}


def _parse_options(text, index, desk, required_decisions):
    if text is None:
        text = ''
    if not isinstance(text, str):
        raise BusinessError(422, '备选须为每行一个单步动作的文本。')
    candidates = []
    seen = {action_key(d) for d in required_decisions}
    for line in text.splitlines():
        if not line.strip():
            continue
        action = parse_action_text(line, index, where=f'{DESK_LABEL[desk]}备选')
        key = action_key(action)
        if key in seen:
            # 反写端子或重复列入仍算一项：不重复建决策，也不新增候选。
            continue
        seen.add(key)
        decision = {'desk': desk, 'kind': 'option', 'raw': action['raw'], 'action': action['action'],
                    'a': action['a'], 'b': action['b'], 'pair': action['pair'], 'text': action['text'],
                    'eligible': None, 'approved': None, 'reason_code': None, 'reason': None,
                    'conflicts_with': []}
        candidates.append(decision)
    return candidates


def _first_conflict(candidate, menus, left, right, protected, jumper):
    """在当前已准入名单中找出使候选组合失败的第一个对桌动作（优先组合情形）。"""
    desk = candidate['desk']
    other = 'right' if desk == 'left' else 'left'
    for item in menus[other]:
        if desk == 'left':
            state = protected_state(left, right, protected, jumper, candidate, item)
        else:
            state = protected_state(left, right, protected, jumper, item, candidate)
        if state['connected']:
            return {'desk': other, 'item': item}
    # 单桌情形（对桌原况）也可能失败。
    if desk == 'left':
        state = protected_state(left, right, protected, jumper, candidate, None)
    else:
        state = protected_state(left, right, protected, jumper, None, candidate)
    if state['connected']:
        return {'desk': other, 'item': None}
    return None


def _verify_maximal(left, right, protected, jumper, menus, candidates):
    """复核：每个被排除的有资格候选加回最终名单都会破坏安全（或本就无资格）。"""
    for desk in ('left', 'right'):
        for candidate in candidates[desk]:
            if candidate['approved']:
                continue
            if not candidate['eligible']:
                continue
            tentative = {k: list(v) for k, v in menus.items()}
            tentative[desk].append({k: candidate[k] for k in ('action', 'a', 'b', 'pair', 'text')})
            report = _check_menus(left, right, protected, jumper, tentative)
            if report['all_safe']:
                return False
    return True


def handover_protected_state(left, right, protected_pair, left_action, right_action):
    """交班截面：两笔实办已落板、固定接头已拔，复核保护对仍断开。"""
    return protected_state(left, right, protected_pair, (None, None),
                           left_action, right_action, jumper_installed=False)
