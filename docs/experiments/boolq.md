# BoolQ · 60 条原文的读回验收

[实验目录](README.md) · [结果数据](summary.json) · [验收程序](../../scripts/check_real.py)

**60 条正文逐条读回，全部与原文一致。** 用公开的真实问题作标题、配套段落作正文，可以直接核对知识库写入和读取的内容。这里检查存取完整性，不给问题的答案打分。

## 运行结果

2026-12-25 在 Windows、Python 3.12.10 上运行[源码版本 87a8196](https://github.com/cxywhite/agent-knowledge-system/tree/87a81963719fa7a4fe4d3141ec81780457f8ae35)的原始验收入口。未改动运行代码。

| 检查 | 单次实测 | 核验方法 |
| --- | --- | --- |
| 批量归档 | 60 条提交，60 条匹配 | 每页最多 20 条，共 3 页，逐条检查正文摘要、当前修订和索引 |
| 正文精读 | 60 条全部还原，正文分页接口调用 2 次 | 通过打包后的读者入口读取，分页时按偏移拼接，逐字比较原段落 |
| 证据显示 | 52 条证据可分页，8 条经可见性规则过滤 | 导入预览和回执一致。证据摘要的可见性与正文完整性分开检查 |
| 只读保护 | 预览、核验前后文件摘要一致，写入尝试被拒绝 | 核验存储文件集合及摘要，拒绝原因是 `read_only_storage` |
| 更新期间读写 | 新增一条记录，12 次并发读取均返回 `review` | 更新后继续使用旧游标，返回 `generation_changed`，提示重新核对批次 |

单次运行中，3 页批量核验用时 2.26 秒，逐条精读共用时 115.07 秒。前者核对摘要，后者反复启动读者进程并读取全文，计时均包含相应的进程开销。要确认一批记录是否完整入库，可以先批量核验，再按需精读。

## 在隔离目录复现

从仓库根目录执行，使用 Python 3.12。第一步联网下载[公开 BoolQ 压缩包](https://dl.fbaipublicfiles.com/glue/superglue/data/v2/BoolQ.zip)并校验解压后的验证集。已有校验通过的文件可跳过第一步。输出文件和结果目录均需位于源码目录外，使用尚未占用的名称。

~~~console
python -I -X utf8 -B scripts/fetch_real.py --output ../boolq-validation.jsonl
python -I -X utf8 -B scripts/check_real.py --data ../boolq-validation.jsonl --output ../boolq-check-01
~~~

第二步离线运行。看到 `imported`、`verified` 都为 60，`read_only_write_refused` 为 `true` 后，可在输出目录的 `acceptance.json` 核对各项计数。保留本次结果，再次运行时更换输出目录。[GitHub Actions](../../.github/workflows/tests.yml) 使用相同的入口。

**取样方法**　[下载脚本](../../scripts/fetch_real.py)固定了 `BoolQ/val.jsonl` 的 SHA-256。3,270 行中，选取正文不超过 5,000 字符、问题可打印且不超过 240 字符的记录。单列 UTF-8 正文字节数最长的一条，再从其余记录按原顺序取前 59 条，以覆盖长文分页。复现后请把原始问题、运行记录和测试库留在本地。
