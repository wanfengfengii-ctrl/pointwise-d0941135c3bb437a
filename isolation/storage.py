"""隔离联练的库表结构与底层读取。

教师台库使用 ``iso_rounds`` / ``iso_receipts``；左、右桌端各自的独立库
使用 ``iso_desk_permits`` / ``iso_desk_actions``。同一组 schema 在每个
服务库上都幂等创建，桌端库中的教师表保持为空。
"""
import json

from board.storage import record_id
from catalog.terminals import BusinessError
from isolation.actions import validate_round_id

ISO_ROUND_SCHEMA = '''
CREATE TABLE IF NOT EXISTS iso_rounds (
    id INTEGER PRIMARY KEY,
    round_id TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL CHECK (status IN ('issued', 'completed')),
    left_board TEXT NOT NULL,
    right_board TEXT NOT NULL,
    jumper_l TEXT NOT NULL,
    jumper_r TEXT NOT NULL,
    protected_l TEXT NOT NULL,
    protected_r TEXT NOT NULL,
    left_topology TEXT NOT NULL,
    right_topology TEXT NOT NULL,
    submission TEXT NOT NULL,
    plan TEXT NOT NULL,
    unplugged INTEGER CHECK (unplugged IN (0, 1)),
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    completed_at TEXT
)'''

ISO_RECEIPT_SCHEMA = '''
CREATE TABLE IF NOT EXISTS iso_receipts (
    id INTEGER PRIMARY KEY,
    round_id TEXT NOT NULL,
    desk TEXT NOT NULL CHECK (desk IN ('left', 'right')),
    request_id TEXT NOT NULL,
    receipt_no TEXT NOT NULL UNIQUE,
    action TEXT NOT NULL,
    a TEXT NOT NULL,
    b TEXT NOT NULL,
    material TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (round_id, desk)
)'''

ISO_DESK_PERMIT_SCHEMA = '''
CREATE TABLE IF NOT EXISTS iso_desk_permits (
    id INTEGER PRIMARY KEY,
    round_id TEXT NOT NULL UNIQUE,
    desk TEXT NOT NULL CHECK (desk IN ('left', 'right')),
    board_id TEXT NOT NULL,
    permit_json TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
)'''

ISO_DESK_ACTION_SCHEMA = '''
CREATE TABLE IF NOT EXISTS iso_desk_actions (
    id INTEGER PRIMARY KEY,
    round_id TEXT NOT NULL,
    request_id TEXT NOT NULL,
    receipt_no TEXT NOT NULL UNIQUE,
    action TEXT NOT NULL,
    a TEXT NOT NULL,
    b TEXT NOT NULL,
    receipt_json TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (round_id, request_id)
)'''

ISOLATION_SCHEMAS = (ISO_ROUND_SCHEMA, ISO_RECEIPT_SCHEMA,
                      ISO_DESK_PERMIT_SCHEMA, ISO_DESK_ACTION_SCHEMA)

DESKS = ('left', 'right')
DESK_BOARD_COLUMN = {'left': 'left_board', 'right': 'right_board'}


def get_round_row(db, round_id):
    """按 R-n 原号取教师台联练行；不存在或格式非法返回 404。"""
    number = record_id(validate_round_id(round_id), 'R')
    row = db.execute('SELECT * FROM iso_rounds WHERE id=?', (number,)).fetchone()
    if row is None:
        raise BusinessError(404, f'查无联练 {round_id}。')
    return row


def parse_json_column(row, column, label):
    try:
        return json.loads(row[column])
    except (TypeError, ValueError) as error:
        raise BusinessError(500, f'联练记录 {label} 已损坏。') from error


def list_round_rows(db):
    return [dict(row) for row in db.execute(
        'SELECT * FROM iso_rounds ORDER BY id DESC')]


def get_receipt_row(db, round_id, desk):
    return db.execute('SELECT * FROM iso_receipts WHERE round_id=? AND desk=?',
                      (round_id, desk)).fetchone()


def list_receipt_rows(db, round_id):
    return {row['desk']: dict(row) for row in db.execute(
        'SELECT * FROM iso_receipts WHERE round_id=?', (round_id,))}


def get_permit_row(db, round_id):
    row = db.execute('SELECT * FROM iso_desk_permits WHERE round_id=?',
                     (validate_round_id(round_id),)).fetchone()
    if row is None:
        raise BusinessError(404, f'本桌库尚未载入联练 {round_id} 的领件。')
    return row


def get_desk_action_row(db, round_id):
    return db.execute('SELECT * FROM iso_desk_actions WHERE round_id=? ORDER BY id',
                      (validate_round_id(round_id),)).fetchone()


def list_desk_permit_rows(db):
    return [dict(row) for row in db.execute(
        'SELECT * FROM iso_desk_permits ORDER BY id DESC')]
