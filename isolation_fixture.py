"""准备联练样例的普通实板。"""
import argparse
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from rehearse import running_server, send_form


def request(base, path, fields=None, *, status=200):
    actual, result = send_form(base, path, fields)
    if actual != status:
        raise AssertionError(f"{path} 返回 {actual}，应为 {status}：{result!r}")
    return result


def seed_teacher(base):
    for bench, board in (("T01", "P01"), ("T02", "P02")):
        fields = {"bench_id": bench, "board_id": board, "instruction_id": "I-1"}
        request(base, "/boards/load", fields, status=201)
    for a, b in (("A", "B"), ("B", "E")):
        request(base, "/boards/P01/wire", {"action": "connect", "a": a, "b": b}, status=201)
    return read_teacher_boards(base)


def read_teacher_boards(base):
    return {board: request(base, f"/boards/{board}") for board in ("P01", "P02")}


def check_fixture():
    with TemporaryDirectory(prefix="bridge-isolation-") as directory, ExitStack() as desks:
        root = Path(directory)
        left, _ = desks.enter_context(running_server(root / "left.sqlite3"))
        right, _ = desks.enter_context(running_server(root / "right.sqlite3"))
        teacher_db = root / "teacher.sqlite3"
        with running_server(teacher_db, demo=True) as (teacher, _):
            boards = seed_teacher(teacher)
            seen = {board: [edge["pair"] for edge in data["actual_edges"]] for board, data in boards.items()}
            if seen != {"P01": [["A", "B"], ["B", "E"]], "P02": []}:
                raise AssertionError(f"样例实边有误：{seen!r}")
            if any(board["occupant"] is not None for board in boards.values()):
                raise AssertionError("联练样例要求两块实板空闲。")
        with running_server(teacher_db, demo=True) as (teacher, _):
            if read_teacher_boards(teacher) != boards:
                raise AssertionError("重开后，普通实板或接拆原据已变。")
        for desk in (left, right):
            if request(desk, "/boards")["boards"]:
                raise AssertionError("桌端库混入教师库板况。")
    print("样例板况：P01 接 A–B、B–E，P02 空板。两桌空库，教师重开原板况与接拆原据可查。")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed-teacher", metavar="URL", help="在已启动的新演示教师台装板")
    options = parser.parse_args()
    if options.seed_teacher is None:
        check_fixture()
        return
    target = urlsplit(options.seed_teacher)
    if (target.scheme != "http" or target.hostname != "127.0.0.1" or target.username is not None
            or target.path not in ("", "/") or target.query or target.fragment):
        parser.error("教师台须使用 127.0.0.1 的 HTTP 服务根地址。")
    seed_teacher(options.seed_teacher)
    print("已为教师台装板 P01、P02。P01 实接 A–B、B–E。")


if __name__ == "__main__":
    main()
