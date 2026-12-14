# 运行与升级约束

- API 通过 FastAPI 处理身份、输入和状态查询。Redis Streams 通知 Worker。PostgreSQL 的 lab_records 保存平台的配置、会话、轮次、任务、执行、文件索引和事件，工作区卷保存文件。API 和 Worker 共享平台协议，AgentScope 只在 Worker 的适配层加载。
- 提交时锁住会话，检查并发和幂等键。数据库事务提交之后发送通知。Worker 空闲时轮询数据库并等待 Redis 通知，使用 SKIP LOCKED 认领任务，180 秒租约配合执行令牌阻止旧进程写回。Redis 丢失通知不丢失任务。
- 每个节点完成时记录下一节点、阶段结果和进度。等待输入或审批时结束本轮并释放 Worker。恢复时创建新轮次和 Run。手动重试保留旧的失败轮次。运行中崩溃后等租约到期，可能重新执行未提交的节点。取消在平台检查点生效，不能撤回已发出的模型请求。
- 流程为有向无环图。支持 start、inspect、input、approval、condition、agent、report、transform、parallel、loop、connector、subflow、end。条件支持消息和变量比较。审批、应用身份及出站事件详见[平台说明](platform.md)。平台不保存模型私有推理过程。事件中保留可见响应片段、工具和步骤记录。
- 原始输入及报表使用唯一 ID 作为磁盘路径。卷与源码分离。开发模式仅以只读方式挂载 Python 源码，不向应用挂载 Docker Socket。数据库和文件卷应成对备份。

## 升级 AgentScope

1. 保留当前 Worker 镜像和 requirements.txt。使用独立临时环境运行候选版本，例如
   `uv run --no-project --python 3.12 --with-requirements apps/api/requirements.txt --with "agentscope==2.0.10" --with pytest python -m pytest -q`。
2. 使用本地模拟模型端点验证真实 SDK 流式回复、工具计算与结构化交付物。核对检查点恢复、跨密钥隔离、历史轮次、审批、重试和取消。若公开接口发生不兼容变化，仅调整 packages/adapters/agentscope.py。禁止改动 site-packages 或依赖私有接口。
3. 通过 `uv pip compile pyproject.toml apps/worker/requirements.in --universal -o apps/worker/requirements.txt` 锁定候选依赖。检查实际差异，保持 API 依赖不变。升级前等待在执行的任务结束或进入等待状态。
4. 运行 `docker compose -f compose.yaml -f compose.dev.yaml up -d --no-deps --build worker`，使用已有会话验证续接和结果读取。异常时恢复旧锁和适配层后重建旧 Worker。多版本并行调度留待第三阶段。
