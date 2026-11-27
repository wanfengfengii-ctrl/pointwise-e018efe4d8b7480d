# 封袋交接

先用 README.md 中的日样例签发并实压。封袋沿用两端各写本地库、经 HTTP 交接的运行方式。一个袋只装同一签发批、同一班次的实际成品。

## 签发与现场封袋

印务台 `POST /releases` 正式签发时可在原请求增加 `"delivery":"bag"`。交付方式随签发件固定。返回的完整件可直接用于现场原实压入口，之后按原签发号取得相同的件。同号改变交付方式属于冲突。省略此字段的签发和已存的 V1 签发仍走直接交件，原签发件、实压回执和已归档交件的接口与内容保持兼容。印务台收到含封袋批任务的 `POST /collections` 时应拒绝整次请求，包括该批尚未实际封袋时。

现场 `POST /bags` 接收 `bag_id`、`release_id` 和非空 `product_ids` 数组。成品号取实际实压回执的 `product_id` 原值；其他编号沿用原接口规则。印务台停开时仍可用已实压成品封袋。成功回 HTTP 200，含 `bag_id`、`release_id`、`class_id` 和 `items`，每项是该成品的原实压回执。袋号、成员和出处固定。同袋同参重投返回相同结果，即使该袋已经定案或成品已经合法再封。

同一成品最多在一个未结袋中，已签收件永久不得再封。未实压、归属不符或来自直交批的成品不得进入袋件。整袋成员符合条件才可封袋。

## 阅读班判定与退回确认

印务台 `POST /bag-decisions` 接收 `decision_id`、`class_id`、`bag_id`、`accepted`、`returned`。末两项是成品号数组，可以有一个为空，必须互斥且合起来恰好是原袋成员。所有成品号数组按集合比较，数组内的重复成品号属非法输入。每袋只可有一个正式判定号，原号同内容重投可续办或复领。

成功回 HTTP 200，含 `decision_id`、`class_id`、`bag_id`、`release_id` 和 `items`。逐件保留封袋时的实压回执，并附 `outcome`，值为 `accepted` 或 `returned`。成功后，印务台 `GET /bag-decisions/{id}` 可在现场停开或重开后独立返回同一份结果。未知判定的查询返回 404。

退回件必须在现场确认该袋的正式退回结果后才可进入下一袋，旧袋判定重投不得释放新袋内的成品。正式判定与现场确认可同次完成，也可分开。印务台 `POST /bag-decisions/{id}/confirm-return` 接受空 JSON 对象。成功回 HTTP 200，含 `decision_id` 和该判定已经确认的 `returned` 成品号数组。重复确认仍针对原袋，结果照旧。已实际完成的确认在重开后仍有效。

对端所需证据暂不可取时可回 HTTP 202，带 `status` 为 `pending`。失答或待核可按原号同参再办。请求格式错误回 400，已知的同号异参、错班、袋成员与实际不符、直接交件绕过或占用冲突回 409。拒绝不改变成品归属。

## 一次交付示例

以 `samples/day.json` 的 `day-1` 签为封袋批，现场以办理号 `A` 和 `B` 实压，得到 `copy-A` 用 q、`copy-B` 用 p。现场提交下列封袋请求。

```json
{"bag_id":"S1","release_id":"day-1","product_ids":["copy-A","copy-B"]}
```

班级在印务台提交下列判定。

```json
{"decision_id":"D1","class_id":"morning","bag_id":"S1","accepted":["copy-A"],"returned":["copy-B"]}
```

D1 失答时用原请求续办，并调用 `/bag-decisions/D1/confirm-return`。现场确认后，S2 可封 `copy-B`。此后重复提交 D1 及其退回确认，`copy-B` 仍在 S2，`copy-A` 仍归 S1 签收。以新判定号签收 S2，再停现场。按两个判定号各自查回袋号、签收件、q 或 p，以及 `front-1`、`back-1`。

## 运行与核验

保留 README.md 所列原回归及日样例。现有 `.pointwise-runtime.json` 用 `version` 1 和 `kind` 为 `cli` 的运行方式启动验证和演示脚本，两端业务仍走 HTTP。`setup` 列准备命令，`verify` 和 `demo` 各登记一条命令，命令使用参数数组。交付时让 `verify` 执行原回归并对上述封袋链路作业务断言，失败以非零状态退出。让 `demo` 以实际请求演示首袋混合判定、退回确认和第二袋签收。

`tests/http_relay.py` 提供环回 JSON 请求中继，可阻断指定请求或丢弃一次已经收到的上游成功回复。`python3 -B -m tests.http_relay` 在原直交路径自检这两种行为。