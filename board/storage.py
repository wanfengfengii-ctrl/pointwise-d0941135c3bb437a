import re
import sqlite3
from contextlib import contextmanager

from catalog.terminals import BusinessError

_DEMO_SCHEMA = '''
CREATE TABLE IF NOT EXISTS classroom_flags (
    name TEXT PRIMARY KEY NOT NULL
)'''


def open_database(path):
    db = sqlite3.connect(path, isolation_level=None, timeout=5)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys = ON')
    return db


@contextmanager
def _transaction(db, begin):
    db.execute(begin)
    try:
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise


def read_transaction(db):
    return _transaction(db, 'BEGIN')


def write_transaction(db):
    return _transaction(db, 'BEGIN IMMEDIATE')


def ensure_schema(db, schemas):
    with write_transaction(db):
        for schema in (*schemas, _DEMO_SCHEMA):
            db.execute(schema)


def has_demo_seed(db):
    return db.execute("SELECT 1 FROM classroom_flags WHERE name='demo_seed'").fetchone() is not None


def mark_demo_seed(db):
    db.execute("INSERT INTO classroom_flags VALUES ('demo_seed')")


def public_id(prefix, number):
    return f'{prefix}-{number}'


def record_id(value, prefix):
    if not isinstance(value, str) or re.fullmatch(rf'{prefix}-[1-9][0-9]{{0,18}}', value) is None:
        raise BusinessError(404, '查无此原号。')
    number = int(value[2:])
    if number > 2**63 - 1:
        raise BusinessError(404, '查无此原号。')
    return number
