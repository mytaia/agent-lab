# Agent Lab 1.3 使用指南

打开[工作台](http://127.0.0.1:5173)和[Swagger UI](http://127.0.0.1:8000/docs)。所有业务路径以 `/api/v1` 开头。开发环境在工程根目录用 `docker compose -f compose.yaml -f compose.dev.yaml up -d` 应用环境配置，先确认没有在途任务。

## 配置并发布助手

1. 在「智能体」选择新建或复制，设置名称、标签、提示词、模型、工具、技能、执行限制和输出格式。试运行会保存草稿并创建测试会话，会真实调用已授权的模型和工具。
2. 发布后使用目录 ID 创建会话，服务端解析当前生效版本。也可传已发布的版本 ID。回滚改变新会话的默认版本，已有会话保留快照。停用会阻止新建和已绑定服务的新调用。
3. 在「流程设计」配置变量和分支。映射示例为 `{"city":"{{input.city}}","amount":"{{sales.0.amount}}"}`，其中 input 来自任务 params，sales 是并行节点的输出名。并行按声明顺序返回 2 至 6 个分支结果。循环上限 20，使用 item 和 index。子流程仅支持单层只读数据处理流程，须显式传入参数。例如用 `{"rows":"{{input.rows}}"}` 将父流程的行数组传给子流程。单节点测试会真的发出只读请求，其他部分节点仅预览输入。
4. 在「开放平台 → 服务发布」固定助手和流程版本。更新助手后需要重新发布服务并给应用授权。使用「应用管理」设置服务范围、累计任务配额、回调及入站开关。立即保存只展示一次的应用密钥。轮换保留应用 ID、历史任务、已用额度和文件。

## 连接与凭据

默认没有允许的外部目标。可按需在 .env 加入以下配置，示例域名和占位符需要替换。只添加自己信任且容器可访问的源，含协议和非默认端口，不含路径和尾部斜杠。

```dotenv
LAB_ORIGINS=https://data.example.org,https://crm.example.org
LAB_CREDENTIALS='{"sales":{"origin":"https://data.example.org","token":"<连接令牌>"},"events":{"purpose":"webhook","origin":"https://crm.example.org","token":"<独立签名密钥>"}}'
```

- 首个 LAB_API_KEYS 登录身份可以审核市场和绑定凭据。其他登录身份也能访问白名单内的无凭据服务，请勿放行不设防的内部接口。管理员绑定连接时选择 sales，配置回调时选择 events。凭据不写入模板。不要把秘密放在地址、提示词、参数或工具输出中。
- 在「连接器」添加 MCP Streamable HTTP 端点或返回 JSON 的 HTTP 接口。测试 HTTP POST 仅发送 OPTIONS。MCP 仅将明确声明 readOnlyHint 的工具视为只读，服务端声明需要可信。勾选授权后再绑定给助手或工作流，每次调用重新检查授权。
- 写入通过独立连接器节点执行。检查目标与参数后再审批。HTTP 写请求携带 Idempotency-Key。已发出但结果不确定时需先核对业务系统，平台不能保证外部系统只执行一次。
- LAB_IDENTITIES 可将登录密钥摘要映射到固定主体。摘要为 SHA256(json.dumps(token).encode()) 的十六进制值，默认主体即原摘要。迁移已有账号时把新摘要映射到原摘要，再撤下旧密钥。禁止将不同用户映射到同一主体或使用 application_ 前缀。应用密钥请直接在页面轮换。

## 由其他应用发起任务

以下 PowerShell 示例使用无需文件的服务，应用密钥和服务 ID 分别从环境变量读取。每个新业务请求使用不同的幂等键，同一请求重试时保持请求体和键不变。

```powershell
$base = 'http://127.0.0.1:8000/api/v1'
$headers = @{ Authorization = "Bearer $env:APP_KEY"; 'Idempotency-Key' = 'weekly-2026-49' }
$body = @{ message = '生成本周汇总'; params = @{city='上海'} } | ConvertTo-Json -Depth 4
$r = Invoke-RestMethod "$base/services/$env:SERVICE_ID/tasks" -Method Post -Headers $headers -ContentType 'application/json; charset=utf-8' -Body $body
Invoke-RestMethod "$base/turns/$($r.turn_id)" -Headers $headers
Invoke-RestMethod "$base/tasks/$($r.task_id)/result" -Headers $headers
```

表格分析先用同一应用密钥 POST /files 上传 multipart 字段 file，再将 file_ids 数组加入请求。返回 202 后可 GET /tasks/{task_id}/events 订阅 SSE。等待输入时 POST /sessions/{session_id}/turns，带原 task_id、新 message、可选 selection 和新的幂等键。等待审批时由应用管理者从调用日志查看，或 POST /applications/{application_id}/tasks/{task_id}/approvals，传 turn_id 和布尔值 approved。应用不能自行审批。独立启用入站后也可以 POST /hooks/{service_id}，认证和幂等要求相同。

## 出站 Webhook

可选择 task.waiting_input、task.waiting_approval、task.succeeded、task.failed、task.cancelled。事件与任务同事务落库。接收端对原始请求体按下式验签，再检查时间偏差并按 event_id 去重。返回 2xx 表示接收成功，失败最多自动投递 5 次，可到「Webhook 投递」手动重投。

```python
import hashlib, hmac, time

def verify(secret, headers, raw_body):
    ts = headers.get("X-Lab-Time", "")
    expected = hmac.new(secret.encode(), ts.encode() + b"." + raw_body, hashlib.sha256).hexdigest()
    return (hmac.compare_digest(expected, headers.get("X-Lab-Signature", ""))
            and ts.isascii() and ts.isdecimal() and abs(time.time() - int(ts)) < 300)
```

事件仅含事件类型和关联 ID。以应用密钥查询任务结果和下载交付物。接收端须容忍重复和乱序。

## 内部市场

按同一名称和类型再次提交产生新版本。管理员审核后，其他账号可以查看模板和权限，重新绑定自己的连接并安装。安装旧版可回退。分享前应人工检查文本、示例与映射中的敏感数据。自定义模型回退到默认模型，私有技能需单独配置，含子流程的模板需展开。插件只支持声明式清单，例如 `{"requires":"1.3","tools":["calculate"],"instructions":"核对合计","mcp_tools":[]}`。不加载第三方可执行代码。

