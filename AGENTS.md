# Agent Lab 开发约束

- 仅 packages/adapters/agentscope.py 导入 AgentScope，使用公开 SDK。禁止修改依赖源码或将原生类型透传至平台接口。
- 复用外部 postgres18 和 agent_platform 库。测试使用隔离临时库。不得删除工作区卷、提交 .env 或输出密钥。
- 新增和重构页面统一使用 Ant Design（antd、@ant-design/icons），画布保留 React Flow。按整页迁移现有 Fluent UI 界面，保持中文、键盘操作、明暗主题和现有交互。
- 修改任务状态时同时检查幂等、并发、取消、跨密钥访问和检查点恢复。运行 README 中对应的测试。
- 集成测试使用示例数据。执行重启测试前确认没有其他正在使用的本机任务。
