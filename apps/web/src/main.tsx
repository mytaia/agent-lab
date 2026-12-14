import React, { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { MarkdownReply } from "./MarkdownReply";
import {
  ConfigProvider,
  theme as antTheme,
  Button,
  Input,
  Tag,
  Progress,
  Spin,
  Alert,
} from "antd";
import zhCN from "antd/locale/zh_CN";
import {
  MessageOutlined,
  ApartmentOutlined,
  AppstoreOutlined,
  PlusOutlined,
  PaperClipOutlined,
  SendOutlined,
  DownloadOutlined,
  MoonOutlined,
  SunOutlined,
  LogoutOutlined,
  FileExcelOutlined,
  HistoryOutlined,
  BarChartOutlined,
  RightOutlined,
  ProductFilled,
  RobotOutlined,
  ApiOutlined,
  CloudServerOutlined,
  ShopOutlined,
} from "@ant-design/icons";
import {
  Field,
  Agents,
  Resources,
  Integrations,
  Platform,
  Market,
} from "./Console";
import { api, Data, download, stream } from "./network";
import { Studio } from "./Studio";
import "./style.css";
import "./console.css";
const states: Record<string, string> = {
  running: "执行中",
  queued: "排队中",
  waiting_input: "等待输入",
  waiting_approval: "等待审批",
  failed: "失败",
  cancelled: "已取消",
  succeeded: "已完成",
};
const events: Record<string, string> = {
  "step.completed": "节点完成",
  "step.retry": "节点重试",
  "task.created": "已创建任务",
  "turn.queued": "已加入队列",
  "task.started": "开始执行",
  "tool.started": "调用工具",
  "tool.completed": "工具完成",
  "artifact.created": "生成文件",
  "turn.completed": "本轮完成",
  "task.waiting_input": "等待输入",
  "task.waiting_approval": "等待审批",
  "task.succeeded": "任务完成",
  "task.failed": "任务失败",
  "task.cancelled": "已取消",
  "approval.decided": "审批完成",
};
const pages = [
  "工作台",
  "智能体",
  "连接器",
  "流程设计",
  "开放平台",
  "市场",
  "能力中心",
];
function App() {
  const [dark, theme] = useState(localStorage.theme === "dark");
  const [key, setKey] = useState("");
  const [error, fail] = useState("");
  const [catalog, config] = useState<Data>();
  const [page, go] = useState(0);
  const [sessions, list] = useState<Data[]>([]);
  const [files, setFiles] = useState<Data[]>([]);
  const [sid, select] = useState("");
  const [turns, history] = useState<Data[]>([]);
  const [tasks, setTasks] = useState<Data[]>([]);
  const [id, focus] = useState("");
  const [trace, log] = useState<Data[]>([]);
  const [partial, delta] = useState("");
  const [msg, type] = useState("");
  const [file, attach] = useState("");
  const [params, setParams] = useState("{}");
  const [agent, choose] = useState("analyst");
  const [flow, workflow] = useState("");
  const [criteria, setCriteria] = useState<Data>({});
  const [pending, busy] = useState(false);
  const [search, filter] = useState("");
  const upload = useRef<HTMLInputElement>(null);
  const end = useRef<HTMLDivElement>(null);
  const current = useRef("");
  const task = tasks.find((t) => t.task_id === id);
  const waiting = task?.status === "waiting_input";
  const running = tasks.some((t) => ["queued", "running"].includes(t.status));
  const criteriaNeeded = waiting && task?.selection;
  const failWith = (e: Error) => {
    fail(e.message);
    if (!sessionStorage.getItem("key")) config(undefined);
  };
  async function refresh() {
    const [c, s, f] = await Promise.all([
      api("catalog"),
      api("sessions"),
      api("files"),
    ]);
    config(c);
    list(s);
    setFiles(f);
  }
  useEffect(() => {
    if (sessionStorage.getItem("key")) refresh().catch(failWith);
  }, []);
  async function sync(s: string, tid?: string) {
    if (!s) return;
    const [a, b] = await Promise.all([
      api("sessions/" + s + "/turns"),
      api("sessions/" + s + "/tasks"),
    ]);
    if (current.current !== s) return;
    history(a);
    setTasks(b);
    focus(tid || b.at(-1)?.task_id || "");
  }
  function open(s = "") {
    current.current = s;
    select(s);
    focus("");
    history([]);
    setTasks([]);
    type("");
    attach("");
    fail("");
    go(0);
    setParams("{}");
    workflow("");
    choose("analyst");
    if (s) sync(s).catch(failWith);
  }
  useEffect(() => {
    setCriteria(
      task?.selection
        ? { group: task.selection.group, metric: task.selection.metric }
        : {},
    );
    if (!id) {
      log([]);
      return;
    }
    const ctrl = new AbortController();
    let timer: number | undefined;
    log([]);
    delta("");
    const update = () => {
      if (!ctrl.signal.aborted) sync(sid, id).catch(failWith);
    };
    stream(id, ctrl.signal, (e) => {
      if (e.type === "message.delta" && e.turn_id === task?.turn_id)
        delta((x) => x + e.text);
      if (events[e.type]) log((old) => [...old, e]);
    })
      .then(update)
      .catch(() => {
        if (!ctrl.signal.aborted) fail("实时连接中断，正在刷新任务状态");
      });
    if (running) timer = window.setInterval(update, 2000);
    return () => {
      ctrl.abort();
      clearInterval(timer);
    };
  }, [id, task?.turn_id, task?.status, running]);
  useEffect(() => {
    end.current?.scrollIntoView({ block: "nearest" });
  }, [turns, partial, page]);
  async function send() {
    if (pending || running) return;
    busy(true);
    fail("");
    try {
      const text =
        msg.trim() ||
        (criteriaNeeded ? "确认" : file ? "分析表格并生成报告" : "");
      if (!text) return;
      let s = sid;
      if (!s) {
        s = (
          await api("sessions", {
            title: text.slice(0, 36),
            agent_id: agent,
            workflow_id: flow || null,
          })
        ).session_id;
        current.current = s;
        select(s);
        list(await api("sessions"));
      }
      const res = await api("sessions/" + s + "/turns", {
        message: text,
        params: JSON.parse(params),
        file_ids: file ? [file] : [],
        task_id: waiting ? id : undefined,
        selection: criteriaNeeded && !msg.trim() ? criteria : undefined,
      });
      type("");
      attach("");
      await sync(s, res.task_id);
    } catch (e) {
      failWith(e as Error);
    } finally {
      busy(false);
    }
  }
  async function action(k: string, approved?: boolean) {
    await api(
      "tasks/" + id + "/" + k,
      approved === undefined ? {} : { approved, turn_id: task?.turn_id },
    );
    await sync(sid, id);
  }
  async function receive(f: File) {
    const form = new FormData();
    form.set("file", f);
    busy(true);
    try {
      const res = await api("files", form);
      attach(res.file_id);
      setFiles(await api("files"));
      fail("");
    } finally {
      busy(false);
    }
  }
  const alert = error && (
    <Alert
      type="error"
      showIcon
      title={error}
      closable
      afterClose={() => fail("")}
    />
  );
  const logo = (
    <div className="brand">
      <span className="logo">
        <ProductFilled />
      </span>
      Agent Lab
    </div>
  );
  const active = sessions.find((s) => s.session_id === sid);
  const status = task?.status;
  const model = catalog?.agents.find(
    (a: Data) => a.id === (active?.agent_id || agent),
  )?.model;
  return (
    <ConfigProvider button={{autoInsertSpace:false}}
      locale={zhCN}
      theme={{
        algorithm: dark ? antTheme.darkAlgorithm : antTheme.defaultAlgorithm,
        token: {
          colorPrimary: "#1769e0",
          borderRadius: 8,
          fontFamily: "Segoe UI, Microsoft YaHei UI, sans-serif",
        },
      }}
    >
      <div className={dark ? "dark" : "light"}>
        {!catalog ? (
          <main className="login">
            <form
              onSubmit={(e) => {
                e.preventDefault();
                sessionStorage.setItem("key", key.trim());
                fail("");
                setKey("");
                refresh().catch(failWith);
              }}
            >
              {logo}
              <h1>登录工作台</h1>
              <p>使用本机配置的 API 密钥访问你的会话和文件。</p>
              <Field label="访问密钥">
                <Input
                  autoComplete="current-password"
                  type="password"
                  required
                  value={key}
                  onChange={({ target: d }) => setKey(d.value)}
                />
              </Field>
              {alert}
              <Button htmlType="submit" type="primary" size="large">
                进入工作台
              </Button>
            </form>
          </main>
        ) : (
          <div className="shell">
            <header>
              {logo}
              <nav>
                {pages.map((name, i) => (
                  <Button
                    type="text"
                    className={page === i ? "selected" : ""}
                    key={name}
                    icon={
                      [
                        <MessageOutlined aria-hidden="true" />,
                        <RobotOutlined aria-hidden="true" />,
                        <ApiOutlined aria-hidden="true" />,
                        <ApartmentOutlined aria-hidden="true" />,
                        <CloudServerOutlined aria-hidden="true" />,
                        <ShopOutlined aria-hidden="true" />,
                        <AppstoreOutlined aria-hidden="true" />,
                      ][i]
                    }
                    onClick={() => go(i)}
                  >
                    {name}
                  </Button>
                ))}
              </nav>
              <div style={{ flex: 1 }} />
              <Button
                type="text"
                title="切换主题"
                icon={dark ? <SunOutlined aria-hidden="true" /> : <MoonOutlined aria-hidden="true" />}
                onClick={() => {
                  localStorage.theme = dark ? "light" : "dark";
                  theme(!dark);
                }}
              />
              <Button
                title="退出"
                type="text"
                icon={<LogoutOutlined aria-hidden="true" />}
                onClick={() => {
                  sessionStorage.clear();
                  location.reload();
                }}
              />
            </header>
            {alert}
            {page ? (
              React.createElement(
                [Agents, Integrations, Studio, Platform, Market, Resources][
                  page - 1
                ],
                { catalog, refresh, fail: failWith },
              )
            ) : (
              <main className="desk">
                <aside className="library">
                  <Button
                    type="primary"
                    icon={<PlusOutlined aria-hidden="true" />}
                    onClick={() => open()}
                  >
                    新建会话
                  </Button>
                  <Input
                    placeholder="搜索会话"
                    value={search}
                    onChange={({ target: d }) => filter(d.value)}
                  />
                  <h4>
                    <HistoryOutlined aria-hidden="true" /> 最近会话
                  </h4>
                  {sessions
                    .filter((s) => s.title.includes(search))
                    .map((s) => (
                      <button
                        className={
                          "row " + (s.session_id === sid ? "active" : "")
                        }
                        key={s.session_id}
                        onClick={() => open(s.session_id)}
                      >
                        {s.title}
                      </button>
                    ))}
                  {!sessions.length && <small>会话会自动保存在这里</small>}
                  <h4>
                    <FileExcelOutlined aria-hidden="true" /> 我的文件
                  </h4>
                  {files.map((f) => (
                    <div className="between" key={f.file_id}>
                      <button
                        className="row"
                        disabled={waiting}
                        title={f.name}
                        onClick={() => attach(f.file_id)}
                      >
                        {f.name}
                      </button>
                      <Button
                        title="下载原文件"
                        type="text"
                        icon={<DownloadOutlined aria-hidden="true" />}
                        onClick={() => download(f).catch(failWith)}
                      />
                    </div>
                  ))}
                  {!files.length && <small>上传后可以在其他任务复用</small>}
                </aside>
                <section className="chat">
                  <div className="toolbar">
                    <select
                      aria-label="智能体"
                      disabled={!!sid}
                      value={active?.agent_id || agent}
                      onChange={({ target: d }) => choose(d.value)}
                    >
                      {catalog.agents.map((a: Data) => (
                        <option value={a.id} key={a.id}>
                          {a.name} {a.version ? "v" + a.version : ""}
                        </option>
                      ))}
                    </select>
                    <select
                      aria-label="工作流"
                      disabled={!!sid}
                      value={active?.workflow_id || flow}
                      onChange={({ target: d }) => workflow(d.value)}
                    >
                      <option value="">
                        {model === "local" ? "默认表格流程" : "自主执行"}
                      </option>
                      {catalog.workflows.map((a: Data) => (
                        <option value={a.id} key={a.id}>
                          {a.name} v{a.version}
                        </option>
                      ))}
                    </select>
                  </div>
                  {(active?.workflow_id || flow) && (
                    <details className="parameters">
                      <summary>流程输入参数 · JSON</summary>
                      <Input.TextArea
                        aria-label="流程参数"
                        value={params}
                        onChange={(e) => setParams(e.target.value)}
                      />
                    </details>
                  )}
                  <div className="conversation">
                    {!turns.length ? (
                      <div className="welcome">
                        <div className="heroIcon">
                          <BarChartOutlined aria-hidden="true" />
                        </div>
                        <h1>
                          {model === "local"
                            ? "今天想分析什么？"
                            : "今天有什么工作要完成？"}
                        </h1>
                        <p>
                          {model === "local"
                            ? "上传一份 Excel 或 CSV，确认统计口径后获取分析报告。"
                            : "输入业务目标，或选择一个已发布的流程。"}
                        </p>
                        {model === "local" && (
                          <button
                            className="example"
                            onClick={() => upload.current?.click()}
                          >
                            <FileExcelOutlined aria-hidden="true" />
                            <span>
                              <b>上传表格并分析</b>
                              <small>
                                按字段分组汇总，生成图表和 Excel 文件
                              </small>
                            </span>
                            <RightOutlined aria-hidden="true" />
                          </button>
                        )}
                      </div>
                    ) : (
                      turns.map((t) => (
                        <div key={t.turn_id}>
                          <div className="bubble">{t.message}</div>
                          <div className="reply">
                            <strong>Agent Lab</strong>
                            <div>
                              {t.output?.text ? (
                                <MarkdownReply text={t.output.text} />
                              ) : t.status === "cancelled" ? (
                                "已取消"
                              ) : partial && task?.turn_id === t.turn_id ? (
                                <MarkdownReply text={partial} />
                              ) : (
                                <Spin size="small" />
                              )}
                            </div>
                            {t.output?.artifacts?.map((a: Data) => (
                              <Button
                                key={a.artifact_id}
                                icon={<DownloadOutlined aria-hidden="true" />}
                                onClick={() => download(a).catch(failWith)}
                              >
                                {a.name}
                              </Button>
                            ))}
                          </div>
                        </div>
                      ))
                    )}
                    <div ref={end} />
                  </div>
                  <div className="composer">
                    {criteriaNeeded && (
                      <div className="toolbar">
                        {["group", "metric"].map((k, i) => (
                          <Field key={k} label={i ? "求和列" : "分组列"}>
                            <select
                              value={criteria[k] || ""}
                              onChange={({ target: d }) =>
                                setCriteria({ ...criteria, [k]: d.value })
                              }
                            >
                              {task!.selection[i ? "numeric" : "columns"].map(
                                (v: string) => (
                                  <option key={v}>{v}</option>
                                ),
                              )}
                            </select>
                          </Field>
                        ))}
                        <Button
                          type="primary"
                          disabled={pending}
                          onClick={send}
                        >
                          确认生成
                        </Button>
                      </div>
                    )}
                    {file && (
                      <Button size="small" onClick={() => attach("")}>
                        {files.find((f) => f.file_id === file)?.name} ×
                      </Button>
                    )}
                    <Input.TextArea
                      style={{ resize: "none" }}
                      variant="borderless"
                      rows={2}
                      placeholder={
                        criteriaNeeded
                          ? "或输入：按地区分组，收入求和"
                          : "描述你希望完成的任务…"
                      }
                      value={msg}
                      onChange={({ target: d }) => type(d.value)}
                      onKeyDown={(e) => {
                        if (
                          e.key === "Enter" &&
                          !e.shiftKey &&
                          !e.nativeEvent.isComposing
                        ) {
                          e.preventDefault();
                          send();
                        }
                      }}
                    />
                    <div className="between">
                      <input
                        hidden
                        ref={upload}
                        type="file"
                        accept={
                          model === "local"
                            ? ".csv,.xlsx"
                            : ".csv,.xlsx,.txt,.md,.json,.log,.tsv,.xml,.yaml,.yml,.py,.sh,.sql,.html,.js,.css"
                        }
                        onChange={(e) => {
                          const f = e.target.files?.[0];
                          if (f) receive(f).catch(failWith);
                          e.target.value = "";
                        }}
                      />
                      <Button
                        icon={<PaperClipOutlined aria-hidden="true" />}
                        type="text"
                        disabled={waiting || pending}
                        onClick={() => upload.current?.click()}
                      >
                        添加文件
                      </Button>
                      <small>Enter 发送</small>
                      <Button
                        aria-label="发送"
                        icon={<SendOutlined aria-hidden="true" />}
                        type="primary"
                        disabled={
                          pending ||
                          running ||
                          status === "waiting_approval" ||
                          (!msg && !file && !criteriaNeeded)
                        }
                        onClick={send}
                      />
                    </div>
                  </div>
                </section>
                <aside className="inspector">
                  <h3>任务详情</h3>
                  {!task ? (
                    <p>发送消息后，在这里查看任务进度、执行记录和交付物。</p>
                  ) : (
                    <>
                      <select
                        aria-label="切换任务"
                        value={id}
                        onChange={({ target: d }) => focus(d.value)}
                      >
                        {tasks.map((t) => (
                          <option key={t.task_id} value={t.task_id}>
                            {t.goal.slice(0, 24)}
                          </option>
                        ))}
                      </select>
                      <div className="between">
                        <Tag
                          color={
                            status === "succeeded"
                              ? "success"
                              : status === "failed"
                                ? "error"
                                : "blue"
                          }
                        >
                          {states[status]}
                        </Tag>
                        {task.progress}%
                      </div>
                      <Progress percent={task.progress} showInfo={false} />
                      <small>{task.task_id}</small>
                      {status === "waiting_approval" && (
                        <div>
                          <Button
                            type="primary"
                            onClick={() =>
                              action("approvals", true).catch(failWith)
                            }
                          >
                            批准
                          </Button>
                          <Button
                            onClick={() =>
                              action("approvals", false).catch(failWith)
                            }
                          >
                            拒绝
                          </Button>
                        </div>
                      )}
                      {status === "failed" ? (
                        <Button onClick={() => action("retry").catch(failWith)}>
                          重试
                        </Button>
                      ) : (
                        !["cancelled", "succeeded"].includes(status) && (
                          <Button
                            onClick={() => action("cancel").catch(failWith)}
                          >
                            取消任务
                          </Button>
                        )
                      )}
                      <h4>执行记录</h4>
                      <div className="timeline">
                        {trace.map((e) => (
                          <div key={e.seq}>
                            {events[e.type]} {e.tool || e.node_id || ""}
                            {e.output !== undefined && (
                              <details>
                                <summary>节点输出</summary>
                                <pre>{JSON.stringify(e.output, null, 2)}</pre>
                              </details>
                            )}
                            <small>
                              {new Date(e.created * 1000).toLocaleTimeString()}
                            </small>
                          </div>
                        ))}
                      </div>
                      {task.artifacts.length > 0 && <h4>交付物</h4>}
                      {task.artifacts.map((a: Data) => (
                        <Button
                          key={a.artifact_id}
                          icon={<DownloadOutlined aria-hidden="true" />}
                          onClick={() => download(a).catch(failWith)}
                        >
                          {a.name}
                        </Button>
                      ))}
                    </>
                  )}
                </aside>
              </main>
            )}
          </div>
        )}
      </div>
    </ConfigProvider>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
