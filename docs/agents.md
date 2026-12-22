# Agent 检索协议

首次使用先用 diagnose 核对现有 writer.lock 的读写权限与互斥锁。见[本机诊断、精读分页、证据与批量导入](owner-import.md)。

## 一次查询

用当前任务中的症状组成 q，hints 补充少量术语，must 仅填写确定的必要词。先脱敏，再用 JSON 序列化写入标准输入。不要拼接命令。无需单独调用模型生成关键词。

~~~json
{"q":"挂载目录与工具视图分别检查","hints":["权限","可见性"],"must":[]}
~~~

PowerShell 示例使用 [合成查询](../examples/query.json)，先完成 [快速开始](../README.md)。

~~~powershell
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
Get-Content -LiteralPath examples/query.json -Raw -Encoding utf8 | python -I -X utf8 -B kb.py --root demo-store lookup
~~~

上限为 2048 字节，q 最多 240 字，hints 和 must 各最多 4 项，每项最多 40 字。多个必要词需同时满足。只允许上述字段。

## 从候选到采用

1. lookup 最多返回三个候选。选择与任务相关、active 且无争议的一条。hints_only 表示只命中提示词，需复核原意。
2. 执行 selected ID REVISION。使用完整编号和修订，读取时重新核验权限、当前版本和争议。两种精简输出都限制在 4096 字节内。
3. 阅读适用条件、排除条件及验证范围，用当前现场证据判断是否采用。候选和阅读次数都不能证明任务成功。

| 状态 | 如何处理 |
| --- | --- |
| review | 核对候选或正文后再决定 |
| no_candidate | 检查限定词，必要时换一种表述补查一次 |
| incomplete | 索引覆盖不全，不能据此判定经验不存在 |
| review_required | 版本过时或有争议，停止使用旧正文 |
| budget_blocked | 核对 mode 与字节预算。selected-page 按原修订和返回偏移分段读，owner-read 交给获准的所有者维护 |
| lock_access_denied、writer_busy、lock_unavailable | 停止查询，核对锁访问、锁等待或存储状态 |
| unavailable、invalid_query | 核对存储授权、路径或查询格式 |

lookup 和 selected 的正常结果直接返回状态对象。其他命令通常返回 ok 和 result。对错误响应同时检查退出码。未核验结果不得进入自动执行流程。

文档有多个检索入口时，按[文档引用、按需提炼与反馈复核](reference-nodes.md)选择章节。共享来源编号不授予原件访问权。
