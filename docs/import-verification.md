# 归档可见性、回执核验与读取预检

更新于 2026-12-24。对应 Issue #5、#6、#7。

## 预览与正式回执

每行 reading 沿用实际读者投影。evidence_count 包含通过过滤的历史未标记引用；evidence_pageable 只统计明确要求展示且可展开的引用。evidence_filtered 统计明确 agent_visible=true 却未通过过滤的引用；大于零时 warnings 返回 agent_visible_evidence_filtered。摘要不进入提示，原有隐私过滤不变。单位中的斜杠也可能被保守过滤，应先看预览提示再决定怎样整理来源。

## 按原编号批量回读

本地所有者入口增加 verify-import，从标准输入接收一个 JSON 对象。通用命令为 kb.py --root STORE verify-import；通用读取预检为 kb.py --root STORE reader-health。必填 change_id，candidate_revision 默认 1，operation 默认 submit，space 默认 personal。它查询既有回执，不重新提交。日常读者入口没有此命令。

首次 offset=0，不提供 generation。每页最多 25 行，默认 20 行。后续使用返回的 next_offset 和同一 generation；任何提交引起代次变化都返回 generation_changed，应重新开始核验，不能重跑原归档。每页重新检查所有者身份、当前权限和原回执范围。

expected_bodies 可提供当前页的 line 与 sha256，line 从 1 开始。摘要按原正文 UTF-8 字节计算，不规范化换行、空格或 Unicode。输出只含计数、异常行号及固定原因，不返回正文、真实路径或查询。

~~~text
原编号 → 当前授权 → 当前代次 → 实际正文对象回读
                           ↓
           修订、完整性、预期摘要、证据、索引
                           ↓
               异常行号 / 下一页游标
~~~

committed 表示原归档有回执；current_revision 计数表示仍为当前唯一修订；body_integrity 表示实际对象字节与已校验记录一致；expected_matched 才表示与调用方提供的原正文摘要一致。未提供摘要的行计入 expected_missing，不能声称已核对原件。证据过滤和索引未完成会返回 review_required。

逐页处理上限限制为 25 行，并在行间检查两秒处理预算。现有锁最多等待十秒。存储快照校验及操作系统 I/O 不受这个行间预算硬性抢占；这里不承诺锁持有时间的硬实时上限。收到错误先沿原号对账，不执行重试写入。

## 读取前能力预检

读者入口 health 不接收查询，检查实际绑定、现有锁、提交快照、当前读取权限与索引。输出固定状态、阶段、检查结果与下一步动作，不返回内容或身份。ready 仅表示本次检查通过，正式读取仍会重新核验。

读取入口以只读句柄打开现有 writer.lock，继续使用原独占锁；所有者写入仍使用读写句柄和同一独占锁。只读 Store 在追加、对象写入与容量预留入口拒绝写操作。锁文件缺失、无法锁定、绑定变化时仍失败关闭，不新建锁，不改权限，不降级为无锁读取。read_only_filesystem_supported 只有本次只读锁检查通过时才为 true。

## 真实数据验证

新增 scripts/check_real.py 使用原始 BoolQ 验证集问题与段落，在新建隔离库运行预览、归档、按摘要分页核验、打包读者精读与证据分页、并发读取及后续真实归档引起的代次变化检测。资料与问题不人为改写。保存原始来源行号、摘要与实际结果。

下载脚本 scripts/fetch_real.py 只支持固定公开来源，读取 ZIP 中固定验证集成员并核对摘要，仅创建新文件。来源为 SuperGLUE BoolQ 的官方数据包；不上传测试副本或本地输出。

历史合成用例保留作实现记录，本轮及默认 CI 不执行。逐项记录实际发生的拒绝、并发和分页结果。未实际观测的撤权、超时、身份漂移等分支保留为代码审查范围，不能用真实文本包装人工故障并声称已完成真实验收。
