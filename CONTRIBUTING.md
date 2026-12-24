# 开发与验证

源代码位于 [src/agent_knowledge](src/agent_knowledge/)。通用模块按用途命名，避免使用节点名、日期和实验批次。适配器从外部绑定现场参数。项目入口为 kb.py，包入口为 agent_knowledge.cli.main。

1. 新增验收只使用来源可核实的真实数据及原始问题，在全新隔离库运行。保留来源摘要、采集条件与未覆盖边界；历史合成用例和示例保留，本轮不执行。
2. 从仓库根目录执行 python -I -X utf8 -B scripts/check_real.py --data SOURCE --output NEW_DIRECTORY。SOURCE 为已核验摘要的 BoolQ 验证集；NEW_DIRECTORY 必须不存在且位于源码仓库之外。可用 scripts/fetch_real.py --output SOURCE 获取固定公开版本；仅创建新文件。
3. 验收覆盖真实批量预览、提交、原号核验、打包精读与分页、并发读取和后续实际归档的代次变化。核对只读阶段没有文件变化。没有实际观测的故障分支单列为未实测。
4. 发布前核对文件清单、历史及依赖，排除真实路径、凭据、数据、日志和测试产物。仅发布本仓库目录的审核结果，许可由权利人确认。
