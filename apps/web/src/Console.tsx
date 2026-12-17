import { useState, useEffect, useRef, ReactNode } from "react";
import {
  Button,
  Input,
  InputNumber,
  Select,
  Tag,
  Card,
  Empty,
  Space,
  Checkbox,
  Switch,
  Tabs,
  Alert,
  Modal,
  Table,
  Tooltip,
  Avatar,
  Typography,
  message,
} from "antd";
import {
  RobotOutlined,
  PlusOutlined,
  ArrowLeftOutlined,
  ApiOutlined,
  PlayCircleOutlined,
  CopyOutlined,
  SearchOutlined,
  ReloadOutlined,
} from "@ant-design/icons";
import { api, Data, download } from "./network";
import { ToolPicker } from "./Studio";
import { MarkdownReply } from "./MarkdownReply";

type Props = {
  catalog: Data;
  refresh: () => Promise<void>;
  fail: (e: Error) => void;
};
export function Field({
  label,
  children,
  hint,
}: {
  label: string;
  children: ReactNode;
  hint?: string;
}) {
  return (
    <label className="field">
      <span>{label}</span>
      {children}
      {hint && <small>{hint}</small>}
    </label>
  );
}
const fmt = (n: number) => (n ? new Date(n * 1000).toLocaleString() : "—");
const opt = (value: string, label = value) => ({ value, label });
const entries = (a: Data[]) =>
  a.map((x) => opt(x.id, x.name + (x.version ? " · v" + x.version : "")));
const options = (a: string[]) => a.map((x) => opt(x));
function targets(c: Data, write = false) {
  return (c.connections || [])
    .filter((x: Data) => x.enabled)
    .flatMap((x: Data) =>
      x.tools
        .filter((t: Data) => x.grants.includes(t.name) && (write || !t.write))
        .map((t: Data) =>
          opt(
            x.connector_id + "/" + t.name,
            x.name + " / " + t.name + (t.write ? " · 需审批" : ""),
          ),
        ),
    );
}
function title(name: string, desc: string, actions?: ReactNode) {
  return (
    <div className="between section-title">
      <div>
        <h2>{name}</h2>
        <p>{desc}</p>
      </div>
      {actions}
    </div>
  );
}
function Action({
  run,
  children,
  primary = false,
  disabled = false,
}: {
  run: () => Promise<any>;
  children: ReactNode;
  primary?: boolean;
  disabled?: boolean;
}) {
  const [busy, set] = useState(false);
  return (
    <Button
      disabled={disabled}
      type={primary ? "primary" : "default"}
      loading={busy}
      onClick={async () => {
        set(true);
        try {
          await run();
        } catch (e) {
          message.error((e as Error).message);
        } finally {
          set(false);
        }
      }}
    >
      {children}
    </Button>
  );
}
function useForm(start: Data) {
  const [f, set] = useState<Data>(start);
  const patch = (p: Data) => set((x) => ({ ...x, ...p }));
  function text(k: string, label: string, rows = 0, hint = "") {
    const props = {
      value: f[k] ?? "",
      onChange: (e: any) => patch({ [k]: e.target.value }),
    };
    return (
      <Field label={label} hint={hint}>
        {rows ? (
          <Input.TextArea rows={rows} {...props} />
        ) : (
          <Input {...props} />
        )}
      </Field>
    );
  }
  function select(k: string, label: string, opts: any[], multi = false) {
    return (
      <Field label={label}>
        <Select
          aria-label={label}
          mode={multi ? "multiple" : undefined}
          options={opts}
          value={f[k]}
          onChange={(v) => patch({ [k]: v })}
          allowClear={multi}
        />
      </Field>
    );
  }
  function number(k: string, label: string, min: number, max: number) {
    return (
      <Field label={label}>
        <InputNumber
          min={min}
          max={max}
          value={f[k]}
          onChange={(v) => patch({ [k]: v })}
        />
      </Field>
    );
  }
  const toggle = (k: string, label: string) => (
    <Checkbox
      checked={!!f[k]}
      onChange={(e) => patch({ [k]: e.target.checked })}
    >
      {label}
    </Checkbox>
  );
  return { f, set, patch, text, select, number, toggle };
}
const modes = [
  ["react","通用智能体","Agent · ReAct","按需调用工具，处理问答与日常工作。"],
  ["goal","目标驱动","GoalPipeline","执行后独立验收，未通过时携带反馈再次尝试。"],
  ["team","团队协作","TeamPipeline","负责人按需分派工作，成员独立分析，再汇总答复。"],
  ["a2a","远程智能体","A2AAgent","仅发送当前消息给管理员登记的远程服务。"],
  ["realtime","语音智能体","RealtimeAgent","每轮接收文字或单声道 24 kHz PCM16 WAV，返回语音和转写。"],
]
const blank = {
  mode:"react",
  criteria:"",
  attempts:3,
  remote:"",
  members:[] as string[],
  name: "",
  prompt: "",
  tools: [],
  skills: [],
  bindings: [],
  model: "default",
  timeout: 120,
  max_steps: 8,
  output_format: "markdown",
  tags: [],
  manager: "本人",
};
function AgentEditor({
  catalog: c,
  initial,
  refresh,
  close,
  fail,
}: Props & { initial: Data; close: () => void }) {
  const { f, set, patch, text, select, number, toggle } = useForm({
    ...blank,
    ...initial,
  });
  const [tab, change] = useState("basic"),
    [q, ask] = useState(""),
    [out, show] = useState<Data>(),
    [runs, list] = useState<Data[]>([]);
  const [file, attach] = useState<File>();
  const [saved, note] = useState("");
  const versions = (c.versions || [])
    .filter((x: Data) => f.series && x.series === f.series)
    .reverse();
  const folder = c.directories?.find((x: Data) => x.directory_id === f.series);
  const timer = useRef<number>(0);
  useEffect(() => () => clearTimeout(timer.current), []);
  async function refreshRuns() {
    if (f.series || initial.id)
      list(await api("agents/" + (f.series || initial.id) + "/runs"));
  }
  useEffect(() => {
    refreshRuns().catch(fail);
  }, [f.series]);
  async function save(published: boolean) {
    const cfg = await api("config/agents", {
      ...f,
      source_agent: f.series ? "" : initial.id || "",
      published,
      tools: f.model === "local" ? ["inspect", "report"] : f.tools,
      ...(external?{tools:[],skills:[],bindings:[],model:"default",output_format:"markdown"}:{}),
      remote:f.mode==="a2a"?f.remote:"",
    });
    set({ ...blank, ...cfg });
    note(published ? "已发布，新会话可以使用此版本。" : "已保存草稿");
    await refresh();
    return cfg;
  }
  async function release(id: string, enabled = true) {
    await api(
      "agents/" +
        f.series +
        "/release?version_id=" +
        id +
        "&enabled=" +
        enabled,
      {},
    );
    await refresh();
    note(enabled ? "当前发布版本已更新" : "已停用");
  }
  async function poll(tid: string) {
    const task = await api("tasks/" + tid);
    const trace = await api("tasks/" + tid + "/events?once=true");
    show({ ...task, trace });
    if (["queued", "running"].includes(task.status))
      timer.current = window.setTimeout(() => poll(tid).catch(fail), 1000);
    else await refreshRuns();
  }
  async function debug() {
    clearTimeout(timer.current);
    let ids: string[] = [];
    if (file) {
      const data = new FormData();
      data.set("file", file);
      ids = [(await api("files", data)).file_id];
    }
    const cfg = await save(false);
    const session = await api("sessions", {
      agent_id: cfg.id,
      preview: true,
      title: "试运行 · " + f.name,
    });
    const a = await api("sessions/" + session.session_id + "/turns", {
      message: q || f.input_example || "你好",
      file_ids: ids,
    });
    await poll(a.task_id);
  }
  const external=["a2a","realtime"].includes(f.mode)
  const unavailable=(f.mode==="a2a"&&!c.remotes?.includes(f.remote))||(f.mode==="realtime"&&!c.voice_model)
  const panes = [
    {
      key: "basic",
      label: "基本信息",
      children: (
        <>
          {text("name", "名称")}
          {f.model==="local" ? <Alert type="info" title="本地表格流程" description="在模型与指令中选择语言模型后可切换 AgentScope 执行方式。"/> :
          <div role="group" className="field" aria-label="执行方式"><span>执行方式</span><small></small>
            <div className="runtime-choices">
              {modes.map(([key,name,sdk])=><button type="button" key={key} aria-pressed={f.mode===key} onClick={()=>patch({mode:key})}><b>{name}</b><small>{sdk}</small></button>)}
            </div>
            <small>{modes.find(m=>m[0]===f.mode)?.[3]}</small>
          </div>}
          {f.mode==="goal" && <>
            {text("criteria","验收标准",4,"例如必须列出 20 条带出处的结果，只有计划或缺少条目时不得通过。")}
            {number("attempts","最多执行与验收轮数",1,6)}
          </>}
          {f.mode==="team" && <div role="group" className="field" aria-label="成员职责"><span>成员职责</span><small>成员使用同一模型，仅负责人可使用授权工具。每个成员单独描述，最多 6 人。</small>
            {f.members.map((role:string,i:number)=><div className="between" key={i}><Input.TextArea aria-label={"成员 "+(i+1)} rows={2} maxLength={600} value={role} onChange={e=>patch({members:f.members.map((v:string,j:number)=>i===j?e.target.value:v)})}/><Button onClick={()=>patch({members:f.members.filter((_:string,j:number)=>j!==i)})}>移除</Button></div>)}
            <Button disabled={f.members.length>=6} onClick={()=>patch({members:[...f.members,""]})}>添加成员</Button>
          </div>}
          {f.mode==="a2a" && select("remote","远程服务",options(c.remotes||[]))}
          {f.mode==="realtime" && <p>OpenAI Realtime · {c.voice_model || "未配置"}</p>}
          {external && <Alert type={unavailable?"warning":"info"} title={unavailable?(f.mode==="a2a"?"请在 .env 登记 LAB_A2A 服务，可先保存草稿":"请配置 LAB_VOICE_MODEL 和 LAB_VOICE_KEY，可先保存草稿"):"独立服务"} description="保存后将清除本地工具、技能、连接器和 JSON 输出设置。"/>}
          {text("description", "用途", 3)}
          {text("manager", "负责人")}
          {text("avatar", "头像文字")}
          <Field label="标签">
            <Select
              mode="tags"
              value={f.tags}
              onChange={(tags) => patch({ tags })}
            />
          </Field>
        </>
      ),
    },
    {
      key: "model",
      label: "模型与指令",
      children: (
        <>
          {!external && select("model", "模型", entries(f.mode==="react"?c.models:c.models.filter((m:Data)=>m.id!=="local")))}
          {text("prompt", "系统提示词", 10)}
          {!external && select("skills", "技能", entries(c.skills), true)}
        </>
      ),
    },
    {
      key: "tools",
      label: "工具与权限",
      children: (
        <ToolPicker
          catalog={c}
          form={f}
          update={(key, value) => patch({ [key]: value })}
        />
      ),
    },
    {
      key: "connections",
      label: "数据与连接",
      children: (
        <>
          {select("bindings", "授权的只读连接器工具", targets(c), true)}
          <p>可在连接器中心发现工具。外部写入需使用流程节点审批。</p>
        </>
      ),
    },
    {
      key: "limits",
      label: "执行策略",
      children: (
        <>
          {number("max_steps", "最多推理步数", 1, 30)}
          {number("timeout", "模型执行超时（秒）", 5, 120)}
          {toggle("require_approval", "智能体节点执行前需要确认")}
        </>
      ),
    },
    {
      key: "io",
      label: "输入输出",
      children: (
        <>
          {text("input_example", "示例输入", 4)}
          {select("output_format", "输出格式", [
            opt("markdown", "Markdown"),
            opt("json", "JSON 对象"),
          ])}
        </>
      ),
    },
    {
      key: "history",
      label: "版本与运行",
      children: (
        <>
          <h3>版本历史</h3>
          {versions.map((v: Data) => (
            <div className="between line" key={v.id}>
              <span>
                {v.published ? "v" + v.version : "草稿"} · {fmt(v.created)}
              </span>
              <Button onClick={() => set({ ...blank, ...v })}>载入</Button>
              {v.published &&
                (v.id === folder?.active ? (
                  <Tag color="blue">当前</Tag>
                ) : (
                  <Action run={() => release(v.id)}>回滚</Action>
                ))}
            </div>
          ))}
          {folder && (
            <Action run={() => release("", !folder.enabled)}>
              {folder.enabled ? "停用智能体" : "重新启用"}
            </Action>
          )}
          <h3>最近任务</h3>
          {runs.map((r) => (
            <details key={r.task_id}>
              <summary>
                {r.goal} · {r.status}
              </summary>
              <pre>{JSON.stringify(r.result || r.error, null, 2)}</pre>
            </details>
          ))}
        </>
      ),
    },
  ];
  return (
    <div className="page">
      <div className="between section-title">
        <Space>
          <Button icon={<ArrowLeftOutlined aria-hidden="true" />} onClick={close}>
            返回
          </Button>
          <h2>{f.name || "新建智能体"}</h2>
          <Tag>{f.published ? "已发布" : "编辑中"}</Tag>
        </Space>
        <Space wrap>
          <Action run={() => save(false)}>保存草稿</Action>
          <Action primary disabled={!f.name.trim()||unavailable} run={() => save(true)}>
            发布版本
          </Action>
        </Space>
      </div>
      {saved && <Alert type="success" title={saved} closable />}
      <div className="editor-grid">
        <Card>
          <Tabs
            activeKey={tab}
            onChange={change}
            items={panes.filter(p=>!external||!["tools","connections","io",...(f.mode==="a2a"?["model"]:[])].includes(p.key)).map((p) => ({
              ...p,
              children: <div className="form-stack">{p.children}</div>,
            }))}
          />
        </Card>
        <Card title="试运行" extra={<PlayCircleOutlined />}>
          <div className="form-stack">
            <Input.TextArea
              rows={4}
              placeholder={f.input_example || "输入测试问题"}
              value={q}
              onChange={(e) => ask(e.target.value)}
            />
            <input
              type="file"
              aria-label="试运行附件"
              onChange={(e) => attach(e.target.files?.[0])}
            />
            <Action disabled={!f.name||unavailable} primary run={debug}>
              保存草稿并试运行
            </Action>
            {out && (
              <>
                <Tag color="blue">{out.status}</Tag>
                {out.status === "waiting_approval" && (
                  <Action
                    run={async () => {
                      await api("tasks/" + out.task_id + "/approvals", {
                        approved: true,
                        turn_id: out.turn_id,
                      });
                      await poll(out.task_id);
                    }}
                  >
                    批准试运行
                  </Action>
                )}
                {out.status === "waiting_input" && (
                  <Action
                    run={async () => {
                      await api("sessions/" + out.session_id + "/turns", {
                        message: q || "确认",
                        task_id: out.task_id,
                      });
                      await poll(out.task_id);
                    }}
                  >
                    提交补充输入
                  </Action>
                )}
                <MarkdownReply
                  text={
                    out.result?.summary ||
                    out.error ||
                    out.trace
                      ?.filter((e: Data) => e.type === "turn.completed")
                      .at(-1)?.text ||
                    ""
                  }
                />
                {out.artifacts.map((a: Data) => (
                  <Action key={a.artifact_id} run={() => download(a)}>
                    {a.name}
                  </Action>
                ))}
                <details>
                  <summary>运行轨迹</summary>
                  <pre>{JSON.stringify(out.trace, null, 2)}</pre>
                </details>
              </>
            )}
          </div>
        </Card>
      </div>
    </div>
  );
}
export function Agents(props: Props) {
  const c = props.catalog;
  const [edit, open] = useState<Data>(),
    [search, filter] = useState(""),
    [status, choose] = useState("全部状态");
  if (edit)
    return (
      <AgentEditor {...props} initial={edit} close={() => open(undefined)} />
    );
  const rows = [
    ...c.agents.filter((x: Data) => !x.series && !c.directories?.some((d: Data) => d.source_agent === x.id)),
    ...(c.directories || []).map((d: Data) => {
      const version = c.versions.filter(
        (x: Data) => x.series === d.directory_id,
      );
      const draft = version.find((x: Data) => !x.published);
      return {
        ...(draft ||
          version.find((x: Data) => x.id === d.active) ||
          version.at(-1)),
        state: !d.enabled ? "已停用" : draft ? "草稿" : "已发布",
      };
    }),
  ].filter(
    (x) =>
      (status === "全部状态" || status === (x.state || "已发布")) &&
      [x.name, x.manager, ...(x.tags || [])]
        .join(" ")
        .toLowerCase()
        .includes(search.toLowerCase()),
  );
  return (
    <div className="page">
      {title(
        "智能体",
        "管理配置、调试工具并发布可复用的智能体。",
        <Button
          type="primary"
          icon={<PlusOutlined aria-hidden="true" />}
          onClick={() => open({ ...blank })}
        >
          新建智能体
        </Button>,
      )}
      <div className="filters">
        <Input
          prefix={<SearchOutlined />}
          placeholder="搜索名称、负责人、标签"
          value={search}
          onChange={(e) => filter(e.target.value)}
          allowClear
        />
        <Select
          value={status}
          options={options(["全部状态", "已发布", "草稿", "已停用"])}
          onChange={choose}
        />
      </div>
      <div className="cards">
        {rows.map((a) => (
          <Card
            key={a.id}
            title={
              <Space>
                <Avatar shape="square" size={40}>
                  {a.avatar || <RobotOutlined />}
                </Avatar>
                {a.name}
              </Space>
            }
            extra={
              <Tag color={a.state === "已停用" ? "default" : a.state === "草稿" ? "gold" : "green"}>
                {a.state || "已发布"}
              </Tag>
            }
          >
            <p>{a.description || a.prompt || "尚未填写介绍"}</p>
            <div className="chips">
              <Tag>{a.model==="local"?"表格流程":modes.find(m=>m[0]===(a.mode||"react"))?.[1]}</Tag>
              {a.tags?.map((x: string) => (
                <Tag key={x}>{x}</Tag>
              ))}
            </div>
            <p>
              {a.manager || "平台"} ·{" "}
              {c.models.find((m: Data) => m.id === a.model)?.name} ·{" "}
              {a.tools.length} 个工具
            </p>
            <small>
              v{a.version || 1} · {a.created ? fmt(a.created) : "预置配置"}
            </small>
            <small>最近运行　{fmt(c.activity?.[a.series || a.id])}</small>
            <div className="between line">
              <Button type="link" onClick={() => open(a)}>
                配置工具与发布
              </Button>
              <Tooltip title="复制为新智能体">
                <Button
                  aria-label="复制"
                  icon={<CopyOutlined aria-hidden="true" />}
                  onClick={() =>
                    open({
                      ...a,
                      name: a.name + " 副本",
                      id: "",
                      series: "",
                      source_agent: "",
                      published: false,
                    })
                  }
                />
              </Tooltip>
            </div>
          </Card>
        ))}
      </div>
      {!rows.length && <Empty />}
    </div>
  );
}
export function Resources({ catalog: c, refresh }: Props) {
  const [kind, choose] = useState("models");
  const { f, set, text } = useForm({});
  return (
    <div className="page">
      {title(
        "能力中心",
        "管理模型、指令技能与 AgentScope 可用工具。",
      )}
      <Tabs
        activeKey={kind}
        onChange={(v) => {
          choose(v);
          set({});
        }}
        items={[
          { key: "models", label: "模型管理" },
          { key: "skills", label: "技能管理" },
          { key: "native", label: "AgentScope 工具" },
          { key: "network", label: "网络工具" },
        ]}
      />
      {(kind==="native" || kind==="network") ? <div className="cards">{c.tool_details.filter((t:Data)=>t[kind]).map((t:Data)=><Card key={t.id} title={t.name} extra={<Tag>{t.category}</Tag>}><code>{t.id}</code><p>{t.description}</p></Card>)}</div> : <div className="editor-grid">
        <div className="form-stack">
          {c[kind].map((r: Data) => (
            <Card
              key={r.id}
              title={r.name}
              extra={<Button onClick={() => set(r)}>复制配置</Button>}
            >
              {r.model || r.instructions || "未配置"}
            </Card>
          ))}
        </div>
        <Card title={kind === "models" ? "新建模型" : "新建技能"}>
          <div className="form-stack">
            {text("name", "名称")}
            {kind === "models"
              ? text("model", "模型标识")
              : text("instructions", "技能指令", 6)}
            <Action
              primary
              run={async () => {
                await api("config/" + kind, f);
                await refresh();
                set({});
                message.success("已发布");
              }}
            >
              发布版本
            </Action>
          </div>
        </Card>
      </div>}
    </div>
  );
}
function usePlatform(fail: Props["fail"]) {
  const [info, set] = useState<Data>({});
  const load = async () => set(await api("platform"));
  useEffect(() => {
    load().catch(fail);
  }, []);
  return { info, load };
}
export function Integrations({ catalog: c, refresh, fail }: Props) {
  const { info } = usePlatform(fail);
  const { f, text, set, select } = useForm({
    kind: "http",
    method: "GET",
    credential: "",
  });
  async function update(x: Data, patch: Data) {
    await api("connectors/" + x.connector_id + "/access", {
      enabled: x.enabled,
      grants: x.grants,
      ...patch,
    });
    await refresh();
  }
  return (
    <div className="page">
      {title(
        "连接器中心",
        "连接远程 HTTP MCP 与业务 API，按工具配置访问权限。",
      )}
      <div className="editor-grid">
        <div className="form-stack">
          {!c.connections?.length && (
            <Card>
              <Empty description="暂无连接，请在右侧创建" />
            </Card>
          )}
          {c.connections?.map((x: Data) => (
            <Card
              key={x.connector_id}
              title={
                <Space>
                  <ApiOutlined />
                  {x.name}
                  <Tag>{x.kind.toUpperCase()}</Tag>
                </Space>
              }
              extra={
                <Switch
                  checked={x.enabled}
                  checkedChildren="启用"
                  unCheckedChildren="停用"
                  onChange={(enabled) => update(x, { enabled }).catch(fail)}
                />
              }
            >
              <p>{x.url}</p>
              {x.tools.map((t: Data) => (
                <div key={t.name} className="line">
                  <Checkbox
                    checked={x.grants.includes(t.name)}
                    onChange={(e) =>
                      update(x, {
                        grants: e.target.checked
                          ? [...x.grants, t.name]
                          : x.grants.filter((g: string) => g !== t.name),
                      }).catch(fail)
                    }
                  >
                    {t.name}
                  </Checkbox>
                  <Tag color={t.write ? "orange" : "green"}>
                    {t.write ? "需审批" : "只读"}
                  </Tag>
                  <p>{t.description}</p>
                  <details>
                    <summary>输入参数</summary>
                    <pre>{JSON.stringify(t.schema, null, 2)}</pre>
                  </details>
                </div>
              ))}
              <Action
                run={async () => {
                  const r = await api(
                    "connectors/" + x.connector_id + "/test",
                    {},
                  );
                  message.success(r.status);
                }}
              >
                测试连接
              </Action>
            </Card>
          ))}
        </div>
        <Card title="新建连接">
          <div className="form-stack">
            {text("name", "名称")}
            {select("kind", "连接类型", [
              opt("http", "HTTP API"),
              opt("mcp", "MCP · Streamable HTTP"),
            ])}
            {text(
              "url",
              "服务地址",
              0,
              "允许的来源：" +
                (info.origins?.filter(Boolean).join("、") ||
                  "请在 .env 设置 LAB_ORIGINS"),
            )}
            {select("credential", "服务端凭据", [
              opt("", "无"),
              ...options(info.credentials || []),
            ])}
            {f.kind === "http" && (
              <>
                {select("method", "请求方法", [
                  opt("GET", "GET · 读取"),
                  opt("POST", "POST · 审批后写入"),
                ])}
                {text("description", "工具用途及参数", 3)}
              </>
            )}
            <Action
              primary
              run={async () => {
                await api("connectors", f);
                await refresh();
                set({ kind: "http", method: "GET", credential: "" });
              }}
            >
              保存并发现工具
            </Action>
          </div>
        </Card>
      </div>
    </div>
  );
}
function JsonInput({
  value,
  change,
  label,
}: {
  value: any;
  change: (v: any) => void;
  label: string;
}) {
  const [str, set] = useState(JSON.stringify(value, null, 2)),
    [error, bad] = useState(false);
  return (
    <Field label={label} hint={error ? "JSON 格式有误，尚未应用" : ""}>
      <Input.TextArea
        status={error ? "error" : undefined}
        rows={5}
        value={str}
        onChange={(e) => {
          set(e.target.value);
          try {
            change(JSON.parse(e.target.value));
            bad(false);
          } catch {
            bad(true);
          }
        }}
      />
    </Field>
  );
}
export function NodeOptions({
  node: n,
  catalog: c,
  update,
}: {
  node: Data;
  catalog: Data;
  fail: Props["fail"];
  update: (p: Data) => void;
}) {
  const [scope, context] = useState<Data>({
      message: "测试",
      input: {},
      last: "测试",
    }),
    [result, show] = useState("");
  const type = n.kind;
  const map = ["agent", "transform", "connector", "subflow", "loop"].includes(
    type,
  );
  return (
    <>
      {type === "condition" && (
        <Field label="比较方式">
          <Select
            value={n.op || "contains"}
            options={[
              "包含",
              "等于",
              "大于",
              "大于等于",
              "小于",
              "小于等于",
            ].map((x, i) =>
              opt(["contains", "eq", "gt", "gte", "lt", "lte"][i], x),
            )}
            onChange={(op) => update({ op })}
          />
        </Field>
      )}
      {["condition", "loop"].includes(type) && (
        <Field label="变量路径">
          <Input
            value={n.field || ""}
            placeholder={type === "loop" ? "input.items" : "message"}
            onChange={(e) => update({ field: e.target.value })}
          />
        </Field>
      )}
      {type === "loop" && (
        <Field label="循环上限">
          <InputNumber
            min={1}
            max={20}
            value={n.limit || 10}
            onChange={(limit) => update({ limit })}
          />
        </Field>
      )}
      {["loop", "connector"].includes(type) && (
        <Field label="连接器工具">
          <Select
            allowClear
            options={targets(c, type === "connector")}
            value={n.binding || undefined}
            onChange={(binding) => update({ binding: binding || "" })}
          />
        </Field>
      )}
      {type === "subflow" && (
        <Field label="已发布的子流程">
          <Select
            options={entries(c.workflows)}
            value={n.ref || undefined}
            onChange={(ref) => update({ ref })}
          />
        </Field>
      )}
      {type === "parallel" && (
        <>
          <b>并行分支 · 按顺序汇合</b>
          {(n.branches || []).map((b: Data, i: number) => {
            function patch(p: Data) {
              update({
                branches: n.branches.map((x: Data, j: number) =>
                  i === j ? { ...x, ...p } : x,
                ),
              });
            }
            return (
              <div key={i} className="form-stack">
                <Select
                  options={targets(c)}
                  placeholder="只读工具或纯映射"
                  allowClear
                  value={b.binding || undefined}
                  onChange={(v) => patch({ binding: v || "" })}
                />
                <JsonInput
                  value={b.mapping || {}}
                  label={"分支 " + (i + 1)}
                  change={(mapping) => patch({ mapping })}
                />
              </div>
            );
          })}
          <Button
            disabled={n.branches?.length >= 6}
            onClick={() =>
              update({ branches: [...(n.branches || []), { mapping: {} }] })
            }
          >
            添加分支
          </Button>
          <Button
            disabled={!n.branches?.length}
            onClick={() => update({ branches: n.branches.slice(0, -1) })}
          >
            删除末尾分支
          </Button>
        </>
      )}
      {map && (
        <JsonInput
          value={n.mapping || {}}
          label="输入映射 · JSON"
          change={(mapping) => update({ mapping })}
        />
      )}
      {(map || ["parallel", "inspect", "report"].includes(type)) && (
        <>
          <Field
            label="输出变量名"
            hint="使用 {{input.city}}、{{last}}、{{item}} 或 {{变量名.字段}} 引用"
          >
            <Input
              value={n.output || ""}
              onChange={(e) => update({ output: e.target.value })}
            />
          </Field>
          <Field label="失败重试次数">
            <InputNumber
              value={n.retries || 0}
              min={0}
              max={2}
              onChange={(retries) => update({ retries })}
            />
          </Field>
          {["connector", "agent", "parallel", "loop"].includes(type) && (
            <Field label="每次调用超时（秒）">
              <InputNumber
                min={1}
                max={30}
                value={n.timeout || 10}
                onChange={(timeout) => update({ timeout })}
              />
            </Field>
          )}
        </>
      )}
      <details>
        <summary>节点测试</summary>
        <JsonInput label="测试上下文" value={scope} change={context} />
        <Action
          run={async () =>
            show(
              JSON.stringify(
                await api("steps/test", {
                  body: { id: "preview", x: 0, y: 0, ...n },
                  scope,
                }),
                null,
                2,
              ),
            )
          }
        >
          测试或预览
        </Action>
        <pre>{result}</pre>
      </details>
    </>
  );
}
export function Platform({ catalog: c, fail }: Props) {
  const { info: p, load } = usePlatform(fail);
  const svc = useForm({ agent_id: "general", workflow_id: "" });
  const app = useForm({
    services: [],
    quota: 100,
    enabled: true,
    inbound: false,
  });
  const debug = useForm({ params: "{}", message: "你好" });
  const [payload, show] = useState("");
  const [key, secret] = useState("");
  const services = (p.services || []).map((s: Data) =>
    opt(s.service_id, s.name + " · " + s.version_id.slice(0, 8)),
  );
  const service = (
    <div className="editor-grid">
      <div className="form-stack">
        {p.services?.map((s: Data) => (
          <Card title={s.name} key={s.service_id}>
            <p>版本 {s.version_id}</p>
            <Typography.Text copyable>
              {"/api/v1/services/" + s.service_id + "/tasks"}
            </Typography.Text>
          </Card>
        ))}
        {!services.length && <Empty description="发布服务后可授权给应用" />}
      </div>
      <Card title="发布服务">
        <div className="form-stack">
          {svc.text("name", "服务名")}
          {svc.select(
            "agent_id",
            "智能体版本",
            entries([
              ...c.agents,
              ...c.versions.filter((a: Data) => a.published && a.series && c.agents.some((x: Data) => x.series === a.series && x.version_id !== a.id)).map((a: Data) => ({...a,name:a.name+" · 历史版本 v"+a.version})),
            ]),
          )}
          {svc.select("workflow_id", "流程版本", [
            opt("", "默认执行"),
            ...entries(c.workflows),
          ])}
          <Action
            primary
            run={async () => {
              await api("services", svc.f);
              await load();
            }}
          >
            发布服务
          </Action>
        </div>
      </Card>
    </div>
  );
  const clients = (
    <div className="editor-grid">
      <div className="form-stack">
        {p.applications?.map((a: Data) => (
          <Card
            title={a.name}
            key={a.application_id}
            extra={<Tag>{a.enabled ? "已启用" : "停用"}</Tag>}
          >
            <p>
              已执行 {a.used} / {a.quota} · 授权服务 {a.services.length} 项
            </p>
            <p>{a.url}</p>
            <Space>
              <Button onClick={() => app.set(a)}>配置</Button>
              <Button
                onClick={() =>
                  Modal.confirm({
                    title: "轮换后旧密钥立即失效",
                    onOk: async () =>
                      secret(
                        (
                          await api(
                            "applications/" + a.application_id + "/rotate",
                            {},
                          )
                        ).key,
                      ),
                  })
                }
              >
                轮换密钥
              </Button>
            </Space>
          </Card>
        ))}
        {!p.applications?.length && <Empty description="暂无调用应用" />}
      </div>
      <Card title={app.f.application_id ? "编辑应用" : "创建应用"}>
        <div className="form-stack">
          {app.text("name", "应用名称")}
          {app.select("services", "授权服务", services, true)}
          {app.number("quota", "累计任务配额", 1, 1000000)}
          {app.toggle("enabled", "启用应用")}
          {app.toggle("inbound", "允许入站 Webhook")}
          {app.text(
            "url",
            "回调地址",
            0,
            "可选，需配置 LAB_ORIGINS 和签名凭据",
          )}
          {app.select("signer", "签名凭据", [
            opt("", "未选择"),
            ...options(p.signers || []),
          ])}
          {app.select(
            "events",
            "订阅事件（默认全部）",
            options(p.events || []),
            true,
          )}
          <Action
            primary
            run={async () => {
              const a = await api(
                "applications" +
                  (app.f.application_id
                    ? "?app_id=" + app.f.application_id
                    : ""),
                app.f,
              );
              if (a.key) secret(a.key);
              await load();
              app.set({ services: [], quota: 100, enabled: true });
            }}
          >
            保存应用
          </Action>
        </div>
      </Card>
    </div>
  );
  const logs = (
    <Table<Data>
      scroll={{ x: 760 }}
      rowKey="task_id"
      dataSource={p.calls}
      expandable={{
        expandedRowRender: (r) => <pre>{JSON.stringify(r, null, 2)}</pre>,
      }}
      columns={[
        { title: "任务", dataIndex: "goal", ellipsis: true },
        {
          title: "应用",
          render: (_, r) =>
            p.applications.find(
              (a: Data) => a.application_id === r.application_id,
            )?.name,
        },
        { title: "发起时间", dataIndex: "created", render: fmt },
        { title: "状态", dataIndex: "status" },
        {
          title: "操作",
          render: (_, r) =>
            r.status === "waiting_approval" ? (
              <Button
                onClick={async () => {
                  try {
                    const r2 = await api(
                      "applications/" +
                        r.application_id +
                        "/tasks/" +
                        r.task_id +
                        "/review",
                    );
                    Modal.confirm({
                      title: "审批任务",
                      content: <pre>{r2.text}</pre>,
                      okText: "批准",
                      cancelText: "关闭",
                      onOk: async () => {
                        await api(
                          "applications/" +
                            r.application_id +
                            "/tasks/" +
                            r.task_id +
                            "/approvals",
                          { approved: true, turn_id: r.turn_id },
                        );
                        await load();
                      },
                    });
                  } catch (e) {
                    fail(e as Error);
                  }
                }}
              >
                查看审批
              </Button>
            ) : null,
        },
      ]}
    />
  );
  const delivery = (
    <Table<Data>
      scroll={{ x: 650 }}
      rowKey="delivery_id"
      dataSource={p.deliveries}
      columns={[
        { title: "事件", render: (_, d) => d.payload.type },
        { title: "任务 ID", render: (_, d) => d.payload.task_id },
        { title: "次数", dataIndex: "attempts" },
        { title: "状态", dataIndex: "status" },
        {
          title: "操作",
          render: (_, d) => (
            <Action
              run={async () => {
                await api("deliveries/" + d.delivery_id + "/replay", {});
                await load();
              }}
            >
              重新投递
            </Action>
          ),
        },
      ]}
    />
  );
  const check = (
    <div className="editor-grid">
      <Card title="调用已授权服务">
        <div className="form-stack">
          {debug.select("service", "服务", services)}
          <Input.Password
            placeholder="应用密钥"
            value={debug.f.key || ""}
            onChange={(e) => debug.patch({ key: e.target.value })}
          />
          {debug.text("message", "消息")}
          {debug.text("params", "输入参数 JSON", 3)}
          {debug.text("idem", "幂等键（留空自动生成）")}
          <Action
            primary
            run={async () => {
              const d = debug.f;
              const res = await fetch(
                "/api/v1/services/" + d.service + "/tasks",
                {
                  method: "POST",
                  headers: {
                    Authorization: "Bearer " + d.key,
                    "Content-Type": "application/json",
                    "Idempotency-Key": d.idem || crypto.randomUUID(),
                  },
                  body: JSON.stringify({
                    message: d.message,
                    params: JSON.parse(d.params),
                  }),
                },
              );
              show(JSON.stringify(await res.json(), null, 2));
              await load();
            }}
          >
            提交调试任务
          </Action>
        </div>
      </Card>
      <Card title="响应">
        <pre>{payload}</pre>
      </Card>
    </div>
  );
  return (
    <div className="page">
      {title(
        "开放平台",
        "按应用授权服务版本，跟踪业务请求和事件投递。",
        <Space>
          <Button href="http://127.0.0.1:8000/docs" target="_blank">
            接口文档
          </Button>
          <Button icon={<ReloadOutlined aria-hidden="true" />} onClick={() => load().catch(fail)}>
            刷新
          </Button>
        </Space>,
      )}
      <Tabs
        items={[
          "服务发布",
          "应用管理",
          "调用日志",
          "Webhook 投递",
          "在线调试",
        ].map((label, i) => ({
          label,
          key: String(i),
          children: [service, clients, logs, delivery, check][i],
        }))}
      />
      <Modal
        title="应用密钥仅显示一次"
        open={!!key}
        onCancel={() => secret("")}
        onOk={() => secret("")}
      >
        <Typography.Text copyable>{key}</Typography.Text>
      </Modal>
    </div>
  );
}

export function Market({ catalog: c, refresh, fail }: Props) {
  const [data, set] = useState<Data>({}),
    [selected, pick] = useState<Data>(),
    [bindings, bind] = useState<Data>({});
  const pub = useForm({
    kind: "agents",
    manifest: JSON.stringify(
      {
        requires: "1.3",
        tools: ["calculate"],
        instructions: "核对计算结果",
        mcp_tools: [],
      },
      null,
      2,
    ),
  });
  async function load() {
    set(await api("market"));
  }
  useEffect(() => {
    load().catch(fail);
  }, []);
  const labels: Data = {
    agents: "智能体",
    skills: "技能",
    workflows: "工作流",
    plugins: "声明式插件",
  };
  const copies = (data.installed || []).filter((x: Data) => x.active);
  const previous = copies.find((x: Data) => x.series === selected?.series);
  const old = data.items?.find((x: Data) => x.listing_id === previous?.listing);
  const items = (status: string) => (
    <div className="cards">
      {data.items
        ?.filter((x: Data) => x.status === status)
        .map((x: Data) => (
          <Card
            key={x.listing_id}
            title={x.name}
            extra={
              <Tag>
                {labels[x.kind]} · v{x.version}
              </Tag>
            }
          >
            <p>{x.notes}</p>
            <p>{x.example}</p>
            <small>
              需要 {x.permissions.length} 个工具 · {x.slots.length} 个连接
            </small>
            <details>
              <summary>查看配置与权限</summary>
              <pre>{JSON.stringify(x.template, null, 2)}</pre>
            </details>
            {status === "published" ? (
              <Button
                type="primary"
                onClick={() => {
                  pick(x);
                  bind({});
                }}
              >
                安装此版本
              </Button>
            ) : (
              data.admin && (
                <Space>
                  {[true, false].map((approve) => (
                    <Action
                      key={String(approve)}
                      run={async () => {
                        await api(
                          "market/" +
                            x.listing_id +
                            "/review?approve=" +
                            approve,
                          {},
                        );
                        await load();
                      }}
                    >
                      {approve ? "批准上架" : "拒绝"}
                    </Action>
                  ))}
                </Space>
              )
            )}
          </Card>
        ))}
    </div>
  );
  const form = (
    <Card title="提交企业模板">
      <div className="form-stack">
        {pub.select(
          "kind",
          "模板类型",
          Object.entries(labels).map(([v, l]) => opt(v, String(l))),
        )}
        {pub.f.kind === "plugins"
          ? pub.text("manifest", "插件清单 · JSON", 7)
          : pub.select("source", "已发布配置", entries(c[pub.f.kind]))}
        {pub.text("name", "上架名称")}
        {pub.text("notes", "用途与版本说明", 3)}
        {pub.text("example", "输入输出示例", 3)}
        <Alert
          type="warning"
          title="提交前请移除提示词和节点参数中的业务数据。自定义模型、技能与连接需在安装后重新配置。"
        />
        <Action
          primary
          run={async () => {
            await api("market", {
              ...pub.f,
              manifest:
                pub.f.kind === "plugins" ? JSON.parse(pub.f.manifest) : {},
            });
            await load();
            message.success("已提交审核");
          }}
        >
          提交审核
        </Action>
      </div>
    </Card>
  );
  return (
    <div className="page">
      {title("企业市场", "分享已发布的配置，安装时重新绑定自己的连接。")}
      <Tabs
        items={[
          {
            key: "store",
            label: "模板与插件",
            children: data.items?.some(
              (x: Data) => x.status === "published",
            ) ? (
              items("published")
            ) : (
              <Empty description="暂无已上架模板" />
            ),
          },
          {
            key: "installed",
            label: "我的安装",
            children: (
              <div className="cards">
                {copies.map((x: Data) => (
                  <Card key={x.install_id} title={x.name + " · v" + x.version}>
                    <Action
                      run={async () => {
                        await api("installs/" + x.install_id + "/remove", {});
                        await load();
                        await refresh();
                      }}
                    >
                      卸载
                    </Action>
                  </Card>
                ))}
              </div>
            ),
          },
          { key: "new", label: "提交上架", children: form },
          { key: "review", label: "待审核", children: items("review") },
        ]}
      />
      <Modal
        title={"确认权限 · " + (selected?.name || "")}
        open={!!selected}
        onCancel={() => pick(undefined)}
        footer={null}
      >
        {selected && (
          <div className="form-stack">
            {previous && (
              <p>
                当前 v{previous.version} → v{selected.version}
              </p>
            )}
            <p>授权工具：{selected.permissions.join("、") || "无"}</p>
            {old && (
              <Alert
                title={
                  "新增权限：" +
                  (selected.permissions
                    .filter((v: string) => !old.permissions.includes(v))
                    .join("、") || "无")
                }
              />
            )}
            {selected.slots.map((k: string) => (
              <Field key={k} label={"重新绑定 " + k}>
                <Select
                  options={targets(c, selected.kind === "workflows")}
                  value={bindings[k]}
                  onChange={(v) => bind({ ...bindings, [k]: v })}
                />
              </Field>
            ))}
            <Action
              primary
              run={async () => {
                await api("market/" + selected.listing_id + "/install", {
                  accepted: selected.permissions,
                  bindings,
                });
                pick(undefined);
                await load();
                await refresh();
                message.success("已安装");
              }}
            >
              授权并安装
            </Action>
          </div>
        )}
      </Modal>
    </div>
  );
}
