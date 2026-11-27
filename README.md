# 榆桥社区触读印务室

印务室为阅读班制作双面触读讲义。教师交来版样和班次任务，机务员交来已经压好正面的纸。值班员校样后签发整批背压，现场机务员可在印务台停开期间办理。交件员按实际成品给班级领取，后来仍可凭交件号核对原纸和原版。

## 运行

需要 Python 3.11 标准库。通过控制台物化后的项目根目录运行完整回归和日样例。

```sh
python3 -B check_project.py
python3 -B demo.py
```

也可用 `python3 -B -m unittest discover -v` 直接查看全部测试。demo 自行启动两个环回 HTTP 服务，使用临时目录中的两份 SQLite 库，签发封袋批、停开印务台实压并封首袋，恢复后作混合判定、确认退回、封第二袋，再重开两端按判定号取回原纸与固定前后版次。`python3 -B -m tests.http_relay` 自检中继的阻断与丢包行为。

分别在两个终端启动日常服务。

```sh
python3 -B -m press.service --db press.sqlite --port 8111
python3 -B -m dispatch.service --db office.sqlite --port 8110 --press-db press.sqlite --press-url http://127.0.0.1:8111
```

两个服务只监听 `127.0.0.1`。首次启动印务台时，通过同一业务校验和一次样例事务载入 `samples/materials.json`。现场启动建立本库结构。使用原库重开保留用户登记、现行版次、已签批次、实际成品和交件归档。印务台 `--press-db` 指向现场库，供本机只读定位办理号，实际取证使用 `--press-url` 上的回执入口。

## 印务台 JSON 接口

编号由 1 至 80 个 ASCII 字母、数字、点、下划线或连字符组成，以字母或数字起首。请求提交 JSON 对象。下列数据覆盖同一班两个任务的校样、实压和交件。

- `POST /proofs` 保存具名固定修订，回包含原版号、方向、幅面与具名压区。例如 `{"edition":"reading-back","revision":"back-1","direction":0,"size":[3,2],"zones":{"a":[[0,0]],"b":[[1,0]],"empty":[]}}`。同版号同内容可重送，新增合法同名版次推进现行指向。通过 `GET /proofs/{revision}` 取固定版次，通过 `GET /proofs/current/{edition}` 读现行版。
- `POST /papers` 登记实际原纸。例如 `{"paper_id":"q","front_revision":"front-1","direction":1,"size":[2,3],"available":[[0,2]]}`。`GET /papers/q` 返回原纸、固定正面来源、原始可用格及换算后的 `basis_size`、`basis_cells`。同文纸使用不同原纸号。
- `POST /releases` 使用 `samples/day.json` 中的请求签发。改 `action` 为 `preview` 并省略 `release_id` 可只校样。校样回包按任务列 `tasks`、`candidates`、`rejections`。任务明确填写 `front_revision` 和 `zone`，背版用 `back_revision` 指定固定版次，或用 `back_edition` 在本次解析现行版。正式签发成功返回可交给现场的完整 V1 JSON 件，之后 `GET /releases/{release_id}` 可按号重取。用同号、同一冻结内容重送签发得到原有结果。

左上为原点，`size` 按宽、高填，格按列 `x`、行 `y` 填。`direction` 是顺时针四分之一转的次数。转 1、2、3 次分别映射为 `(H-1-y,x)`、`(W-1-x,H-1-y)`、`(y,W-1-x)`，奇数次交换宽高。每个坐标先在其本地幅面内校验，各具名区内格按集合计，空区 `[]` 合法。任务和纸统一到同一纸面基准后，正面固定来源相同、幅面相容且纸的可用格包含任务所需格才入候选。样例中 q 的 `(0,2)` 转到 `(0,0)`，p 还有 `(1,0)`，所以 A 可用 p 或 q，B 只可用 p。值班员确认可以分给每个任务一张不同的合格纸后才签发。

## 现场实压

`POST /impressions` 提交 `operation`、`task_id` 及 `paper_id`。省略 `paper_id` 或填 `null` 表示自动选择。首次随请求传 `release`，值为正式签发返回的完整 JSON 件。以后可用 `release_id` 引用已经接纳的原件，例如 `{"operation":"a","task_id":"A","release_id":"day-1","paper_id":"q"}`。已接纳的原件在现场库存留，拒绝一笔具体纸张选择后，仍可仅凭签发号改选。

指定纸须合格、未实压且能给其余未办任务留下完整配法。自动选择按纸号试取首张满足相同条件的纸。每次实际提交同时固定办理号、任务、实际纸、成品号及实压次序。现场已写入的成品可通过 `GET /impressions/{operation}` 查回，也可同办理号同参重送 POST。自动与指定属于不同请求参数。同号同参可将原冻结件改用等价的已收签发号表示。

## 封袋交接

正式签发时在原请求加 `"delivery":"bag"` 即得封袋批；签发的完整件多出 `delivery` 字段，交付方式随签发号固定。省略该字段或已存的 V1 直交件不带此字段，仍走原直接交件。同号改变交付方式回 409。

现场 `POST /bags` 收 `bag_id`、`release_id` 与非空 `product_ids`（取实压回执的 `product_id` 原值），印务台停开时也能封。成功回袋号、班次、签发放和每件原实压回执；同袋同参重投结果照旧。同一成品最多在一个未结袋中；已签收件不得再封；未实压、归属不符或来自直交批的成品拒绝。`GET /bags/{bag_id}` 按袋号取回。

班级在印务台 `POST /bag-decisions` 对整袋一次定案，`accepted` 与 `returned` 互斥且合起来恰为原袋成员，每袋只有一个正式判定号。回包逐件保留封袋回执并附 `outcome`；`GET /bag-decisions/{id}` 按判定号独立返回，现场停开时仍可查。退回件须 `POST /bag-decisions/{id}/confirm-return`（空 JSON）后现场确认，才可再封进下一袋；旧判定或确认迟到重投不得释放已进新袋的成品。封袋批不得走直接交件，`POST /collections` 遇到封袋批任务整次拒绝。

对端取证不可得时回 202 `pending`，按原号同参续办。详见 BAGS.md。

## 核回与交件

`POST /collections` 例子如下。

```json
{
  "collection_id": "take-1",
  "class_id": "morning",
  "tasks": [
    {"release_id": "day-1", "task_id": "A"},
    {"release_id": "day-1", "task_id": "B"}
  ]
}
```

全部所请求任务均查得归属相符的实际回执时，保存整张交件单，回包 `status` 为 `collected`，附实际成品、办理号、任务、原纸及固定前后版次。缺少可核回执时返回 HTTP 202、`status: pending` 及待核任务，交件数保持原值。成功交件可用 `GET /collections/take-1` 或同号同班同一任务集合复领。改版、重开或现场暂时停开期间，原单仍按归档读取。

正常读取和办成的请求返回 HTTP 200。JSON、幅面、方向、坐标或缺少必要字段错误返回 400。未知版号、纸号、签发号、任务、办理号或交件号返回 404。编号异件、班次不符、纸向与正面冲突、无法整批配纸、不安全的指定纸及成品已交等返回 409。错误体有 `error` 和 `message`。坏修订不改变旧现行版，无配法不留正式签发，压印拒绝不留新实压或成功回执。现场服务提交后失答，已经背压的纸保持消费，原号用于查实。

本服务模拟单台现场机的一批讲义生产。现场库对原纸保持一次背压约束。现场接收同一印务室交付的冻结件，校验结构、引用及同号一致性。纸张的跨批分配协调、真实设备控制和图形生成在业务范围外。
