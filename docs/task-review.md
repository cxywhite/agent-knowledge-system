# 任务级证据核对与阅读预算

2026-12-24 · 本地可选 Python 接口 · 日常检索协议见 [agents.md](agents.md)

适用于已获授权的静态证据。先按必要事实判断能回答到哪一步，再把可迁移的方法作为独立线索返回。所有模块只处理调用方提交的内存数据，未自动接入日用入口。

~~~text
已过滤的词法候选与向量候选
    ↓  合并、可选重排
首条证据 → 已知事实、争议、关键缺项
    ↓  查阅预算允许且有补充价值
补读一条 → 更新逐项判断 → 精简返回
    └─ 另行探索 → 跨领域方法、适用差异、验证办法
~~~

## 接入方式

1. 在受信宿主核对读者、项目、任务分支、用途、授权代次与快照。先排除越权、失效、已知争议和非当前修订，应用必要词。历史回放只保留提问时已可用且现在仍获准的资料。每个片段有唯一逻辑编号，不能把路径当编号。已知争议必须在调用前向用户说明，不能简单丢掉反证。索引不完整时停止判断。
2. [reading_order.py](../src/agent_knowledge/search/reading_order.py) 的 `merge_rankings` 合并两路候选，`reading_order` 可按原顺序、充分分或借鉴分排列。分数键为片段编号与修订，值为两个独立分数的元组。缺分保留，原序打破平局。模型不可用时传空评分。只在同一次获准快照中使用评分。
3. [task_review.py](../src/agent_knowledge/search/task_review.py) 的 `review_task` 接收按顺序排列的 Entry、必要事实、当前上下文和受信加载函数。调用方负责标注事实、单位、适用条件与独立实验组。每条观测必须绑定原文摘要、来源和片段。模型与索引提示只决定阅读顺序。
4. 阅读上限默认两条，可将 budget 设为 1。补查优先覆盖最多缺失项。同原件多个片段只能贡献同一个实验来源。minimum_studies 大于 1 时，每个独立实验都必须覆盖该结论的全部必要项。发现反例或冲突就停，保留正反引用。未读资料中的争议需由宿主的争议索引或独立核查发现。
5. 有 Token 上限时，先用 [reading_budget.plan](../src/agent_knowledge/search/reading_budget.py) 预留正文额度。第一轮先给 `review_task` 一条，第二轮只传计划内的片段，使用仍获准的首条快照，避免重复读取。两轮采用相同首条和原排序，二次调用只传已选清单，避免再次重排。Token 预算与片段上限分别生效。
6. [transfer.discover](../src/agent_knowledge/search/transfer.py) 在小范围获准片段中按已审阅的多组短语发现共同机制。满足观测条件且领域不同才提出一条假设。方法、差异和验证办法由规则作者给出。它不会采信事实、生成新规则或触发实验。
7. [outcome_cost.summarize_outcomes](../src/agent_knowledge/metrics/outcome_cost.py) 接收宿主核验后的任务、请求与结果回执。一次成功按任务去重。计入失败及重试。反馈不完整、撤回、冲突、调用量不齐或零成功时不报均值。外部 API 与本地模型分别统计。回执细节见[反馈溯源](trace.md)。

## 宿主调用示意

下列名称来自受信适配器。调用方在交付前再确认授权与快照，不能从正文或模型输出接收权限。

~~~python
from agent_knowledge.search.reading_order import merge_rankings, reading_order
from agent_knowledge.search.task_review import review_task

refs = merge_rankings(lexical, vector, allowed=allowed)
ordered = reading_order(refs, allowed=allowed, scores=scores, mode="support")
result = review_task(
    scope=scope, current=current, entries=[catalog[k] for k in ordered],
    load=load, requirements=claims, subject=subject, conditions=conditions,
    index_complete=complete, minimum_studies=1, budget=2,
)
~~~

- current() 每次返回当前 Scope，撤权时返回 None。快照或用途变化必须重新判定。此接口没有跨会话缓存，不保存查询。
- Entry.ref 为片段编号与来源修订。Entry.stamp 使用 [fingerprint](../src/agent_knowledge/records/table_evidence.py) 绑定完整 Evidence。Entry.covers 为能帮助定位的事实键元组。load(ref) 在读取前核权，返回 Evidence 及已核查的观测列表，每项带 excerpt_stamp。程序校验绑定，观测与原文的一致性仍需调用方核对。
- claims 按结论列出各项必要事实及预期值。先统一单位再比较。独立来源映射由宿主审核。缺少现场证据时保留方法或问题，不能把作者报告转成现场实测。
- 默认交付 brief 里的动作、一个带引用的读数、一处缺口和全部争议。stop 描述停止原因。按需展开 details 查看各事实、不同版本的出处和未决反例。不要直接转发整个内部结果。出现 PermissionError 时停止交付，出现 index_not_complete 时恢复可见索引再判断。
- plan 的 costs 给出每片正文用同一分词器测得的独立开销。先扣除提示、格式、模型和其他上下文开销。首条超限时返回 oversize，改用获准分页或人工核对。实际拼接后再次按目标模型分词。词语覆盖只是预算实验的替代指标，精确补查优先使用结构化事实缺口。

## 验证和回退

仓库的内存测试覆盖输入限制、授权变化、反例、同源复用、阅读预算、方法隔离和结果去重。效果评估使用独立验收目录内获准的真实资料。出现错误时停止调用这些可选接口，继续使用原有 lookup 与 selected。无需迁移任何数据。
