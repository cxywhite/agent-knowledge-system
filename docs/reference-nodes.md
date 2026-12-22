# 文档引用、按需提炼和反馈复核

## 一份原件多个入口

本机所有者先选择获准读取的 UTF-8 文本或 Markdown，审查标题、简介和章节位置。正文只留在原项目。每个独立问题建立一条 reference 记录。同一问题的其他问法放在 question_aliases，术语放在 tags。默认可以从总览和常用章节开始，遇到未覆盖的问题再补充。

下面的示例只使用合成数据。在受信任的本地程序中使用本项目的 src 导入路径。

~~~python
import uuid
from agent_knowledge.records.references import prepare, bind

rows, manifest = prepare(
    b"Demo\nQueue delay\nTransport cost\n",
    source=str(uuid.uuid4()), edition=str(uuid.uuid4()),
    topic="performance/latency", scope="Synthetic design",
    sections=[
        dict(key="queue", first=2, last=2, title="Queue delay",
             summary="Measure time before dispatch.", aliases=["Why wait?"], tags=["queue"]),
        dict(key="transfer", first=3, last=3, title="Transfer cost",
             summary="Measure delivery time.", aliases=["How long to copy?"], tags=["transport"]),
    ])
~~~

1. 每份文档分配一个随机 source，原件新版本使用新 edition。保留这两个编号。每个 key 在原件内唯一，跨版本保持稳定。行号从 1 开始，两端包含。记录可共享同一段原文。当前单份输入最多 8 MiB，一批最多 100 个入口。
2. 本地单独保存 manifest、获准的确切原件绑定及内容校验值。请求不携带路径。rows 仅包含逻辑引用、发现字段和简短提要，仍须单独做隐私审阅。不要从正文提取授权。
3. 首次收录按 [本机批量流程](owner-import.md) 将 rows 每行编码为一条 JSON。统一预检，授权后提交。用 bind(manifest, receipt["entries"]) 固定回执中的各项修订。丢失回执只按原批号查状态。更新已有 key 使用带原修订的 revise，避免反复新增。旧绑定在原件变化后停止供文，维护者复核并保存新版本绑定。
4. 先 lookup 和 selected。候选混杂且明确需要某个术语时，将该术语放入 must 再查一次。如果只是换了问法，补别名。需要查看原文时，受信任的本机程序调用 [read_page](../src/agent_knowledge/records/references.py)，逐页检查本机授权、当前可见修订及原件摘要。仅按前一页 next_offset 续读。当前页最多 4096 字节。段落只作参考，敏感原文不得直接转发。
5. request 仅生成带操作号的逻辑请求。跨节点需由独立受信任的路由和所有者核验身份、权限及允许交付的内容。只传已审阅摘要，文件另走受限数据通道。此模块没有网络、自动发现或授权能力。同一原件多个入口只算一个来源。

## 什么时候请 Agent 参与

[父索引规划](../src/agent_knowledge/catalog/summary_plan.py) 接收已授权的直接子目录快照。plan_batch 按同一父项的最新完整快照合并。默认只列目录。调用方可补充同一可见范围内经审阅的直接子项摘要，不传整篇正文。visibility_digest 必须区分存储、空间和实际读者权限。

- 只有需要语义概括时才设置 agent_available。缺少 Agent 仍可浏览。缓存由调用方维护，使用 reuse_key 复用同范围同内容的已审阅摘要。cache_key 另绑定当前目录版本，旧候选不能直接提交。
- validate_candidate 校验当前版本和逐项覆盖。语义是否准确仍需审阅。目录发生无关编辑时可复用文本，并按新快照重新检查。
- distillation_advice 只对同一修订、同类数据的有效采用计数，默认三个独立任务后建议提炼，阈值可调。点击、浏览、无回执和已撤回的采用不算。独立结论要保留适用条件、反例、原件版本和章节。该建议不会写入知识库。

## 反馈复核

[反馈入口](../scripts/feedback.py) 从标准输入读取最多 64 KiB 的一份脱敏 JSON。初始示例使用合成提交号。

~~~powershell
'{"schema":"improvement/1","feedback_id":"case-1","base_commit":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","events":[]}' | python -I -X utf8 -B scripts/feedback.py
~~~

输出 stage、status 和下一步 required_evidence。以只追加方式在本机保留事实和回执，按模板填写实际结果，再提交完整历史。成功用 success。失败仅在基本字段外添加 receipt_id，返回 blocked。结果未知用 unknown，保留原操作号并先对账。完整示例见[合成回归用例](../tests/test_improvement.py)。

复现 → Agent 诊断和比较方案 → 同样本对照与反例 → 全量回归 → 核对授权 → 发布 → 同一提交的 CI → 关单 → 经验回存。

程序仅检查证据字段和顺序，不验证外部回执真伪，不执行命令、调用模型、写库或发布。禁止用合成事件代替实际验收。

## 方法来源

- [Azure AI Search](https://learn.microsoft.com/en-us/azure/search/search-how-to-define-index-projections) 和 [LangChain](https://reference.langchain.com/python/langchain-classic/retrievers/parent_document_retriever/ParentDocumentRetriever) 的一对多关联、精确回取。这里沿用本地词法索引。
- [PageIndex](https://pageindex.ai/docs/tutorials/tree-search) 的分层导航。日常检索优先使用目录和必要词。
- [Superpowers 排障](https://github.com/obra/superpowers/blob/main/skills/systematic-debugging/SKILL.md) 与[完成前验证](https://github.com/obra/superpowers/blob/main/skills/verification-before-completion/SKILL.md) 的复现、单变量验证与验收原则。未引入第三方运行依赖。
