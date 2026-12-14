import { useState } from "react";
import {
  ReactFlow,
  Background,
  Controls,
  Handle,
  Position,
  useNodesState,
  useEdgesState,
  addEdge,
  MarkerType,
  Node,
  Edge,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { Button, Input, Checkbox, Tag, Segmented } from "antd";
import { Field, NodeOptions } from "./Console";
import { api, Data } from "./network";
const types: Record<string, string> = {
  transform: "数据映射",
  parallel: "并行汇合",
  loop: "限次循环",
  subflow: "子流程",
  connector: "调用连接器",
  start: "开始",
  inspect: "检查表格",
  input: "人工输入",
  approval: "人工审批",
  condition: "条件判断",
  report: "生成报告",
  agent: "调用智能体",
  end: "结束",
};
function Step({ data, selected }: any) {
  const cond = data.kind === "condition";
  return (
    <div className={"node " + (selected ? "chosen" : "")}>
      {data.kind !== "start" && (
        <Handle type="target" position={Position.Top} />
      )}
      {[
        "transform",
        "connector",
        "parallel",
        "loop",
        "subflow",
        "agent",
        "inspect",
        "report",
      ].includes(data.kind) && (
        <Handle
          id="error"
          position={Position.Right}
          type="source"
          title="异常出口"
          style={{ background: "#ef7955" }}
        />
      )}
      <span className="mark" />
      {types[data.kind]}
      {data.value && <small>{data.value}</small>}
      {cond && (
        <div className="between">
          <small>是</small>
          <small>否</small>
        </div>
      )}
      {data.kind !== "end" && (
        <Handle
          type="source"
          id={cond ? "yes" : undefined}
          position={Position.Bottom}
          style={{ left: cond ? "25%" : "50%" }}
        />
      )}
      {cond && (
        <Handle
          type="source"
          id="no"
          position={Position.Bottom}
          style={{ left: "75%" }}
        />
      )}
    </div>
  );
}
const nodeTypes = { step: Step };
function unpack(g: Data): Node[] {
  return g.nodes.map((n: Data) => ({
    id: n.id,
    type: "step",
    position: { x: n.x, y: n.y },
    data: { ...n, value: n.value || "" },
  }));
}
function links(g: Data): Edge[] {
  return g.edges.map((e: Data, i: number) => ({
    ...e,
    id: "link" + i,
    sourceHandle: e.branch || null,
  }));
}
type Props = {
  catalog: Data;
  refresh: () => Promise<void>;
  fail: (e: Error) => void;
};
export function Studio({ catalog, refresh, fail }: Props) {
  const list = [...catalog.workflows, ...(catalog.drafts || [])];
  const [name, setName] = useState(list[0].name);
  const [nodes, setNodes, onNodesChange] = useNodesState<Node>(unpack(list[0]));
  const [edges, setEdges, onEdgesChange] = useEdgesState<Edge>(links(list[0]));
  const [selected, setSelected] = useState("");
  const [notice, setNotice] = useState("");
  const n = nodes.find((x) => x.id === selected);
  function load(g: Data) {
    setNodes(unpack(g));
    setEdges(links(g));
    setName(g.name);
    setNotice("");
    setSelected("");
  }
  async function save(published: boolean) {
    const res = await api("config/workflows", {
      name,
      published,
      nodes: nodes.map((n) => ({ ...n.data, id: n.id, ...n.position })),
      edges: edges.map((e) => ({
        source: e.source,
        target: e.target,
        branch: e.sourceHandle || "",
      })),
    });
    await refresh();
    setNotice(
      published
        ? "已发布 v" + res.version + "，新建会话即可运行"
        : "已保存草稿",
    );
  }
  return (
    <div className="studio">
      <div className="toolbar">
        <Button
          onClick={() =>
            load({
              name: "新流程",
              nodes: [
                { id: "s", kind: "start", x: 50, y: 20 },
                { id: "e", kind: "end", x: 50, y: 450 },
              ],
              edges: [],
            })
          }
        >
          新建流程
        </Button>
        <select
          aria-label="打开流程"
          onChange={(e) => load(list[Number(e.target.value)])}
        >
          {list.map((g, i) => (
            <option value={i} key={g.id}>
              {g.name} · {g.published === false ? "草稿 " : ""}v{g.version}
            </option>
          ))}
        </select>
        <Input
          aria-label="流程名"
          value={name}
          onChange={({ target: d }) => setName(d.value)}
        />
        <Button onClick={() => save(false).catch(fail)}>保存草稿</Button>
        <Button type="primary" onClick={() => save(true).catch(fail)}>
          发布流程
        </Button>
        <span>{notice}</span>
      </div>
      <div className="canvas">
        <aside>
          <h3>添加节点</h3>
          {Object.entries(types).map(([kind, label]) => (
            <Button
              key={kind}
              onClick={() =>
                setNodes((old) =>
                  old.concat({
                    id: crypto.randomUUID(),
                    type: "step",
                    position: { x: 290, y: 20 + old.length * 45 },
                    data: { kind, value: "" },
                  }),
                )
              }
            >
              {label}
            </Button>
          ))}
          <p>下方连下一步，右侧橙点连异常分支。选中后按 Delete 删除。</p>
        </aside>
        <ReactFlow
          key={list.length}
          nodes={nodes}
          edges={edges}
          nodeTypes={nodeTypes}
          onNodesChange={onNodesChange}
          onEdgesChange={onEdgesChange}
          onConnect={(c) => setEdges((es) => addEdge(c, es))}
          onNodeClick={(_, n) => setSelected(n.id)}
          fitView
          deleteKeyCode={["Backspace", "Delete"]}
          defaultEdgeOptions={{
            markerEnd: { type: MarkerType.ArrowClosed },
            type: "smoothstep",
          }}
        >
          <Background />
          <Controls />
        </ReactFlow>
        <aside>
          <h3>节点属性</h3>
          {n ? (
            <>
              <Tag>{types[String(n.data.kind)]}</Tag>
              <Field
                label={
                  n.data.kind === "condition" ? "匹配关键词" : "提示语 / 指令"
                }
              >
                <Input.TextArea
                  value={String(n.data.value)}
                  onChange={({ target: d }) =>
                    setNodes((old) =>
                      old.map((x) =>
                        x.id === selected
                          ? { ...x, data: { ...x.data, value: d.value } }
                          : x,
                      ),
                    )
                  }
                />
              </Field>
              <NodeOptions
                key={selected}
                node={n.data}
                catalog={catalog}
                fail={fail}
                update={(patch: Data) =>
                  setNodes((old) =>
                    old.map((x) =>
                      x.id === selected
                        ? { ...x, data: { ...x.data, ...patch } }
                        : x,
                    ),
                  )
                }
              />
              <Button
                onClick={() => {
                  setNodes(nodes.filter((x) => x.id !== selected));
                  setEdges(
                    edges.filter(
                      (e) => e.target !== selected && e.source !== selected,
                    ),
                  );
                }}
              >
                删除节点
              </Button>
            </>
          ) : (
            <p>选择画布中的节点进行编辑。</p>
          )}
        </aside>
      </div>
    </div>
  );
}
export function ToolPicker({
  catalog,
  form,
  update,
}: {
  catalog: Data;
  form: Data;
  update: (key: string, value: any) => void;
}) {
  const [search, filter] = useState("");
  const [source, switchSource] = useState("AgentScope 内置");
  const tools: Data[] = (catalog.tool_details || []).filter((t: Data)=> (t.network ? "网络工具" : t.native ? "AgentScope 内置" : "平台扩展") === source);
  const visible = tools.filter((t) =>
    [t.name, t.id, t.description]
      .join(" ")
      .toLowerCase()
      .includes(search.trim().toLowerCase()),
  );
  const options = form.tool_options || {};
  if (form.model === "local")
    return (
      <p>
        本地表格流程固定执行表格检查和分组报告。选择语言模型即可自由配置工具。
      </p>
    );
  return (
    <div className="tools">
      <div className="between">
        <b>可用工具 · 已选 {form.tools.length}</b>
        <Button size="small" type="text" onClick={() => update("tools", [])}>
          清空
        </Button>
      </div>
      <Segmented block options={["AgentScope 内置","网络工具","平台扩展"]} value={source} onChange={v=>{switchSource(v);filter("")}}/>
      <small>{source === "AgentScope 内置" ? "规划工具仅跟踪本轮执行。文件工具使用隔离的任务目录。" : source==="网络工具" ? "自动检索百度和 Google。关键词会发送至两家搜索引擎，请勿传递敏感信息。" : "通过 FunctionTool 注册的业务工具与独立沙箱。"}</small>
      {source === "网络工具" && <div className="between">
        <Checkbox
          checked={tools.length>0 && tools.every(t=>form.tools.includes(t.id))}
          indeterminate={tools.some(t=>form.tools.includes(t.id)) && !tools.every(t=>form.tools.includes(t.id))}
          onChange={e=>update("tools",e.target.checked?[...new Set([...form.tools,...tools.map(t=>t.id)])]:form.tools.filter((id:string)=>!tools.some(t=>t.id===id)))}
        >全部网络工具</Checkbox>
        <Tag>百度 · Google</Tag>
      </div>}
      <Input
        aria-label="搜索工具"
        placeholder="搜索名称或用途"
        value={search}
        onChange={({ target: d }) => filter(d.value)}
      />
      {!visible.length && <p>没有匹配的工具</p>}
      {source === "平台扩展" && (form.tools.includes("run_shell") ||
        form.tools.includes("run_python")) && (
        <Field
          label="沙箱超时（秒）"
          hint="断网执行任意代码，不逐条询问。两个入口共享同一运行环境。读取上传文件和导出结果需分别勾选读写工具。"
        >
          <select
            value={String(options.timeout || 10)}
            onChange={({ target: d }) =>
              update("tool_options", { ...options, timeout: Number(d.value) })
            }
          >
            {[1, 3, 5, 10, 15, 20, 30].map((n) => (
              <option key={n}>{n}</option>
            ))}
          </select>
        </Field>
      )}
      {[...new Set(visible.map((t) => t.category))].map((category) => (
        <section key={category}>
          <h4>{category}</h4>
          {visible
            .filter((t) => t.category === category)
            .map((t) => {
              const checked = form.tools.includes(t.id);
              return (
                <div className="tool-option" key={t.id}>
                  <Checkbox
                    aria-label={t.name}
                    checked={checked}
                    onChange={({ target: d }) =>
                      update(
                        "tools",
                        d.checked
                          ? [...form.tools, t.id]
                          : form.tools.filter((id: string) => id !== t.id),
                      )
                    }
                  >
                    {t.name}
                  </Checkbox>
                  <small>{(t.native || t.network) && <code>{t.id} · </code>}{t.description}</small>
                  {checked && t.id === "current_time" && (
                    <Field label="默认时区">
                      <select
                        value={options.timezone || "Asia/Shanghai"}
                        onChange={({ target: d }) =>
                          update("tool_options", {
                            ...options,
                            timezone: d.value,
                          })
                        }
                      >
                        {catalog.timezones.map((zone: string) => (
                          <option key={zone}>{zone}</option>
                        ))}
                      </select>
                    </Field>
                  )}
                  {checked && t.id === "sheet_rows" && (
                    <Field label="单次最多读取行数">
                      <select
                        value={String(options.row_limit || 10)}
                        onChange={({ target: d }) =>
                          update("tool_options", {
                            ...options,
                            row_limit: Number(d.value),
                          })
                        }
                      >
                        {[1, 5, 10, 20, 30, 50].map((n) => (
                          <option key={n}>{n}</option>
                        ))}
                      </select>
                    </Field>
                  )}
                </div>
              );
            })}
        </section>
      ))}
    </div>
  );
}
