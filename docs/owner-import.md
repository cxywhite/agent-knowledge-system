# 本机维护与受限读取

命令通过受信任的本机所有者入口运行。示例中的 demo-store 是按 [快速开始](../README.md) 初始化的隔离演示库。不要把可选路径、所有者凭据或导入命令提供给远程业务 Agent。

## 首次使用与只读环境

~~~console
python -I -X utf8 -B kb.py --root demo-store diagnose
~~~

读者查询以只读句柄打开现有 writer.lock，并取得与写者相同的独占锁。读者 health 检查实际只读能力。所有者 diagnose 仍使用维护模式，要求锁文件可读写；它复用状态查询，检查身份、锁、可见范围与索引，不创建锁文件。成功时 lock 为 acquired。维护端拒绝不能用来判断读者端结果。先用固定入口 version、capabilities、schema 查安装能力，详见[入口发现](installed-capabilities.md)。

| 返回码 | 处理方式 |
| --- | --- |
| lock_access_denied | 当前入口无法以其要求的模式打开原锁文件。按角色与失败阶段核对执行上下文，不改权限或切换角色 |
| lock_unavailable | 锁文件缺失或无法打开。核实存储完整性 |
| writer_busy | 等待操作系统锁超时。先核对其他维护任务，写操作按原号查状态 |
| unavailable、storage_unavailable、missing_path | 核对指定的本地存储及当前访问范围 |
| invalid_query | 检查输入 JSON、重复字段与长度 |

只读策略下仍保留读写互斥。不能通过创建替代锁、扩大权限或跳过锁读取提交中的数据。

## 精读和证据

~~~console
python -I -X utf8 -B kb.py --root demo-store selected ID REVISION
python -I -X utf8 -B kb.py --root demo-store selected-page ID REVISION 0
python -I -X utf8 -B kb.py --root demo-store evidence ID REVISION 1
~~~

将 ID 和 REVISION 换成同一条已核验候选的完整值。每次调用重新检查可见范围、当前修订、生命周期和争议。索引结果不能授予读取权限。

- 新提交的 submit 和 import-jsonl 回执带 reading，按行号列出完整精读的 required_bytes、excess_bytes、limit 和 mode。字节数按包含末尾换行的 UTF-8 JSON 计算。预检时刻与最终记录时间可能略有差别，以实际回执为准。
- selected 一次最多 4096 字节。budget_blocked 时退出码为 2，不返回截断正文。mode 为 selected-page 时从字符偏移 0 开始，只用上一页返回的 next_offset 继续，直到 null。逐页核对编号、修订、偏移和适用条件，按顺序连接 body 并检查 total_chars。complete 仅在当前响应包含整篇正文时为 true。
- 适用条件过大时保留条件的完整性，返回 conditions_too_large。owner-read 提示由获准的本地维护者通过完整 read 核对或提出拆分修订。业务 Agent 不切换入口。review_required 或权限变化时停止，不能把不同版本的片段拼在一起。
- evidence_count 统计通过基本筛选的来源，包括未明确标注可展开的旧引用。evidence_pageable 只计可展开的来源，evidence_available 标明是否存在这类来源。旧记录不自动公开摘要。仅对经过来源审查的引用设置 agent_visible 为 true。private、不可用、受限可见性或明显含路径、地址、敏感标记的引用会被过滤。格式筛查不能取代人工或可信维护者对来源授权的核对。
- evidence 页码从 1 开始，按 next_page 继续直到 null。每页至多一段，按 ordinal 和 summary_offset 组合长摘要，summary_last 标识该摘要的末段。响应仅包含标识、摘要、可选合法 sha256 和分页信息，不读取外部来源。没有获准引用时第一页返回空数组。

## 新增一批记录

JSONL 采用 UTF-8，每行一个对象。以下两行均为合成示例。保存到新的、专用于本次演示的 records.jsonl。

~~~json
{"body":"测量前先记录初始水位。","meta":{"title":"水位基准","summary":"保存初始值","verification":"observed","evidence_refs":[{"id":"ref-1","source_id":"example","summary":"合成量杯读数","agent_visible":true}]}}
{"body":"复核每一组的观察时长。","meta":{"title":"观察窗口","summary":"区分不同测量区间"}}
~~~

~~~console
python -I -X utf8 -B kb.py --root demo-store import-jsonl --input records.jsonl --change-id demo-water-1
python -I -X utf8 -B kb.py --root demo-store import-jsonl --input records.jsonl --change-id demo-water-1 --apply
python -I -X utf8 -B kb.py --root demo-store status --change-id demo-water-1 --candidate-revision 1
~~~

1. 缺省从标准输入接收，整批最多 2 MiB、1000 条。行内只接受 body、meta 和可选的 id、actor_claim。批号和候选修订由所有者在命令行指定，候选修订默认 1。仅新增到当前所有者默认项目的本地个人空间。
2. 默认预检，全批校验通过才可提交。检查格式、证据、权限、别名、关联、编号以及同标题同正文重复项，并报告精读预算。行级错误在 detail 指出行号。预检不预留磁盘和配额。长正文允许分段读取，过长条件建议先拆分。
3. 核对预检和文件内容后使用 --apply。一次提交附带逐条编号与修订，随后单独更新一次索引。提交成功但 searchable_generation 为空时按原批号对账，已确认提交则按维护授权修复索引，不重复导入。
4. 中断或结果未知时先查原批号和候选修订。已经提交的同号同载荷返回原条目，同号内容变化返回 idempotency_conflict。记录顺序属于载荷。新指令使用新批号。保留原有单条提交、修订和迁移流程。
