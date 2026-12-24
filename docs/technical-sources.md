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

## 会话运行时知识树（2026-12-23）

核对日期 2026-12-23。以下条目是[设计候选与评测依据](session-memory.md)，均未在日用入口启用。动态页面和 master 分支按核对日理解，接入前还要固定实际客户端版本和适配器版本。

| 编号 | 公开来源 | 借鉴内容和边界 |
| --- | --- | --- |
| M04 | [LangGraph Persistence](https://docs.langchain.com/oss/python/langgraph/persistence) | 延续 M01，将线程检查点与跨线程存储分开。仅保存允许的增量，避免完整对话快照 |
| M05 | [Mastra Observational Memory](https://mastra.ai/docs/memory/observational-memory) | 分离近期观察与较慢的归纳，依据积累量触发。首版由当前任务顺便提炼，不默认增设两个模型调用 |
| M06 | [MemGPT](https://arxiv.org/abs/2310.08560) | 分层管理有限上下文。先恢复关键事实与阻塞标志，再按需取正文 |
| M07 | [A-MEM](https://arxiv.org/abs/2502.12110) | 结构化笔记和关联建议。模型提出关联，修订、冲突处理和授权交由确定性程序核对 |
| M08 | [LongMemEval](https://arxiv.org/abs/2410.10813) | 分测提取、跨会话推理、时间、更新及拒答。跨会话改测授权交付和拒绝串读，独立构造合成题 |
| M09 | Codex rust-v0.180.0 的[钩子输入](https://github.com/openai/codex/blob/rust-v0.180.0/codex-rs/hooks/src/events/compact.rs#L24-L44) · [本地压缩](https://github.com/openai/codex/blob/rust-v0.180.0/codex-rs/core/src/compact.rs#L191-L220) · [远程压缩](https://github.com/openai/codex/blob/rust-v0.180.0/codex-rs/core/src/compact_remote_v2.rs#L211-L263) · [手动压缩测试](https://github.com/openai/codex/blob/rust-v0.180.0/codex-rs/core/tests/suite/compact.rs#L804-L923) · [应用协议](https://github.com/openai/codex/blob/rust-v0.180.0/codex-rs/app-server-protocol/src/protocol/common.rs#L2253-L2254) | 前置事件仅触发本地刷写。上游手动压缩测试中不支持的 block 输出不能阻止压缩。后置回调、上下文恢复入口、工具前置控制单独验收 |
| M10 | DeepSeek Harness [压缩契约](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/compaction/compaction/README.md) · [事件类型](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/compaction/compaction/src/types.ts#L34-L85) · [基础实现](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/compaction/compaction-basic/README.md) · [发布包元数据](https://registry.npmjs.org/@deepseek-ai/dsh/0.2.2-rc.5) | 上游日志括号有开始和结束，结束可带错误。内部事件与外部回信分开验证。历史包元数据只能证明依赖关系，不推定部署能力 |

- 2026-12-23 新增 M04–M10，补充会话树的依据和取舍。M01–M03 继续用于任务与长期知识分层、时间和有效采用。

## 检索相关性、判断与提速（2026-12-23）

核对原始论文摘要和官方模型卡。R06 继续作为倒数排名融合的依据。下列取舍对应[检索与证据分步试验](retrieval-and-evidence.md)。模型卡按核对日理解，程序不下载权重。

| 编号 | 公开来源 | 借鉴点与当前取舍 |
| --- | --- | --- |
| R09 | [Bruch 等，混合检索融合方法比较](https://arxiv.org/abs/2210.11934) | 对照名次与凸组合，记录参数和同分策略。先做[短榜对照](../src/agent_knowledge/search/fusion_trial.py)，动态权重留给有原始分数的题集 |
| R10 | [Qwen3 Reranker 0.6B 官方模型卡](https://huggingface.co/Qwen/Qwen3-Reranker-0.6B) | 对问题与候选共同打分。模型卡的 yes/no 归一化用于相关性，作为并集重排候选 |
| R11 | [Sufficient Context](https://arxiv.org/abs/2411.06037) | 分开测材料够不够、够了以后是否正确使用。保留有借鉴价值的线索 |
| R12 | [FActScore](https://arxiv.org/abs/2305.14251) · [TRUE](https://arxiv.org/abs/2204.04991) | 按原子事实逐项核验，记录每项的依据和反例。[离线判断](../src/agent_knowledge/search/support.py)只接收获准结构化事实 |
| R13 | [HHEM 2.1 Open 模型卡](https://huggingface.co/vectara/hallucination_evaluation_model) · [概率校准研究](https://arxiv.org/abs/1706.04599) | 借鉴材料与结论一致性评分。卡片标注英文，中文覆盖、数值与否定句独立评估。使用留出题检查分数与正确率的差异 |
| R14 | [RAPTOR](https://arxiv.org/abs/2401.18059) | 分层概括与多层检索。跨领域概括保留具体条件、来源与反例，向下核对证据 |
| R15 | [ColBERT](https://arxiv.org/abs/2004.12832) · [PLAID](https://arxiv.org/abs/2205.09707) | 文档侧预计算、细粒度匹配与候选裁剪。先量内存、重建、延迟和质量，再决定是否引入多向量索引 |
| R16 | [Lost in the Middle](https://arxiv.org/abs/2307.03172) | 设计距离和位置不同的关键条件题。与[合成会话树试验](session-trial.md)中的固定截取规则分开评价 |

## 概率决策与图文证据（2026-12-23）

对应[第二层决策和图文引用设计](retrieval-and-evidence.md)。以下为候选方法，核对日读取公开资料，未接入推理服务。

| 编号 | 公开来源 | 借鉴点与边界 |
| --- | --- | --- |
| R17 | TypeSafe Jev [Noul](https://docs.typesafe.ai/primitives/noul) · [Choice](https://docs.typesafe.ai/primitives/choice) · [Score](https://docs.typesafe.ai/primitives/score) · [Confidence](https://docs.typesafe.ai/confidence) | 二元概率、类别分布、分级判断各自承担不同问题。区分支持概率与分布集中程度 |
| R18 | TypeSafe [Companion Noul](https://docs.typesafe.ai/patterns/companion-noul) · [Routing by probability](https://docs.typesafe.ai/patterns/probability-routing) · [SelectiveNet](https://arxiv.org/abs/1901.09192) | 独立询问是否有候选适用。按任务控制误答和覆盖率，另设联合证据检查 |
| R19 | [VistaTree](https://arxiv.org/abs/2611.29419) · [ColPali](https://arxiv.org/abs/2407.01449) | 分层摘要导航到原始图文页。对照直接检索页面图像，评估只在图中出现的内容 |
| R20 | [Jev Images](https://docs.typesafe.ai/images) · [Box](https://docs.typesafe.ai/primitives/box) · [OpenBMB MiniCPM-OCR Jev](https://huggingface.co/openbmb/MiniCPM-OCR-Jev) | TypeSafe 的图像和定位功能标注为原型阶段。OpenBMB 的独立模型核查区域图像与识别结果的一致性，另行核验结论支持关系 |
| R21 | [J2List](https://arxiv.org/abs/2612.29110) | 用同一批材料联合选择候选，再把原始证据交给下层判断。原论文任务为长文档重排，本项目另测结论判断 |

## 本机判断模型与图文验收（2026-12-23）

参见[证据判断与图文引用试验](decision-trial.md)。固定模型文件、论文原件和本机试验数据单独保留。

| 编号 | 公开来源 | 本次使用 |
| --- | --- | --- |
| R22 | [Qwen3 4B Instruct 2507 FP8](https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507-FP8/tree/8591804019c8b22094c3b5b4454e0edc05dffc98) · [Qwen3 前向实现](https://github.com/huggingface/transformers/blob/v4.55.4/src/transformers/models/qwen3/modeling_qwen3.py) | 读取固定权重，用限定选项的分数回答事实与迁移问题。只在离线试验采用本机分层计算 |
| R23 | [mDeBERTa](https://huggingface.co/MoritzLaurer/mDeBERTa-v3-base-mnli-xnli) · [MiniLM](https://huggingface.co/MoritzLaurer/multilingual-MiniLMv2-L6-mnli-xnli) | 多语言自然语言推断对照，按配置核对三类标签顺序 |
| R24 | [mMARCO 交叉编码器](https://huggingface.co/cross-encoder/mmarco-mMiniLMv2-L12-H384-v1) | 对词法与向量并集重排，记录首位和前三的得失 |
| R25 | [On Calibration of Modern Neural Networks](https://proceedings.mlr.press/v70/guo17a.html) | 独立校准集拟合一个温度，检查留出集概率质量与覆盖率 |
| R26 | [MFlashKV v1](https://arxiv.org/abs/2612.09588v1) · [表 3](https://arxiv.org/pdf/2612.09588v1#page=23) · [表 6](https://arxiv.org/pdf/2612.09588v1#page=27) | 公开图文评测材料。用固定批量和延迟约束下的不同吞吐量检查结论适用范围，用跨列比较检查数值误判 |
