<h1 align="center"><img src="docs/assets/cover.png" width="100%" alt="Agent Knowledge System · 先找线索，再读证据"></h1>

<p align="center">
  <a href="#快速开始"><strong>快速开始</strong></a> &nbsp;·&nbsp;
  <a href="docs/agents.md">接入 Agent</a> &nbsp;·&nbsp;
  <a href="docs/experiments/README.md">真实数据实验</a> &nbsp;·&nbsp;
  <a href="docs/README.md">文档地图</a> &nbsp;·&nbsp;
  <a href="CONTRIBUTING.md">参与开发</a>
</p>

**Agent Knowledge System** 是一个给 AI Agent 用的本地知识库。把一次排障的结论、适用条件和来源一起存下来。下次换个会话，Agent 可以先看最多三条候选，再按修订号读原文。

只需 **Python 3.12+ 标准库**。默认在本机完成中英文检索，无需模型密钥或数据库服务。

## 换个会话，怎样接着查

上次排查性能问题时，团队把结果写进了一份长报告。这次 Agent 只想确认一个数字用了哪些实验条件。可以为同一份报告的不同章节建立[引用入口](docs/reference-nodes.md)，让 Agent 直接找到对应章节。

| 步骤 | Agent 拿到什么 | 如何继续 |
| :--- | :--- | :--- |
| `lookup` 找线索 | 最多 3 个候选及各自的 `id` 和 `revision` | 比较标题、匹配词和状态，选出要读的版本 |
| `selected` 读原文 | 正文、适用条件和验证范围 | 对照当前问题。遇到长文按原修订分页读 |
| 核对证据 | 已授权的证据摘要或复核提示 | 发现争议或版本变化就重新核对，有出处的结论才可引用 |

两个精简接口的单次响应各限 **4,096 字节**。如果索引覆盖不全，Agent 会看到 `incomplete`，此时仍需补查。详见[检索协议与状态表](docs/agents.md)。

## 快速开始

在仓库根目录执行，先查看当前源码入口的能力。这一步不需要初始化知识库。

~~~console
python -I -X utf8 -B kb.py capabilities
~~~

返回中的 `mode` 为 `single-owner-local`，`model_calls` 和 `network` 均为 `false`。已有安装包的 Agent 可先看[角色和命令查询](docs/installed-capabilities.md)。

**想试一次完整读写？** [用公开 BoolQ 数据跑通验收](docs/experiments/boolq.md)会在独立目录创建知识库、批量导入原文，再逐条核验。已有本地库的用户可以直接看[归档与精读](docs/owner-import.md)。

## 找回更多证据，判断就更准吗

在 WiCE 的 328 条断言上，我们给两种排序方法相同的阅读预算。加入相邻句关系后，平均标注句召回率从 **85.03%** 升至 **86.63%**。两种方法最后都判对了 **254 条**。

[![相邻句图排序纠正 8 条，也新增 8 条错误。两种方法有 16 条判断不同。](docs/assets/decisions.png)](docs/experiments/wice.md)

两种方法都误放的 20 条里，有 14 条已经找齐了标注句。这也是检索和判断分开评测的原因。图排序和模型打分属于独立研究，日常 CLI 仍使用本地倒排索引。

[看三档阅读预算与逐组结果](docs/experiments/wice.md) · [看 60 条原文的读回验收](docs/experiments/boolq.md) · [查看汇总数据](docs/experiments/summary.json)

## 深入了解

| 我想了解 | 从这里开始 |
| --- | --- |
| 怎样管理修订、冲突和本地存储 | [架构](docs/architecture.md) · [批量核验](docs/import-verification.md) |
| 如何控制 Agent 能看到的内容 | [安全边界](SECURITY.md) · [受限读者](docs/local-reader-release.md) |
| 怎样参与改进 | [开发路线](docs/development-roadmap.md) · [开发与验证](CONTRIBUTING.md) · [Issue 反馈](docs/github-feedback.md) |

正式数据放在源码仓库外。共享读取由单独配置的适配器提供，仓库内的跨节点同步限于离线模拟。Issue 入口只在显式调用网络命令时访问指定的 GitHub 仓库。

<details>
<summary>历史命令示例（合成数据，仅供查阅）</summary>

以下命令保留说明历史接口。真实数据验收使用上面的 BoolQ 入口。若 demo-store 已存在，请使用其他新目录，或对已知库直接查询。

~~~console
python -I -X utf8 -B kb.py capabilities
python -I -X utf8 -B kb.py --root demo-store init
python -I -X utf8 -B kb.py --root demo-store submit --input examples/record.json
python -I -X utf8 -B kb.py --root demo-store search "工具视图"
~~~

预期首条标题为“挂载目录与工具视图分别检查”。每条候选带有 id 和 revision。把两者传入 selected，即可读取该版本的适用条件和正文。

~~~console
python -I -X utf8 -B kb.py --root demo-store selected ID REVISION
~~~

从其他目录使用时，应用入口和存储目录都应使用绝对路径。输入文件和结果按 UTF-8 处理。正式数据放在源码仓库外。

</details>
