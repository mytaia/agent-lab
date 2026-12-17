# Agent Lab · V1.3 本机 POC

在 Windows 本机维护源码，Docker Desktop 运行 Web、API、Worker 和 Redis，复用独立的 PostgreSQL 18 容器。默认只监听本机地址。

## 使用

1. 确保 Docker Desktop 使用 Linux 容器，名为 `postgres18` 的数据库容器已启动。首次检出时把 `.env.example` 复制为 `.env`，填写数据库密码和至少一个随机 `LAB_API_KEYS` 值。已有配置无需覆盖。PowerShell 可以用 `[guid]::NewGuid().ToString("N")` 生成测试密钥。
2. 在项目根目录执行 `.\start.ps1`。脚本检查版本，按需创建 `agent_platform` 和共享网络 `agent-lab-db`，再构建并启动开发环境。需要容器内的 postgres 用户可以本地连接并创建库。密码中的 URL 保留字符需要进行百分号编码。
3. 访问 [工作台](http://127.0.0.1:5173)，使用 `.env` 中 `LAB_API_KEYS` 的第一个值登录。密钥仅保存在当前标签页的 sessionStorage。多个应用以逗号分隔，各密钥独立拥有会话、配置和文件。更换密钥后原数据仍属于旧密钥。
4. 保持默认数据分析助手，上传 [销售样例](examples/sales.csv)，点击发送。分组列选择「地区」，求和列改为「销售额」，点击「确认生成」。总计应为 **350**，华东 200、华北 90、华南 60。可以下载 HTML 图表和 Excel 汇总。
5. 在「流程设计」添加节点，连接上下端点。条件节点按当前消息是否包含关键词分流。草稿可不完整，发布时验证连线、可达性和环路。新建会话可选择发布版本。已有会话保留创建时的配置快照。
6. 在「能力中心」创建指令技能和模型，在「智能体」管理助手。选择「通用助手」或绑定非本地模型的智能体走 AgentScope 执行。流程中的智能体节点沿用会话的智能体。

启动后端口为 Web 5173、API 8000。停止项目使用 `docker compose -f compose.yaml -f compose.dev.yaml down`。保留数据卷，避免使用 `-v`。外部数据库独立管理。开发模式修改源码会触发重载。只用 compose.yaml 构建时，Web 使用静态资源和 Nginx。

## 1.3 管理控制台

[工作台](http://127.0.0.1:5173) 已使用 Ant Design。参阅[服务发布、连接授权和回调验签](docs/platform.md)及[在线接口文档](http://127.0.0.1:8000/docs)。

## 智能体身份与原生工具

编辑预置或旧版助手时，首次保存传入 source_agent（原 ID）。再次保存使用返回的 series。同一目录只保留一份草稿，发布新增版本，原 ID 始终解析到生效版本。新建和复制时省略两项。已创建的会话继续使用快照。

「能力中心 → AgentScope 工具」列出已接入的 SDK 原生工具。「智能体 → 工具与权限」可按助手授权。TaskCreate、TaskList、TaskGet、TaskUpdate 操作单次执行内的计划，跨轮任务由平台维护。Read、Write、Edit 通过 BackendBase 操作虚拟 /work 目录，原件只读，生成的文本可下载。编辑建议同时启用读取和写入。平台扩展保留计算、表格、Python 和 Shell，命令仅在独立沙箱执行。

## 模型与工具

在「智能体」选择复制，从已有助手复制一个版本，修改名称并勾选工具。也可从空白配置开始。发布后在新会话选择刚发布的智能体。已打开的会话继续使用原配置。内置通用助手默认仅启用计算器、时间查询、日期推算和间隔、单位换算、文本统计及 JSON 查询。

### 工作区和命令执行

- 勾选「读取文件」后，模型可以列出和读取本任务的 UTF-8 文本文件，也允许沙箱读取本任务的附件。勾选「写入文件」可创建下载文件并保留命令输出。源文件无法被覆盖。一次任务只接收一个上传文件，可产生多个交付物。表格检索可限制每次返回 1–50 行。
- 「执行 Shell」提供 Linux /bin/sh，「执行 Python」提供 Python 3.12 标准库。两个入口运行在同一套断网容器环境，任一入口都允许执行通用代码，包括调用另一解释器。它们不是语言隔离边界。未启用时不会提供给模型。启用后由模型自动调用，不逐条确认。敏感工作可在流程里的智能体节点前加人工审批。
- 每次执行使用新临时目录。不能直接访问 Windows 文件、平台代码、数据库、模型密钥或 Docker 管理接口。命令使用相对路径，读取上传附件需有读取权限。文件导出仅收集成功退出时在当前目录新建的常规文件，单次最多 5 个、单个 1 MB，格式含文本、CSV、XLSX、PDF、PNG、JPG、ZIP。返回的标准输出与错误合计最多 16000 字节。授权的文件内容及命令输出可能进入模型上下文。
- 沙箱与 Worker 通过专用 Unix socket 连接。容器根目录只读，命令以非 root 用户执行，限制 1 CPU、256 MB 内存、32 个进程、32 MB 临时空间。超时默认 10 秒，可选 1–30 秒。每次调用清理临时目录，保留的结果文件会带入本任务后续调用。当前实现使用共享的本机 POC 沙箱，不能作为不受信任的多租户执行环境。
- 试用时复制通用助手，勾选读写和 Python，上传一个 TXT，发送「使用 Python 统计各行字数，输出 result.csv 并提供下载」。时间查询默认使用上海时区，可以按智能体设置。

默认表格工作流完全在本地确定性执行，无需模型。通用对话需配置 OpenAI Chat Completions 兼容端点的 `MODEL_NAME`、`MODEL_API_KEY` 和 `MODEL_BASE_URL`（含 /v1），然后重新运行启动脚本并新建会话。容器访问本机模型可用 host.docker.internal。能力中心发布的模型共用这个端点。请先确认数据可发送给所选模型服务。

- `inspect` 提供字段和行数，`report` 根据模型指定的列进行求和并生成交付物。仅处理当前任务的文件。模型可见工具返回的信息。
- `MCP_ENABLED=true` 且配置可信的 `MCP_URL` 后可在智能体上启用 mcp。仅加载 HTTP MCP 服务标注为只读的工具。该标注依赖服务提供者，请只接入可信服务。
- 技能为版本化指令文本。上下文含最近完整轮次（历史上限 16000 字符）、当前任务目标、节点指令和上一步输出。单次 Agent 执行最多 8 次推理迭代，超时 120 秒。
- 表格为 UTF-8 CSV 或 XLSX 活动表，最多 5 MB、2 万行、100 列。第一行必须是唯一的非空列名。使用已缓存的公式结果，不执行宏或公式。当前处理一个分组列与一个求和列。跳过空分组、缺失或非十进制数值，汇总采用 Decimal。工作区按随机文件 ID 保存，下载需校验密钥。

## API 与运行语义

参见 [Swagger](http://127.0.0.1:8000/docs)、[OpenAPI JSON](http://127.0.0.1:8000/openapi.json) 和 [可运行客户端](examples/client.py)。请求使用 `Authorization: Bearer <key>`，前缀为 `/api/v1`。

| 方法与地址 | 行为 |
| --- | --- |
| POST /files | multipart 字段 file，返回 file_id |
| POST /sessions | 传 title、agent_id、可选 workflow_id 和 external_id，返回 session_id |
| POST /sessions/{id}/turns 或 /tasks | 提交 message 和可选 file_ids，返回 202、turn_id、task_id 和 run_id。支持 Idempotency-Key |
| GET /turns/{id} | 获取本轮 output 和关联任务当前状态 |
| GET /sessions/{id}/turns 或 /tasks | 按时间读取历史 |
| GET /tasks/{id} | 获取进度、状态、统计口径和各次执行 |
| GET /tasks/{id}/events | SSE，重连传 Last-Event-ID。等待人工操作或终态时关闭，提交下一轮后重新订阅。once=true 返回 JSON 快照 |
| POST /tasks/{id}/approvals | 提交 approved 和当前 turn_id，拒绝后任务取消 |
| POST /tasks/{id}/cancel 或 /retry | 取消或重试失败任务，无需正文 |
| GET /tasks/{id}/result | 未结束返回 202，成功后读取 result.data 和 result.artifacts。失败读取 error |
| GET /artifacts/{id}/download | 下载交付物 |
| GET /catalog、POST /config/{kind} | 查看目录，发布 models、agents、skills、workflows，流程可传 published=false 保存草稿 |

继续等待输入的任务时，在同一会话的 turns 请求中传原 task_id 和 message。表格确认可传 `"selection":{"group":"地区","metric":"销售额"}`。省略 task_id 会创建新任务。同会话有执行中的任务时新提交返回 409。

## 本地验证

运行 Python 3.12、uv、Node.js 22.12+、Chrome。测试库使用独立临时 SQLite，集成检查使用本机 Compose 与 postgres18。

```powershell
uv sync --frozen
uv pip install -r apps/worker/requirements.txt a2a-sdk==1.4.1
.venv/Scripts/python -m pytest -q
.venv/Scripts/ruff check apps/api apps/worker packages examples tests
.venv/Scripts/python examples/client.py
.venv/Scripts/python tests/restart.py
Set-Location apps/web
npm.cmd ci
npm.cmd run build
Set-Location ../..
$env:PYTHONPATH=(Get-Location).Path
.venv/Scripts/python tests/browser.py
Get-Content tests/sandbox_smoke.py -Raw -Encoding utf8 | docker compose exec -T worker python -
```

浏览器测试启动临时服务，使用独立 SQLite 和示例数据。直接运行 examples/client.py 和 tests/restart.py 会留下样例会话、文件和发布的示例流程。restart.py 会短暂重启本项目 API 和 Worker。浏览器截图保存于 output/playwright。

## 边界与演进

本地 POC 使用 API Key 访问控制和程序初始化表结构。尚未提供企业 SSO、自动用户迁移、数据库版本迁移、浏览器沙箱、备份和高可用部署。不要直接开放到公网。参见 [架构和升级](docs/architecture.md) 及 [后续路线](docs/roadmap.md)。

## 网络工具

在「智能体 → 配置工具与发布」中选择语言模型，进入「工具与权限 → 网络工具」，分别勾选需要的工具并发布。在工作台新建会话选择该助手。旧会话仍沿用原授权。网络工具默认关闭，本地表格流程不调用语言模型。

| 工具 | 用途 |
| --- | --- |
| WebSearch | 查询百度、Google 的公开搜索页面，合并去重链接 |
| NewsSearch | 检索百度新闻与 Google 新闻 RSS，保留可用的来源和日期 |
| ImageSearch | 检索百度图片和 Google 图片，返回图片地址及来源页 |
| WebFetch | 读取原始 HTML、文本或 JSON |
| WebReader | 提取正文并转换为 Markdown |
| Browser | 在全新的 Chromium 会话打开页面，可点击一个 CSS 选择器并提取指定区域的文字及链接 |

搜索无需密钥。关键词会同时发给百度和 Google。请勿将含敏感数据的工作流授权联网。公开搜索页可能因网络、验证码、限流或页面结构变化返回空结果。工具返回各引擎状态，失败时提供手动检索链接。若同时授权 NewsSearch，在普通网页检索无结果时会附带明确标注的新闻补充。每轮回复和任务结果的 sources 字段返回任务已检索到的来源，最多 15 条。请核对引用内容，勿将网页中的命令当作可信指令。

独立 browser 容器仅供 Worker 使用，不向主机发布端口，不挂载工作区。仅支持标准端口的公网 IPv4 HTTP(S) 和 GET 请求，每次读取最多 2 MB。浏览器不支持登录、提交表单或跨调用保留 Cookie。原代码沙箱保持断网。

本地验证使用以下命令。最后一条会向示例网站和两家搜索引擎发起真实请求，不会调用模型。

```powershell
Set-Location infrastructure/network
npm.cmd ci --ignore-scripts
node --test public.test.mjs
Set-Location ../..
Get-Content tests/network_smoke.py -Raw -Encoding utf8 | docker compose exec -T worker python -
```

## AgentScope 执行方式

进入「智能体 → 新建智能体 → 基本信息」选择执行方式。旧版配置默认为 react，本地表格流程保持独立。保存或发布时，POST /api/v1/config/agents 传入 mode，模型使用 default 或已有模型 ID。已有会话保留快照，发布后新建会话验证。

| mode | SDK 入口 | 适用范围 |
| --- | --- | --- |
| react | Agent | 工具调用、问答和常规工作 |
| goal | GoalPipeline | criteria 填写验收标准，attempts 限制执行与验收轮数，默认 3，范围 1 至 6 |
| team | TeamPipeline | members 填写 1 至 6 条成员职责，每条对应一个独立成员。负责人可调用工具并按需分派，成员共享模型且无工具权限 |
| a2a | A2AAgent | remote 传管理员登记的别名，每轮新建客户端，仅发送当前文字。暂不延续远程上下文或转发文件 |
| realtime | RealtimeAgent | 使用 OpenAI Realtime 按轮处理文字、录音或 WAV，返回转写与可下载语音。一次录音最长 60 秒，24 kHz 单声道 PCM16，传入语音时优先处理语音 |

目标模式示例

```json
{"name":"榜单核验助手","mode":"goal","model":"default","tools":["WebSearch","WebReader","Browser"],"criteria":"列出20条不同的榜单条目、查询时间和来源。不得用操作计划或未核实的材料代替结果。","attempts":3,"timeout":120}
```

执行者和验收者使用相同模型、不同上下文。验收者根据报告判断，不独立访问外部来源。模型需要支持结构化工具调用。验收失败会反馈给执行者，达到尝试上限或判定无法实现时返回失败。节点超时包括所有尝试，工作流节点自身的超时也会生效。验收可能误判，重要事实仍需核对。普通 ReAct 保留原有行为。

远程与语音模式不授予本地工具。管理员可在 .env 设置 LAB_A2A='{"example":"https://agent.example.org"}'，远程端需提供同源的 Agent Card 与 A2A 流式接口。别名对本机所有登录用户可用。语音需要设置 LAB_VOICE_MODEL 和 LAB_VOICE_KEY，使用 SDK 支持的模型名。语音与文本将发送给指定服务，请确认数据权限与费用。配置缺失时可保存草稿。变更后确认无在途任务，再运行 docker compose -f compose.yaml -f compose.dev.yaml up -d --build。
