# 桥湾修理课验通台

社区修理课使用断电演示板讲解普通跳线。教师冻结课堂施工单，助教逐条登记实接和拆除，学员在实板稳定时登记通断读值。下一班可按原号核对当时的读值、板况和施工出处。

## 启动与核验

需要 Python 3.11，无第三方依赖。从项目目录运行。

```sh
python3 -B -m board.web --db classroom.sqlite3 --port 8000 --demo
```

浏览器访问 `http://127.0.0.1:8000`。省略 `--demo` 可从空教室开始。显式演示初始化将固定板型 `Bridge/1`、台位 `T01` 和 `T02`、施工单 `I-1` 与初始化标记一起提交。重复启用演示只打开既有记录。已有业务数据的非演示库会跳过初始化并提示，初始化失败整体回滚。

```sh
python3 -B check_project.py
python3 -B rehearse.py
```

控制台物化时提供 `check_project.py`。项目源码单独检出时也可运行 `python3 -B -m unittest discover -s tests -t .`。演示在临时库中通过 HTTP 办理，比较计划和实接预期，签出后实际拆线，重开服务按签件原号查领。

## 浏览器演练

1. 在施工单页查看 `I-1`。计划 A–B 和 B–C，所以 A–C 计划导通，A–D 和 A–E 计划断开。
2. 在接线台用 `T01`、`P01`、`I-1` 装板。登记实际接入 A–B，点开接入原号核对板内顺序。
3. 在第一个窗口进入板页的验通入口，选择 A–C 并开测。实际只接 A–B，所以开测预期断开。
4. 在第二个窗口打开同一板的接线页，尝试接入 B–C。实板独占中，页面显示冲突，板况及接拆原据不变。进入验通页也能看见原在测项。
5. 在原窗口选择断开并收测。测项合格并解占。教师点签出，记下签件原号。
6. 回到接线台按 B–A 实际拆除。按签件原号或从班末交接页查领。旧签仍列出开测时的 A–B 和原接入编号。重开服务后用同一库可按原号继续查领。

## 接口

浏览器提交 `application/x-www-form-urlencoded`。请求带 `Accept: application/json` 时返回业务记录和对应状态码，HTML 办理成功后以 303 转到结果页。写入失败时回滚，能定位的表单返回当前记录或板况。JSON 中业务错误在 `error`，可回显的当前状态在 `current`。

| 方法和路径 | 字段与用途 |
| --- | --- |
| `GET /catalog`、`GET /catalog/revisions/<model>/<revision>` | 读板型、台位和冻结修订 |
| `POST /catalog/revisions` | `model`、`revision`、空白分隔的 `terminals`、每行两个端子的 `allowed_edges` |
| `POST /catalog/benches` | `bench_id`、形如 `Bridge/1` 的 `board_type` |
| `GET /lesson`、`GET /drafts/<id>` | 打开备课页或读取已保存预览 |
| `POST /drafts/preview` | `board_type`、`class_name`、每行两个端子的 `plan_edges` 和 `measurement_pairs`。编辑已保存草单时附 `draft_id` |
| `POST /instructions/issue`、`GET /instructions/<id>` | 凭 `draft_id` 和 `edition` 确认签发，或按冻结原号复领 |
| `GET /boards`、`GET /boards/<board>`、`POST /boards/load` | 查询台位或实板，凭 `bench_id`、`board_id`、`instruction_id` 装板 |
| `POST /boards/<board>/wire`、`GET /wire/<id>` | `action` 取 `connect` 或 `disconnect`，`a`、`b` 为两个端子。成功返回本次原据与当前板况 |
| `GET /boards/<board>/measure`、`POST /boards/<board>/measure` | 查询可测点，以 `pair` 提交空格分隔的端子对开测 |
| `GET /attempts/<id>`、`POST /attempts/<id>/finish` | 查测项或提交 `reading`。`0` 断开，`1` 导通 |
| `POST /attempts/<id>/sign`、`GET /certificates/<id>` | 凭测项原号签出或按签件原号复领。签出表单无字段 |
| `GET /handover?class_name=…` | 按施工单冻结班次查询签件，独立实办分别列出 |

型号、修订号、台位号、板号、端子键使用 ASCII 字母或数字起首，后续可含点、下划线和短横线，总长 1–64。班次可使用中文。许可边和计划边可为空，测点至少一对。无向边必须连接不同已知端子，测点可选同端或孤立端子。同端导通，两端之间无路径则断开。施工计划和开测截面分别用于各自的通断计算。测项终局为 `active`、`matched` 或 `mismatch`。非法输入返回 422，独占、重复接、拆空、台位不兼容、陈旧确认、重复收测或欠测及不合格拒签返回 409，未知办理对象返回 404。重复申请已签合格项复领同号。

`samples/classroom.json` 含一套公开拓扑与原始表单动作。可对另起的空演示服务运行 `python3 -B rehearse.py --url http://127.0.0.1:8000`。也可通过 `--actions` 指定同结构动作文件。每条动作含 `path` 和表单 `fields`，省略 `fields` 时按 GET 读取。原始动作驱动逐条打印真实状态和返回记录，内置演示另行断言业务结果。
