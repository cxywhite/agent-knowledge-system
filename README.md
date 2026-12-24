# Agent Knowledge System

给 Agent 使用的本地知识库。把排障经验保存为带修订的记录，先查少量候选，选中后再读正文。支持中英文检索、必要词过滤和冲突标记。运行只依赖 Python 3.12 标准库。

## 历史示例

以下命令保留说明历史接口。本轮真实数据验收使用下方入口，不执行这些合成示例。若 demo-store 已存在，请使用其他新目录，或对已知库直接查询。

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

## 按任务找入口

| 目标 | 入口 |
| --- | --- |
| 接入当前 Agent，限制查询和回包大小 | [检索协议](docs/agents.md) |
| 确认已安装入口的版本、角色与输入格式 | [安装能力查询](docs/installed-capabilities.md) |
| 准备和提交获准的真实使用反馈 | [统一 Issue 入口](docs/github-feedback.md) |
| 理解版本、分类和存储绑定 | [架构与数据边界](docs/architecture.md) |
| 调整实现并检查迁移 | [开发与验证](CONTRIBUTING.md) |
| 核对数据使用权限 | [安全边界](SECURITY.md) |

本地进程以当前系统用户身份工作。共享检索由单独适配器提供已审阅范围。仓库只含通用实现和合成示例，跨节点同步提供离线模拟。默认启动不会连接模型、远端机器或 GitHub；单独的 Issue 入口仅在显式调用网络命令时连接固定 GitHub 仓库。

## 检查本地环境

~~~console
python -I -X utf8 -B scripts/check_real.py --data SOURCE --output NEW_DIRECTORY
~~~

SOURCE 使用已核验的公开 BoolQ 原始验证集；NEW_DIRECTORY 必须是源码目录外的新路径。详见[真实数据验证](CONTRIBUTING.md)。所有测试副本和结果保留。测试失败时先查看实际状态，再决定如何处理。

[归档核验与读取预检](docs/import-verification.md)说明证据过滤提示、所有者批量核验和当前只读文件系统边界。

[开发路线与分阶段验收](docs/development-roadmap.md)记录优先级、前置条件和检索成本的评估方法。
