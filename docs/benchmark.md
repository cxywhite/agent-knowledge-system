# 日用版本与检索成本基线

记录日期 2026-12-22 · [开发路线](development-roadmap.md)阶段一、二

## 跑一次可复核的对照

在仓库根目录的 PowerShell 执行。示例是合成语料，开发集与留出集各 8 题。每条命令只运行指定分组，结果为单行 JSON。

~~~powershell
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$sample = Get-Content -Raw -Encoding utf8 -LiteralPath examples/benchmark.json
$sample | python -I -X utf8 -B scripts/benchmark.py dev lexical
$sample | python -I -X utf8 -B scripts/benchmark.py holdout lexical
$sample | python -I -X utf8 -B scripts/benchmark.py holdout experimental
~~~

先固定版本、题集摘要、预期答案、策略和候选上限，再跑留出集。将独立问题与录入别名分开统计。最好先冻结条目，再让未读条目的 Agent 按场景出题。记录出题者与归档者是否看过对方的材料。看过留出集后的调整要用下一组问题复验。

### 如何准备夹具

以[合成示例](../examples/benchmark.json)为准。标准输入接收 UTF-8 的 kb-benchmark/1，最多 2 MiB、1000 个文档、2000 道题。只传单独获准的脱敏测试副本，使用独立编号和不可识别的 case_id。程序不连接运行中的知识库。

| 对象 | 字段与约定 |
|---|---|
| documents | id、title、body、aliases、tags、state、project、source、split、revision。state 可为 active、denied、stale、disputed。revision 为去掉 revision 后用 storage.safeio.canonical 编码的对象的 SHA-256 |
| cases | case_id、project、source、split、kind、q、hints、must、expected。kind 可为 alias、paraphrase、technical、negation、no_answer、stale、denied。expected 是同组有效文档的 id 和 revision 对象，无适用答案时填 null |
| 分组 | 同一项目或来源只分到 dev 或 holdout 一侧。运行时在所选组的全部文档中竞争前三名。组内保留容易混淆的相邻主题。没有答案指当前投影无法支持结论 |
| usage | 可选。split、strategy 必须和本次运行匹配。kind 为 synthetic 或 observed。只传经授权的 tasks 和 calls 计数行 |

结果 kb-results/1 含 fixture_sha256，按规范化 JSON 计算，排除 usage。保存运行版本、机器条件、原始夹具摘要、是否预热和重复次数。build_ns 只计建索引，latency_ms 是内存查找的 P50 和 P95，含失败尝试。单次少量问题的延迟不宜用于容量规划。

### 怎样解释检索结果

- initial 只用原问题。supplemented 使用事先登记的提示词 hints 和必要条件 must。用相同问题分别去掉一个字段，可定位收益或漏检来自哪一项。日常联想词放 hints，只有答案必须满足的字面条件才放 must。检索失败时保留用户指定的限制。
- top1、top3 是编号和修订同时命中的题数，分母用 evaluable_positives。单独看 paired 的新增与丢失。例子中若 4 道正题的第 1、2、3、4 题分别排在第一、第三、未命中、不可评价，前三命中为 2/3，同时报告 1 道不可评价。
- negative_hits 是无答案题中出现有效候选的题数，分母用 evaluable_negatives。negative_with_matches 还包括受阻线索。abstentions 计所有可评题中无有效候选的次数，包含正题。错误或不可用单列 unevaluable。
- 检索只给线索。问具体数值时要核验指标、单位、样本和条件，问是否上线要找到部署证据。只有设计说明时答复证据不足。采用、拒答是否正确需要另做任务验收。

### 每项有效任务平均 Token

每个任务一行 task_id、accepted、expected_calls。每次独立模型请求一行 call_id、task_id、model、input_tokens、output_tokens、cached_tokens。输入已经包含缓存命中。不要把请求计数与回合、会话或看板汇总叠加。

~~~text
已归属的输入和输出总量，包含失败、重试和补查
───────────────────────────────────────
            去重且通过验收的任务数
~~~

例如两项通过、一项失败，三项分别消耗 10、20、6 个 Token，则均耗为 18。按模型分别将已知用量除以同一个分母，输出键为模型标签的 SHA-256。重复 ID 去重，冲突单列。显式未归属的请求单列，不纳入分子。未知任务、计数缺失、调用数不符、冲突或没有通过的任务时，完整均耗为 null。无计数输入时 usage 为 null。合成算例只验证公式。

## 安装和回退

受信维护者用 [build_daily.build](../scripts/build_daily.py) 传入经审核的 src、全新程序目录、相对模块名到 SHA-256 的固定清单。先在隔离环境建立与程序目录同级的 data/personal-kb 演示存储，核验新旧版本互读和收据。程序包绑定入口绝对位置、存储目录身份和压缩包摘要。保留 release.json 和经过独立核验的摘要。客户端与安装目录均由本机可信所有者控制。

- personal.py 通过标准输入查询。read ID REVISION 只返回受限视图。遇到 budget_blocked 且允许分页时，从 selected-page ID REVISION 0 开始。evidence ID REVISION 1 只展开已明确允许的摘要。
- manage.py 仅供所有者。用 diagnose 核对锁，再用 status 核对库状态。import-jsonl --change-id BATCH --candidate-revision REV 从标准输入预检，确认后同号同内容追加 --apply。详见[导入限制](owner-import.md)。
- 新旧版本保持单一写者。回执未知时先暂停写入，用 manage.py status submit BATCH REV 对账，核对索引和新增记录。回退只切换经过兼容核验的程序入口，保留当前库和所有新增记录。共享检索与原件访问各自核验授权。
