# Agent 检索试用与反馈

## 给正在做任务的 Agent

1. 只在已获准的范围检索。保留用户的症状和关键限定词，q 写成简短问题。hints 按当前任务补充对象和现象，最多四项。must 只写确定的必要概念。不要先看答案再构造测试题。
2. 新任务默认不继承上一会话的提示词。续聊可复用同一项目、同一任务中已证实的术语。歧义词先检查当前语境，跨项目不沿用。每个 Agent 可以选不同术语，统一遵守 [查询协议](agents.md)。不为生成查询另开模型回合。
3. 候选只能作为线索。核对版本、条件、来源和实际任务效果。弱匹配可换一种说法补查一次，仍然缺少证据时说明“在本次获准范围内未找到足够依据”。索引不全、权限不足、冲突时分别说明原因。
4. 仅在参与试用且任务结束时提交一次反馈。只读浏览或未跟踪到结果用 unverified。禁止把打开文档、读到候选或 Agent 的好评自动算成任务成功。

### 反馈卡

试用时可由调用方附加[事件来源、模型、时间与环境代号](trace.md)。下一轮优先对照本地语义检索对外部 API 调用数和每项有效任务 Token 的影响。

在当前获准的本地试用记录或本轮回复中留一行。单次任务只计一份，多个 Agent 协作由主任务去重。不要写会话号、原始问题、正文、路径或日志，不自动开 GitHub Issue。评分是 Agent 自评，不代表用户打分。

~~~json
{"client":"dsh","rating":2,"outcome":"unused","issue":"noise","suggest":"filter"}
~~~

| 字段 | 取值 |
| --- | --- |
| client | codex、dsh、other |
| rating | 1 严重误导，2 无帮助，3 有线索但需要大量核对，4 小幅补充即可用，5 直接解决 |
| outcome | used 实际采用、partial 部分采用、unused 确认无用、unverified 未核实 |
| issue | none、miss 漏检、noise 干扰、ranking 排序、outdated 失效、conflict 冲突、cost 成本、scope 范围 |
| suggest | none、alias 增加别名、filter 过滤、rerank 调序、revise 修订、split 拆分、merge 合并、shorten 精简、review 复核 |

重要问题另写一张脱敏问题单，普通好评无需长文。问题单与机器统计分开，示例如下。

> **标题**　维护周期被当成消毒剂选择依据  
> **复现**　在虚构水箱资料中，只有维护间隔和滤芯寿命，询问消毒剂种类。  
> **实际与期望**　候选主题一致但没回答所问。应提示证据不足。  
> **影响与建议**　容易误用。保留一个待核对提示并增加同主题无答案反例。  
> **验收**　同一资料下“滤芯寿命”仍可检索，消毒剂问题不推荐该条。

维护者先处理误导和错误授权风险，再按受影响任务数、复现稳定性和核对成本安排改进。采用记录仍走现有任务证据流程。反馈卡不生成授权、不改知识、不训练策略。

## 维护者怎样复测

试验入口位于 [scripts/trial.py](../scripts/trial.py)。保持现行日常入口和发布包原样。以下命令在源码根目录下针对已按 [快速开始](../README.md) 新建的隔离演示库使用。每个输入文件只含经过核验的合成样例。

~~~powershell
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
Get-Content -LiteralPath examples/query.json -Raw -Encoding utf8 | python -I -X utf8 -B scripts/trial.py lookup --root demo-store
python -I -X utf8 -B scripts/trial.py aliases --root demo-store
Get-Content -LiteralPath examples/trial-negative.jsonl -Encoding utf8 | python -I -X utf8 -B scripts/trial.py replay --root demo-store
Get-Content -LiteralPath examples/trial-feedback.jsonl -Encoding utf8 | python -I -X utf8 -B scripts/trial.py survey
~~~

- lookup 接受既有 q、hints、must。试验规则保留精确命中，其他候选至少匹配两个查询词且覆盖三分之二的查询词。计数沿用当前中文相邻双字与英文术语切分，覆盖率是启发式条件。hints 不计入判定。clarify 时 matches 为空，若某个有效候选命中至少两个由提示词产生的新词项，另列最多一个 lead 供人工或 Agent 核对。不能直接作为答案。no_candidate 仅说明当前范围无候选。仅剩冲突或过期候选时进入 review_required，索引落后返回 incomplete。
- aliases 每次按当前授权和版本重新生成登记问法用例，按编号和修订排序。每页检查 32 条，每条使用首个有效 question_aliases。缺失计入 missing_alias，标题不代填。more 为 true 时用 --start 32、64 继续。分页期间保持库版本不变。登记问法属于自检，不能衡量陌生问法的效果。
- replay 每行是一个 JSON 对象，包含 request 和 expected。正例的 expected 必须是当前可读、有效的完整 id 和 revision 对象，明确无答案用 null，缺失标签会报错。旧修订失效须重审标签并保留旧版本，不能自动替换为当前第一名。只在已核验的同一范围内判定无答案。查询丢失关键条件、题意含混或答案未知应先复核，不能直接标成负例。
- survey 仅校验和汇总闭集反馈卡，不访问库。replay 和 survey 每批最多 64 行，每行含换行不超过 4096 字节。分批前由维护者按任务去重。各命令只读，不写查询、反馈或历史。
- 每次归档在本节点保存原提交回执。为新条目登记真实常见问法，并由未看过答案的另一会话提出独立改写。再选一个同主题但缺少必要事实的问题。独立标注者核对范围与修订后，按授权把脱敏问题和期望放入本节点的版本化用例集。运行时给排序器的只有 request。若没有获准的本地保存位置，就只在内存里验证。禁止抓取会话或向发布目录写入真实问题。

~~~text
归档 → 登记问法自检
     → 独立改写 + 同主题反例 → 固定修订标签 → 同题比较两个策略
真实任务 → 是否实际采用 + 满意度 → 问题单 → 增加回归用例
~~~

评分按 top1、top3、negative_hits 分开比较。clarify 是需补问的次数，blocked 表示拒用候选。positive_leads 和 negative_leads 分别记正确线索与干扰线索，均不算正式命中。保留题集版本、检索器版本和原统计。问题样本很少时先记录每道题的结果。

## 后续策略与边界

**适配。** 通用起点是同一输入协议、权限过滤和精读检查。允许在任务内改变自然语言、技术词和已确认约束。先比较统一查询、项目词表、客户端偏好，再评估是否值得为个别会话长期保留信息。采用相同问题、语料修订、候选预算，按项目和模型分组。用独立任务核验带来的改善，并计入追加查询、输入输出 Token、命中缓存的 Token、延迟。策略试验失败时回到统一配置。不得自动写入个人画像或在提示词中携带其他任务的资料。

**结构维护。** 索引节点按范围、子项集合、别名、维护成本和错路由情况比较。名称类似但范围不同的保留为独立分类。合并或拆分前检查所有可达叶子、权限、旧路径和历史修订。索引摘要由叶子重新生成，优先使用交叉引用。叶子按事实对象、主张、条件、版本、有效时间和证据比较。完全相同的副本保留来源映射；近似只提案；不同版本或场景并存；同条件相反结论标记争议，阻止自动采用。新证据明确替代旧结论时追加修订，旧版在日常检索中退役，历史可查。文件修改时间只作线索。当前 Agent 可以判断本次任务适用性，持久修改复用现有提案、独立审核和恢复流程。

**经验发现。** 从漏检频繁的已授权项目清单开始。仅盘点项目内指定文档目录的文件类型、变化和覆盖率。按本地摘要去重，只审阅新增或变更且获准的内容。分别记录未收录、已收录搜不到、范围不允许和证据不足。先核对源范围，再优化检索。不默认新增挂载、读取历史对话或收集其他用户文件。

**语义模型。** 用同一批盲测问题对照纯文本、文本加项目术语、可选语义召回与混合排序。保留原始问题供语义召回，词法分支仍接收技术词，必要条件和权限由程序单独检查。计算模型权重、向量和索引磁盘占用、驻留内存、增量更新耗时、CPU 时间、P95 延迟以及每项有效任务的 Token。加入模型后重新评估查询改写是否仍有增益。先做隔离比较，不自动安装模型或向外发送知识。

参考 [LangGraph 的短期与长期记忆](https://docs.langchain.com/oss/python/langgraph/add-memory)、[层级命名空间](https://github.com/langchain-ai/langgraph/blob/main/libs/checkpoint/langgraph/store/base/__init__.py)、[Mem0 的多层记忆](https://github.com/mem0ai/mem0)、[Graphiti 的时间字段](https://github.com/getzep/graphiti/blob/main/graphiti_core/edges.py) 与 [SQLite FTS5 的短语和布尔查询](https://www.sqlite.org/fts5.html)。本试验没有增加外部依赖。
