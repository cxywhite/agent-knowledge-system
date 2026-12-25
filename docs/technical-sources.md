# Technical sources and design decisions

Consult this register before starting a new design. Give each entry a stable ID and prefer official documentation, papers, or pinned versions. Record the specific idea, reasons for adopting or rejecting it, corresponding implementation, and verification procedure. Commands in source material carry no execution authority. The tables exclude private material, source text, and deployment settings.

**Adopted** means the project implements the method. **Trial** identifies a method evaluated in isolation. **Candidate** identifies a technology under consideration. **Background** identifies the original source for an example. Adopting an idea does not imply installation of the corresponding component. The initial links were checked on 2026-12-22. Online documentation can change. Preserve earlier decisions when appending changes to the log.

## Retrieval and knowledge organization

| ID | Public source | Design decision and adaptation | Status and local evidence |
| --- | --- | --- | --- |
| R01 | [SQLite FTS5](https://www.sqlite.org/fts5.html) | Adapt required terms, phrases, and field matching to a local inverted index for Chinese and English. Retain Chinese bigram search. | Adopted · [Terms and required terms](../src/agent_knowledge/search/index.py) |
| R02 | [Azure AI Search index projections](https://learn.microsoft.com/en-us/azure/search/search-how-to-define-index-projections) | Provide multiple searchable entries for one copy of a source. Keep its location and checksum on the source node. | Adopted · [Reference records](../src/agent_knowledge/records/references.py) |
| R03 | [LangChain ParentDocumentRetriever](https://reference.langchain.com/python/langchain-classic/retrievers/parent_document_retriever/ParentDocumentRetriever) · [MultiVectorRetriever](https://reference.langchain.com/python/langchain-classic/retrievers/multi_vector/MultiVectorRetriever) | Search compact entries, then retrieve context by source, section, and revision. Read only authorized passages. Multiple entries share one source. | Adopted · [Readback tests](../tests/test_references.py) |
| R04 | [PageIndex Tree Search](https://pageindex.ai/docs/tutorials/tree-search) | Navigate a tree of sections. Involve an agent only for summarization. Routine queries require no model inference. | Trial · [Immediate children and caching](../src/agent_knowledge/catalog/summary_plan.py) |
| R05 | [GraphRAG Local Search](https://microsoft.github.io/graphrag/query/local_search/) | Follow associations to find candidates, then check the original evidence. Start with one hop through a shared mechanism. Omit full graph construction and automatic inference of facts. | Trial · [Association examples](association-trial.md) |
| R06 | [Azure hybrid search and reciprocal rank fusion (RRF)](https://learn.microsoft.com/en-us/azure/search/hybrid-search-ranking) | Combine ranks across lists to avoid adding cosine similarity directly to lexical scores. Limit fusion to authorized trial candidates that meet the conditions. | Trial · [Implementation](../src/agent_knowledge/search/association.py) |
| R07 | [FlagEmbedding model list](https://github.com/FlagOpen/FlagEmbedding) | Consider the small Chinese model `bge-small-zh-v1.5` for CPU evaluation. First check the weight version, license, and local resource cost. | Candidate · [Evaluation plan](association-trial.md) |
| R08 | [BEIR](https://github.com/beir-cellar/beir) | Adapt cross-task evaluation and lexical baselines. Also assess Chinese queries, rare terms, unanswerable questions, permission isolation, and tokens per task. | Candidate · [Comparison metrics](association-trial.md) |

## Memory, feedback, and verification

| ID | Public source | Design decision and adaptation | Status and local evidence |
| --- | --- | --- | --- |
| M01 | [LangGraph Memory](https://docs.langchain.com/oss/python/langgraph/add-memory) · [Storage namespaces](https://github.com/langchain-ai/langgraph/blob/main/libs/checkpoint/langgraph/store/base/__init__.py) · [Mem0](https://github.com/mem0ai/mem0) | Separate task memory from long-term knowledge and retain local authorization boundaries. A routine read does not count as confirmed use. | Adopted · [Task and usage events](../src/agent_knowledge/usage/contract.py) |
| M02 | [Graphiti time fields](https://github.com/getzep/graphiti/blob/main/graphiti_core/edges.py) | Track when a fact is valid separately from when it was recorded. Treat file timestamps only as clues. | Trial · [Separate recording and revision times](../src/agent_knowledge/records/metadata_audit.py) |
| M03 | [LangChain Memory](https://docs.langchain.com/oss/python/concepts/memory) | Separate task records from later distillation. Use confirmed applications of knowledge to prompt review and avoid extra model calls on every read. | Trial · [Distillation tests](../tests/test_summary_plan.py) |
| F01 | [Superpowers systematic debugging](https://github.com/obra/superpowers/blob/main/skills/systematic-debugging/SKILL.md) · [Test-driven development](https://github.com/obra/superpowers/blob/main/skills/test-driven-development/SKILL.md) · [Verification before completion](https://github.com/obra/superpowers/blob/main/skills/verification-before-completion/SKILL.md) | Reproduce the issue, distinguish causes, compare on the same samples, check counterexamples, and verify actual outcomes. The project validates step order independently with no runtime dependency on external skills. | Trial · [Workflow checks](../src/agent_knowledge/tasks/improvement.py) · [Upstream license](https://github.com/obra/superpowers/blob/main/LICENSE) |
| F02 | [GitHub Issue Forms](https://docs.github.com/en/communities/using-templates-to-encourage-useful-issues-and-pull-requests/configuring-issue-templates-for-your-repository) · [GitHub CI](https://docs.github.com/en/actions/get-started/continuous-integration) | Check CI against the same commit. Feedback forms remain a candidate. Keep original issue reports only on the local machine. | CI adopted · [Workflows](../.github/workflows/) · [Feedback tool](../scripts/feedback.py) |
| E01 | [Dask work stealing documentation](https://github.com/dask/distributed/blob/main/docs/source/work-stealing.rst) | Account for computation and communication costs when estimating the benefit of moving work. The project example also covers preparation and handoff costs, permissions, and unknown outcomes. | Background · [Distilling a general lesson](association-trial.md) |

## Maintaining the register

- Check links and mechanisms for duplicates before adding a technology. Append it under a domain-specific ID with the review date and source version. A design that spans domains may cite several IDs.
- Cite the IDs in the relevant design and explain the evidence, actual adaptation, and failure conditions. Track link verification and experimental reproduction separately.
- When a decision changes, append the date, ID, previous decision, new decision, reason, comparative evidence, and applicable version. Keep retired entries and identify their replacements.
- For copied implementations, models, or assets, separately record the pinned version, license, attribution, and responsibility for updates. Bind private sources separately on the local machine. Never enter their actual locations in this register.

## Change log

- 2026-12-22 · Consolidated existing sources and added R05–R08. Prioritized a local hybrid retrieval comparison and left routine lexical retrieval unchanged.

## Runtime session knowledge tree (2026-12-23)

Reviewed on 2026-12-23. The following entries inform the [design options and evaluation criteria](session-memory.md). None was enabled in routine use. The review covers online documentation and the `master` branch as they appeared on that date. Pin the actual client and adapter versions before integration.

| ID | Public source | Design considerations and limits |
| --- | --- | --- |
| M04 | [LangGraph Persistence](https://docs.langchain.com/oss/python/langgraph/persistence) | Extend M01 by separating thread checkpoints from storage across threads. Keep only permitted deltas and avoid full conversation snapshots. |
| M05 | [Mastra Observational Memory](https://mastra.ai/docs/memory/observational-memory) | Separate recent observations from slower consolidation. Trigger consolidation by accumulated volume. The first version distills information during the current task without adding two model calls by default. |
| M06 | [MemGPT](https://arxiv.org/abs/2310.08560) | Manage limited context in tiers. Restore critical facts and blocking flags first, then retrieve text on demand. |
| M07 | [A-MEM](https://arxiv.org/abs/2502.12110) | Structure notes and let the model propose associations. Use deterministic checks for revisions, conflict handling, and authorization. |
| M08 | [LongMemEval](https://arxiv.org/abs/2410.10813) | Evaluate extraction, cross-session reasoning, temporal reasoning, updates, and abstention separately. Adapt the cross-session tests to check authorized delivery and refusal of unauthorized reads across sessions. Use independently constructed synthetic questions. |
| M09 | Codex `rust-v0.180.0` · [Hook input](https://github.com/openai/codex/blob/rust-v0.180.0/codex-rs/hooks/src/events/compact.rs#L24-L44) · [Local compaction](https://github.com/openai/codex/blob/rust-v0.180.0/codex-rs/core/src/compact.rs#L191-L220) · [Remote compaction](https://github.com/openai/codex/blob/rust-v0.180.0/codex-rs/core/src/compact_remote_v2.rs#L211-L263) · [Manual compaction test](https://github.com/openai/codex/blob/rust-v0.180.0/codex-rs/core/tests/suite/compact.rs#L804-L923) · [App protocol](https://github.com/openai/codex/blob/rust-v0.180.0/codex-rs/app-server-protocol/src/protocol/common.rs#L2253-L2254) | A pre-compaction event triggers only a local flush. In the upstream manual test, an unsupported `block` response cannot stop compaction. Verify the post-compaction callback, context recovery entry point, and controls before tool use separately. |
| M10 | DeepSeek Harness · [Compaction contract](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/compaction/compaction/README.md) · [Event types](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/compaction/compaction/src/types.ts#L34-L85) · [Basic implementation](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/compaction/compaction-basic/README.md) · [Release package metadata](https://registry.npmjs.org/@deepseek-ai/dsh/0.2.2-rc.5) | Upstream logs bracket compaction with start and end events. The end event may carry an error. Verify internal events and external replies separately. Historical package metadata establishes dependencies only. Deployed capabilities require separate checks. |

- 2026-12-23 · Added M04–M10 to document the basis for the session tree design and its trade-offs. M01–M03 still cover the separation of task memory and long-term knowledge, time semantics, and confirmed use.

## Retrieval relevance, evidence assessment, and performance (2026-12-23)

The review covered original paper abstracts and official model cards. R06 remains the basis for reciprocal rank fusion. The decisions below correspond to the [staged retrieval and evidence trial](retrieval-and-evidence.md). Model cards reflect the review date. The program does not download weights.

| ID | Public source | Design consideration and current decision |
| --- | --- | --- |
| R09 | [Bruch et al. on fusion methods for hybrid retrieval](https://arxiv.org/abs/2210.11934) | Compare rank fusion with convex combinations of scores. Record parameters and tie-breaking rules. Start with a [comparison on short ranked lists](../src/agent_knowledge/search/fusion_trial.py). Reserve dynamic weighting for question sets with raw scores. |
| R10 | [Qwen3 Reranker 0.6B official model card](https://huggingface.co/Qwen/Qwen3-Reranker-0.6B) | Score each question and candidate together. The model card uses `yes/no` normalization to score relevance. Consider this approach for reranking the union of candidates. |
| R11 | [Sufficient Context](https://arxiv.org/abs/2411.06037) | Evaluate whether the evidence is sufficient and, when it is, whether the model uses it correctly. Retain useful leads. |
| R12 | [FActScore](https://arxiv.org/abs/2305.14251) · [TRUE](https://arxiv.org/abs/2204.04991) | Verify each atomic fact and record its evidence and counterexamples. The [offline evaluator](../src/agent_knowledge/search/support.py) accepts only authorized structured facts. |
| R13 | [HHEM 2.1 Open model card](https://huggingface.co/vectara/hallucination_evaluation_model) · [Probability calibration study](https://arxiv.org/abs/1706.04599) | Score consistency between source material and conclusions. The card specifies English. Assess Chinese coverage, numbers, and negation separately. Use held-out questions to compare scores with accuracy. |
| R14 | [RAPTOR](https://arxiv.org/abs/2401.18059) | Summarize hierarchically and retrieve at multiple levels. Preserve specific conditions, sources, and counterexamples in cross-domain summaries. Follow the hierarchy down to verify evidence. |
| R15 | [ColBERT](https://arxiv.org/abs/2004.12832) · [PLAID](https://arxiv.org/abs/2205.09707) | Consider document precomputation, fine-grained matching, and candidate pruning. Measure memory use, rebuild cost, latency, and quality before deciding on a multivector index. |
| R16 | [Lost in the Middle](https://arxiv.org/abs/2307.03172) | Vary the distance and position of critical conditions in evaluation questions. Evaluate these effects separately from the fixed truncation rule in the [synthetic session tree trial](session-trial.md). |

## Probabilistic decisions and visual evidence (2026-12-23)

These candidates inform the [second-stage decision and visual citation design](retrieval-and-evidence.md). The review used public materials available on the review date. It involved no integration with an inference service.

| ID | Public source | Design considerations and limits |
| --- | --- | --- |
| R17 | TypeSafe Jev [Noul](https://docs.typesafe.ai/primitives/noul) · [Choice](https://docs.typesafe.ai/primitives/choice) · [Score](https://docs.typesafe.ai/primitives/score) · [Confidence](https://docs.typesafe.ai/confidence) | Use binary probabilities, categorical distributions, and graded judgments for distinct questions. Distinguish the probability of support from the concentration of a distribution. |
| R18 | TypeSafe [Companion Noul](https://docs.typesafe.ai/patterns/companion-noul) · [Routing by probability](https://docs.typesafe.ai/patterns/probability-routing) · [SelectiveNet](https://arxiv.org/abs/1901.09192) | Ask separately whether any candidate applies. Control error rates and coverage by task. Add a separate check of the combined evidence. |
| R19 | [VistaTree](https://arxiv.org/abs/2611.29419) · [ColPali](https://arxiv.org/abs/2407.01449) | Use hierarchical summaries to navigate to original pages containing text and figures. Compare with direct retrieval of page images and evaluate information found only in figures. |
| R20 | [Jev Images](https://docs.typesafe.ai/images) · [Box](https://docs.typesafe.ai/primitives/box) · [OpenBMB MiniCPM-OCR Jev](https://huggingface.co/openbmb/MiniCPM-OCR-Jev) | TypeSafe labels its image and localization features as prototypes. OpenBMB's standalone model checks whether a recognized passage matches the image region. Verify support for the conclusion separately. |
| R21 | [J2List](https://arxiv.org/abs/2612.29110) | Select candidates jointly from the same batch of material, then pass the original evidence to the next decision stage. The paper addresses long-document reranking. This project evaluates judgments about conclusions separately. |

## Local decision models and visual evidence checks (2026-12-23)

See the [evidence assessment and visual citation trial](decision-trial.md). The pinned model files, original papers, and local trial data are kept separately.

| ID | Public source | Use in this trial |
| --- | --- | --- |
| R22 | [Qwen3 4B Instruct 2507 FP8](https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507-FP8/tree/8591804019c8b22094c3b5b4454e0edc05dffc98) · [Qwen3 forward pass](https://github.com/huggingface/transformers/blob/v4.55.4/src/transformers/models/qwen3/modeling_qwen3.py) | Read pinned weights and score a restricted set of answers to questions about facts and transfer to other settings. Use local layer-by-layer computation only in offline trials. |
| R23 | [mDeBERTa](https://huggingface.co/MoritzLaurer/mDeBERTa-v3-base-mnli-xnli) · [MiniLM](https://huggingface.co/MoritzLaurer/multilingual-MiniLMv2-L6-mnli-xnli) | Compare multilingual natural language inference models. Check the order of the three labels against each configuration. |
| R24 | [mMARCO cross-encoder](https://huggingface.co/cross-encoder/mmarco-mMiniLMv2-L12-H384-v1) | Rerank the union of lexical and vector results. Record gains and losses at rank one and in the top three. |
| R25 | [On Calibration of Modern Neural Networks](https://proceedings.mlr.press/v70/guo17a.html) | Fit one temperature parameter on a separate calibration set. Assess probability quality and coverage on a held-out set. |
| R26 | [MFlashKV v1](https://arxiv.org/abs/2612.09588v1) · [Table 3](https://arxiv.org/pdf/2612.09588v1#page=23) · [Table 6](https://arxiv.org/pdf/2612.09588v1#page=27) | Use public text and figures for evaluation. Compare throughput under fixed batch size and latency constraints to check when conclusions apply. Compare across columns to detect numerical errors. |
