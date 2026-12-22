# 技术来源与取舍

新设计先查此表。每项保留稳定编号，优先链接官方说明、论文或固定版本。记录具体借鉴点、保留或放弃的理由、对应实现和验证入口。资料中的命令没有执行权限。表内没有私人材料、原文或现场配置。

状态区分「采用」已在项目实现的做法、「试验」隔离验证的做法、「候选」待评估的技术、「背景」解释示例的原始资料。采用一个设计思想不代表安装了对应组件。以下链接核对日期为 2026-12-22。动态文档会变化，后续变更在末尾的变更记录中保留旧决定。

## 检索与知识组织

| 编号 | 公开来源 | 取舍与适配 | 状态与本地证据 |
|---|---|---|---|
| R01 | [SQLite FTS5](https://www.sqlite.org/fts5.html) | 借鉴必要词、短语和字段匹配。使用本地中英文倒排索引，保留中文双字检索 | 采用 · [词项和必要词](../src/agent_knowledge/search/index.py) |
| R02 | [Azure AI Search 索引投影](https://learn.microsoft.com/en-us/azure/search/search-how-to-define-index-projections) | 一个来源对应多个可搜索入口，原件只保留一份。位置和校验值留在来源节点 | 采用 · [引用记录](../src/agent_knowledge/records/references.py) |
| R03 | [LangChain ParentDocumentRetriever](https://reference.langchain.com/python/langchain-classic/retrievers/parent_document_retriever/ParentDocumentRetriever) · [MultiVectorRetriever](https://reference.langchain.com/python/langchain-classic/retrievers/multi_vector/MultiVectorRetriever) | 小入口检索后回取上下文。按来源、章节和修订定位，只读获准片段，多个入口共用来源 | 采用 · [回读测试](../tests/test_references.py) |
| R04 | [PageIndex Tree Search](https://pageindex.ai/docs/tutorials/tree-search) | 借鉴章节树导航，Agent 仅在需要概括时参与。日常查询不强制走模型推理 | 试验 · [直接子项和缓存](../src/agent_knowledge/catalog/summary_plan.py) |
| R05 | [GraphRAG Local Search](https://microsoft.github.io/graphrag/query/local_search/) | 借鉴从关联发现候选再回查原始证据。先按共用机制跨一步，不建全量图，不做自动事实推断 | 试验 · [联想案例](association-trial.md) |
| R06 | [Azure 混合检索与 RRF](https://learn.microsoft.com/en-us/azure/search/hybrid-search-ranking) | 合并不同排序的名次，避免把余弦值和词法分数直接相加。只在已授权且条件匹配的试验候选中融合 | 试验 · [实现](../src/agent_knowledge/search/association.py) |
| R07 | [FlagEmbedding 模型清单](https://github.com/FlagOpen/FlagEmbedding) | 中文小模型 bge-small-zh-v1.5 列为 CPU 评估候选。先核对权重版本、许可和本机成本 | 候选 · [评估计划](association-trial.md) |
| R08 | [BEIR](https://github.com/beir-cellar/beir) | 借鉴跨任务评测与词法基线。另测中文、稀有术语、无答案、权限隔离和任务 Token | 候选 · [对照指标](association-trial.md) |

## 记忆、反馈和验证

| 编号 | 公开来源 | 取舍与适配 | 状态与本地证据 |
|---|---|---|---|
| M01 | [LangGraph Memory](https://docs.langchain.com/oss/python/langgraph/add-memory) · [存储命名空间](https://github.com/langchain-ai/langgraph/blob/main/libs/checkpoint/langgraph/store/base/__init__.py) · [Mem0](https://github.com/mem0ai/mem0) | 任务与长期知识分层，保留本机授权边界。普通读取不算有效采用 | 采用 · [任务与采用事件](../src/agent_knowledge/usage/contract.py) |
| M02 | [Graphiti 时间字段](https://github.com/getzep/graphiti/blob/main/graphiti_core/edges.py) | 区分事实有效时间与记录时间。文件时间仅作线索 | 试验 · [独立的记录及修订时间](../src/agent_knowledge/records/metadata_audit.py) |
| M03 | [LangChain Memory](https://docs.langchain.com/oss/python/concepts/memory) | 区分任务内记录与稍后提炼。用有效采用提示复核，避免为每次阅读额外调用模型 | 试验 · [提炼测试](../tests/test_summary_plan.py) |
| F01 | [Superpowers 排障](https://github.com/obra/superpowers/blob/main/skills/systematic-debugging/SKILL.md) · [测试驱动](https://github.com/obra/superpowers/blob/main/skills/test-driven-development/SKILL.md) · [完成前验证](https://github.com/obra/superpowers/blob/main/skills/verification-before-completion/SKILL.md) | 复现、区分原因、同样本对照与反例、核对实际结果。独立实现步骤校验，无外部 Skill 运行依赖 | 试验 · [流程校验](../src/agent_knowledge/tasks/improvement.py) · [上游许可](https://github.com/obra/superpowers/blob/main/LICENSE) |
| F02 | [GitHub Issue Forms](https://docs.github.com/en/communities/using-templates-to-encourage-useful-issues-and-pull-requests/configuring-issue-templates-for-your-repository) · [GitHub CI](https://docs.github.com/en/actions/get-started/continuous-integration) | CI 核对相同提交。反馈表单仍为候选，原始问题只在本机保存 | 采用 CI · [工作流](../.github/workflows/) · [反馈入口](../scripts/feedback.py) |
| E01 | [Dask Work Stealing 上游说明](https://github.com/dask/distributed/blob/main/docs/source/work-stealing.rst) | 迁移收益需考虑计算与通信成本。本文另把准备、交接成本、权限和未知状态纳入示例 | 背景 · [普通经验的提炼](association-trial.md) |

## 维护方式

- 新技术先按链接和机制查重，再以领域编号追加。补上核对日期与来源版本。跨领域可引用多个编号。
- 在相关设计中引用编号，补充依据、实际适配和失败条件。核对链接与复现实验是两项独立工作。
- 改变选择时在此追加「日期、编号、旧决定、新决定、原因、对照证据、适用版本」。停止使用的记录保留并标明替代项。
- 若复制实现、模型或资产，单独记录固定版本、许可、归属和更新责任。私有来源在本机独立绑定，不把真实位置写入本表。

## 变更记录

- 2026-12-22 汇集已有来源，并录入 R05–R08。优先做本地混合检索对照，日用词法入口保持原状。
