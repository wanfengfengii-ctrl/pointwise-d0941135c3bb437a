"""中央（教师台）持板守卫。

联练发单成功后，两张实板由该轮次持有：期间普通单步接拆与开测一律
409，直到两桌原执点收齐备且登记接头已拔、交班完成。守卫只依赖
``iso_rounds`` 表，可被底层接拆/测项模块安全导入，避免循环依赖。
"""
from catalog.terminals import BusinessError


def require_board_not_isolation_held(db, board_id):
    row = db.execute(
        """
        SELECT round_id FROM iso_rounds
         WHERE status = 'issued' AND (left_board = ? OR right_board = ?)
         LIMIT 1
        """,
        (board_id, board_id),
    ).fetchone()
    if row is not None:
        raise BusinessError(
            409,
            f'实板 {board_id} 正由联练 {row["round_id"]} 中央持板，'
            '交班完成前普通接拆与开测均暂停办理。',
        )


def isolation_hold_round(db, board_id):
    """返回持有该板的进行中联练号，没有则 None。"""
    row = db.execute(
        """
        SELECT round_id FROM iso_rounds
         WHERE status = 'issued' AND (left_board = ? OR right_board = ?)
         LIMIT 1
        """,
        (board_id, board_id),
    ).fetchone()
    return None if row is None else row['round_id']
