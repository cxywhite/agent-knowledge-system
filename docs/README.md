# 文档地图

[项目首页](../README.md) · [真实数据实验](experiments/README.md) · [开发与验证](../CONTRIBUTING.md) · [安全边界](../SECURITY.md)

## 用知识库

| 任务 | 建议阅读顺序 |
| --- | --- |
| 第一次运行 | [确认当前入口的角色和能力](installed-capabilities.md) → [在隔离库跑通读写](experiments/boolq.md) |
| 让 Agent 查经验 | [查询与精读协议](agents.md) → [按修订取证](retrieval-and-evidence.md) |
| 归档一批文档 | [所有者导入](owner-import.md) → [核验正文和索引](import-verification.md) |
| 保留长报告和章节引用 | [文档引用与提炼](reference-nodes.md) → [来源追踪](trace.md) |
| 反馈使用问题 | [统一 Issue 入口](github-feedback.md) |

## 部署和维护

先了解[架构与数据边界](architecture.md)。本地入口、共享读取和跨节点交付分别有各自的权限。

- [受限读者发布](local-reader-release.md) · [节点说明](nodes.md)
- [版本记录](release-2026-12-24.md) · [开发路线](development-roadmap.md) · [维护 Agent 指南](../AGENTS.md)

## 研究与验证

先看[实验结果及样本口径](experiments/README.md)。下面的文档记录不同阶段的设计、试验和历史示例。当前验收入口见[开发与验证](../CONTRIBUTING.md)。

| 研究方向 | 文档 |
| --- | --- |
| 检索与成本 | [检索试验](retrieval-trial.md) · [历史基准与统计口径](benchmark.md) |
| 判断与复核 | [证据判断](decision-trial.md) · [任务复核](task-review.md) · [验收踩坑](decision-acceptance-pitfalls.md) |
| 会话记忆 | [设计](session-memory.md) · [评审](session-memory-review-2026-12-23.md) · [试验](session-trial.md) |
| 关联与迁移 | [跨域联想](association-trial.md) · [技术来源](technical-sources.md) |
