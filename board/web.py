import argparse
import json
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlsplit

from board.forms import handle_load, handle_wire_event, render_board_page, render_wire_receipt
from board.loading import BOARD_SCHEMA
from board.occupancy import OCCUPANCY_SCHEMA
from board.presentation import Page, check_fields, h, link
from board.receipts import WIRE_RECEIPT_SCHEMA
from board.storage import (ensure_schema, has_demo_seed, mark_demo_seed, open_database, read_transaction,
                           write_transaction)
from board.wiring import ACTUAL_EDGE_SCHEMA
from catalog.benches import BENCH_SCHEMA, register_bench
from catalog.forms import handle_board_type, render_catalog_page
from catalog.revisions import REVISION_SCHEMA, list_revisions, register_revision
from catalog.terminals import BusinessError
from isolation.storage import ISOLATION_SCHEMAS
from isolation import web as isolation_web
from lesson.drafts import DRAFT_SCHEMA, save_draft
from lesson.forms import handle_instruction_issue, handle_preview, render_instruction_page
from lesson.issue import INSTRUCTION_SCHEMA, issue_instruction
from measurement.attempts import ATTEMPT_SCHEMA
from measurement.forms import handle_attempt_finish, handle_attempt_open, render_attempt, render_measurement_page
from signoff.forms import handle_certificate_issue, render_certificate, render_class_handover
from signoff.issue import CERTIFICATE_SCHEMA

_ROOT = Path(__file__).resolve().parents[1]
SAMPLE_PATH = _ROOT / 'samples' / 'classroom.json'
_SCHEMAS = (REVISION_SCHEMA, BENCH_SCHEMA, DRAFT_SCHEMA, INSTRUCTION_SCHEMA, BOARD_SCHEMA,
            WIRE_RECEIPT_SCHEMA, ACTUAL_EDGE_SCHEMA, ATTEMPT_SCHEMA, OCCUPANCY_SCHEMA, CERTIFICATE_SCHEMA,
            *ISOLATION_SCHEMAS)
_NAV = (('/catalog', '板型与台位'), ('/lesson', '施工单'), ('/boards', '接线台'),
        ('/isolation', '双板联练'), ('/handover', '班末交接'))


def initialize_demo(db, sample_path=SAMPLE_PATH):
    with write_transaction(db):
        if has_demo_seed(db):
            return 'existing'
        if list_revisions(db):
            return 'skipped'
        sample = json.loads(Path(sample_path).read_text(encoding='utf-8'))
        definition = register_revision(db, **sample['revision'])
        model, revision = definition['model'], definition['revision']
        for bench_id in sample['benches']:
            register_bench(db, bench_id, model, revision)
        draft = save_draft(db, model, revision, **sample['draft'])
        issue_instruction(db, draft['draft_id'], draft['edition'])
        mark_demo_seed(db)
        return 'created'


def _get(db, route, query, desk=None):
    isolation_page = isolation_web.handle_get(db, route, query, desk=desk)
    if isolation_page is not None:
        return isolation_page
    match route:
        case ():
            body = ('<p>登记教具、冻结施工单，再从接线台办理实接与验通。下课后可按原号复领。</p>'
                    '<p>双板隔离联练（教师开单、左右桌独立库载件实办、点收交班）请进入 '
                    + link('/isolation', '双板联练') + '。</p>')
            return Page('桥湾修理课验通台', body, {'pages': dict(_NAV)})
        case ('catalog',):
            return render_catalog_page(db)
        case ('catalog', 'revisions', model, revision):
            return render_catalog_page(db, target=(model, revision))
        case ('lesson',):
            return render_instruction_page(db)
        case ('drafts', number):
            return render_instruction_page(db, draft_id=number)
        case ('instructions', number):
            return render_instruction_page(db, instruction_id=number)
        case ('boards',):
            return render_board_page(db)
        case ('boards', board):
            return render_board_page(db, board)
        case ('boards', board, 'measure'):
            return render_measurement_page(db, board)
        case ('wire', receipt):
            return render_wire_receipt(db, receipt)
        case ('attempts', number):
            return render_attempt(db, number)
        case ('certificates', number):
            return render_certificate(db, number)
        case ('handover',):
            check_fields(query, (), ('class_name',))
            return render_class_handover(db, query.get('class_name', ''))
    raise BusinessError(404, '查无办理页面。')


def _post(db, route, values, desk=None):
    isolation_page = isolation_web.handle_post(db, route, values, desk=desk)
    if isolation_page is not None:
        return isolation_page
    match route:
        case ('catalog', 'revisions'):
            return handle_board_type(db, 'revision', values)
        case ('catalog', 'benches'):
            return handle_board_type(db, 'bench', values)
        case ('drafts', 'preview'):
            return handle_preview(db, values)
        case ('instructions', 'issue'):
            return handle_instruction_issue(db, values)
        case ('boards', 'load'):
            return handle_load(db, values)
        case ('boards', board, 'wire'):
            return handle_wire_event(db, board, values)
        case ('boards', board, 'measure'):
            return handle_attempt_open(db, board, values)
        case ('attempts', number, 'finish'):
            return handle_attempt_finish(db, number, values)
        case ('attempts', number, 'sign'):
            return handle_certificate_issue(db, number, values)
    raise BusinessError(404, '查无办理入口。')


def _recover(db, route, values, desk=None):
    isolation_page = isolation_web.handle_recover(db, route, values, desk=desk)
    if isolation_page is not None:
        return isolation_page
    match route:
        case ('catalog', 'revisions'):
            return render_catalog_page(db, values=values)
        case ('catalog', 'benches'):
            return render_catalog_page(db, values=values, editing='bench')
        case ('drafts', 'preview'):
            return render_instruction_page(db, draft_id=values.get('draft_id') or None, values=values)
        case ('instructions', 'issue'):
            return render_instruction_page(db, draft_id=values.get('draft_id') or None)
        case ('boards', 'load'):
            return render_board_page(db, values=values)
        case ('boards', board, 'wire'):
            return render_board_page(db, board, values=values)
        case ('boards', board, 'measure'):
            return render_measurement_page(db, board, values=values)
        case ('attempts', number, 'finish' | 'sign'):
            return render_attempt(db, number)
    return None


def _parameters(text):
    try:
        pairs = parse_qsl(text, keep_blank_values=True, strict_parsing=True, errors='strict', max_num_fields=32)
    except ValueError as error:
        raise BusinessError(422, '表单或查询编码无效。') from error
    result = dict(pairs)
    if len(pairs) != len(result):
        raise BusinessError(422, '表单或查询字段不能重复。')
    return result


def _route(target):
    try:
        parsed = urlsplit(target)
        if parsed.scheme or parsed.netloc or not parsed.path.startswith('/'):
            raise ValueError('origin path required')
        path = parsed.path.strip('/')
        return tuple(unquote(part, errors='strict') for part in path.split('/')) if path else (), parsed.query
    except ValueError as error:
        raise BusinessError(422, '请求路径无效。') from error


def _html(page):
    nav = ''.join(link(path, label) for path, label in _NAV)
    return ('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>{h(page.title)} · 桥湾修理课</title><link rel="stylesheet" href="/style.css"></head>'
            f"<body><header>{link('/', '桥湾修理课')}<nav aria-label=\"课堂办理\">{nav}</nav></header>"
            f'<main><h1>{h(page.title)}</h1>{page.body}</main></body></html>')


class LessonRequestHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self._handle(False)

    def do_POST(self):
        self._handle(True)

    def _body(self):
        if self.headers.get_content_type() != 'application/x-www-form-urlencoded':
            raise BusinessError(415, '请使用网页表单编码提交。')
        try:
            size = int(self.headers.get('Content-Length', '0'))
        except ValueError as error:
            raise BusinessError(422, '表单长度无效。') from error
        if not 0 <= size <= 65536:
            raise BusinessError(413, '表单长度超出可受理范围。')
        try:
            return _parameters(self.rfile.read(size).decode('utf-8'))
        except UnicodeError as error:
            raise BusinessError(422, '表单必须使用 UTF-8。') from error

    def _handle(self, writing):
        route, values = (), {}
        with closing(open_database(self.server.database)) as db:
            try:
                route, query = _route(self.path)
                if not writing and route == ('style.css',):
                    self._send(200, 'text/css; charset=utf-8', (_ROOT / 'style.css').read_bytes())
                    return
                if writing:
                    values = self._body()
                    with write_transaction(db):
                        page = _post(db, route, values, getattr(self.server, 'desk', None))
                else:
                    with read_transaction(db):
                        page = _get(db, route, _parameters(query), getattr(self.server, 'desk', None))
            except BusinessError as error:
                page = self._error_page(db, error, route, values, writing)
        if 'application/json' in self.headers.get('Accept', ''):
            self._send(page.status, 'application/json; charset=utf-8',
                       json.dumps(page.data, ensure_ascii=False).encode('utf-8'), page.location)
        elif writing and page.location:
            self._send(303, 'text/html; charset=utf-8', b'', page.location)
        else:
            self._send(page.status, 'text/html; charset=utf-8', _html(page).encode('utf-8'))

    def _error_page(self, db, error, route, values, writing):
        current = None
        if writing:
            try:
                with read_transaction(db):
                    current = _recover(db, route, values, getattr(self.server, 'desk', None))
            except BusinessError:
                pass
        message = f'<p class="error" role="alert">{h(error)}</p>'
        data = {'error': {'message': str(error)}}
        if current is not None:
            data['current'] = current.data
            return Page(current.title, message + current.body, data, error.status)
        return Page('办理未完成', message, data, error.status)

    def _send(self, status, content_type, content, location=''):
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(content)))
        if location:
            self.send_header('Location', location)
        self.end_headers()
        self.wfile.write(content)

    def log_message(self, format, *args):
        if self.server.log_requests:
            super().log_message(format, *args)


def make_server(database, host='127.0.0.1', port=8000, *, demo=False, log_requests=False, desk=None):
    if desk is not None and desk not in ('left', 'right'):
        raise ValueError('desk 只能是 left 或 right')
    with closing(open_database(database)) as db:
        ensure_schema(db, _SCHEMAS)
        seed_state = initialize_demo(db) if demo else None
    server = ThreadingHTTPServer((host, port), LessonRequestHandler)
    server.database = database
    server.desk = desk
    server.seed_state = seed_state
    server.log_requests = log_requests
    return server


def main():
    parser = argparse.ArgumentParser(description='启动桥湾修理课验通台')
    parser.add_argument('--db', default='classroom.sqlite3', type=Path)
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', default=8000, type=int)
    parser.add_argument('--desk', choices=('left', 'right'), default=None,
                        help='固定桌位：left 或 right；省略时为教师台库')
    parser.add_argument('--demo', action='store_true', help='为新库显式初始化演示数据')
    options = parser.parse_args()
    with make_server(options.db, options.host, options.port, demo=options.demo,
                     log_requests=True, desk=options.desk) as server:
        messages = {'created': '已初始化演示库。', 'existing': '已打开原演示库。',
                    'skipped': '已有课堂数据，跳过演示初始化。'}
        if server.seed_state:
            print(messages[server.seed_state], flush=True)
        host, port = server.server_address
        role = f'（{options.desk} 桌端库）' if options.desk else '（教师台）'
        print(f'课堂入口{role} http://{host}:{port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
