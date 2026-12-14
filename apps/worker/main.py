import asyncio
import json
import logging
import time
import uuid

from redis import RedisError
from sqlalchemy import select

from packages.analysis import Invalid, confirm, inspect, read, report
from packages.core import (
    Record,
    add,
    bus,
    db,
    digest,
    event,
    get,
    init,
    path,
    rows,
    stream,
)
from packages.graph import validate
from packages.integrations import bound_tools, deliver_one, resolve
from packages.runtime import Request, Runtime
from packages.steps import COMPUTE, compute, condition, display, render
from packages.tools import functions
from packages.workspace import file_functions


class Stopped(Exception):
    pass


def claim():
    with db() as s:
        q = (
            select(Record)
            .where(
                Record.kind == "run",
                Record.data["status"].as_string().in_(["queued", "running"]),
                Record.data["lease"].as_float() < time.time(),
            )
            .order_by(Record.created)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        run = s.scalar(q)
        if not run:
            return
        token = uuid.uuid4().hex
        run.data.update(lease=time.time() + 180, status="running", token=token)
        return run.parent, run.id, token


def active(s, job):
    tid, rid, token = job
    t = get(s, tid, True)
    r = get(s, rid)
    if (
        not r
        or r.data.get("token") != token
        or t.data["run_id"] != rid
        or r.data["status"] != "running"
    ):
        raise Stopped()
    r.data["lease"] = time.time() + 180
    return t, r, get(s, t.data["turn_id"])


def finish(s, t, r, turn, status, text):
    d = t.data
    d.update(status=status)
    if status == "failed":
        d["error"] = text
    if status == "succeeded":
        d.update(
            progress=100,
            result=dict(
                summary=text,
                data=d.get("_stats", {}),
                artifacts=d["artifacts"],
                sources=d.get("_sources", []),
            ),
        )
    r.data.update(status=status, finished=time.time())
    turn.data.update(
        status="failed" if status == "failed" else "completed",
        output=dict(text=text, artifacts=d["artifacts"], sources=d.get("_sources", [])),
    )
    event(s, t, "turn." + turn.data["status"], text=text)
    event(s, t, "task." + status)


def table(file):
    if not file:
        raise Invalid("请上传数据文件")
    return read(path(file).read_bytes(), file.data["name"])


async def ask(job, runtime: Runtime, req):
    final = ""
    async with asyncio.timeout(req.agent.get("timeout", 120)):
        async for name, value in runtime.execute(req):
            if name == "final":
                final = value
            else:
                with db() as s:
                    t, _, _ = active(s, job)
                    if name.startswith(("tool.", "agent.")):
                        event(s, t, name, tool=value)
                    else:
                        event(s, t, name, text=value)
    if not final:
        raise Invalid("模型没有返回内容")
    return final


def process(job, runtime=None):
    try:
        with db() as s:
            t, r, turn = active(s, job)
            t.data.update(status="running")
            turn.data["status"] = "running"
            event(s, t, "task.started")
            cfg = get(s, t.parent).data
            f = get(s, t.data["file_ids"][0]) if t.data["file_ids"] else None
            history = []
            left = 16000
            for old in reversed(rows(s, t.owner, "turn", t.parent)):
                if old.data["status"] != "completed":
                    continue
                pair = (old.data["message"], old.data["output"]["text"])
                left -= sum(map(len, pair))
                if left < 0:
                    break
                history.insert(0, pair)
            flow = cfg["_flow"] or {
                "nodes": [
                    {"kind": "start", "id": "s"},
                    {"kind": "agent", "id": "a"},
                    {"kind": "end", "id": "e"},
                ],
                "edges": [
                    {"source": "s", "target": "a"},
                    {"source": "a", "target": "e"},
                ],
            }
            issuer = cfg.get("_issuer", t.owner)
            start, edges = validate(flow)
            nodes = {n["id"]: n for n in flow["nodes"]}
            msg = turn.data["message"]
        while True:
            with db() as s:
                t, r, turn = active(s, job)
                d = t.data
                k = d.get("_node", start)
                node = nodes[k]
                kind = node["kind"]
                scope = {
                    **d.get("variables", {}),
                    "message": msg,
                    "goal": d["goal"],
                    "input": d.get("params", {}),
                    "last": d.get("_last", msg),
                }
                if d.get("_action"):
                    scope["message"] = d["_action"].get("message", msg)
                value = display(render(node.get("value", ""), scope))
                write_key = None
                event(s, t, "step.started", node_id=k, kind=kind)
                if kind == "end":
                    finish(
                        s,
                        t,
                        r,
                        turn,
                        "succeeded",
                        value or d.get("_answer") or "流程已完成",
                    )
                    return
                branch = (
                    ("yes" if condition(node, scope) else "no")
                    if kind == "condition"
                    else ""
                )
                nxt = edges[k][branch]
                if kind == "connector":
                    con, tool = resolve(s, issuer, node["binding"])
                    if tool["write"]:
                        action = dict(
                            message=scope["message"],
                            node=k,
                            target=con["name"],
                            url=con["url"],
                            tool=node["binding"],
                            params=render(node["mapping"], scope),
                        )
                        write_key = digest([t.id, action])
                        if d.get("_sent") == write_key:
                            raise Invalid(
                                "写入结果不确定，请先在目标系统核对，禁止自动重发"
                            )
                        if d.get("_approved") != write_key:
                            d.update(_pending=write_key, _action=action)
                            finish(
                                s,
                                t,
                                r,
                                turn,
                                "waiting_approval",
                                "请确认外部写入：" + display(action),
                            )
                            return
                        d["_sent"] = write_key
                if kind == "agent" and cfg["_agent"].get("require_approval"):
                    token = digest([t.id, k])
                    if d.get("_approved") != token:
                        d.update(_pending=token, _action={"message": msg})
                        finish(
                            s,
                            t,
                            r,
                            turn,
                            "waiting_approval",
                            "确认调用智能体及其已授权工具？",
                        )
                        return
                if kind in ("input", "approval"):
                    d["_node"] = nxt
                    info = d.get("selection")
                    question = value or (
                        "请确认执行下一步" if kind == "approval" else "请补充信息"
                    )
                    if info and kind == "input":
                        question = (
                            f"共 {info['count']} 行。默认按{info['group']}分组，{info['metric']}求和。跳过缺失或非数值记录。请确认统计口径。"
                            + value
                        )
                    finish(s, t, r, turn, "waiting_" + kind, question)
                    return
                if kind in ("inspect", "report"):
                    event(s, t, "tool.started", tool=kind)
            tries = 1 if write_key else 1 + node.get("retries", 0)
            for attempt in range(tries):
                try:
                    updates = {}
                    outputs = []
                    if kind == "inspect":
                        updates["selection"] = inspect(table(f))
                    if kind == "report":
                        stats, outputs = report(table(f), d["selection"])
                        updates.update(_stats=stats, _answer=stats["summary"])
                    if kind == "agent":
                        if runtime is None:
                            from packages.adapters.agentscope import AgentScopeRuntime

                            runtime = AgentScopeRuntime()
                        data = (
                            table(f)
                            if f and f.data["name"].lower().endswith((".csv", ".xlsx"))
                            else None
                        )
                        inputs = {}
                        if cfg["_agent"].get("mode") == "realtime" and f:
                            if not f.data["name"].lower().endswith(".wav"):
                                raise Invalid("语音助手只接受 WAV 文件或文字")
                            inputs[f.data["name"]] = path(f).read_bytes()
                        if {"read_file", "Read"} & set(cfg["_agent"]["tools"]):
                            if f:
                                inputs[f.data["name"]] = path(f).read_bytes()
                            with db() as s:
                                for item in d["artifacts"]:
                                    artifact = get(s, item["artifact_id"])
                                    if (
                                        artifact.parent == t.id
                                        and artifact.owner == t.owner
                                    ):
                                        inputs[item["name"]] = path(
                                            artifact
                                        ).read_bytes()
                        sheet = d.get("selection")
                        if data and not sheet:
                            try:
                                sheet = inspect(data)
                            except Invalid:
                                sheet = dict(
                                    columns=data[0], count=len(data[1]), numeric=[]
                                )

                        def summarize(group: str, metric: str) -> str:
                            """Calculate a sum by group from this task's file and prepare Excel and HTML downloads.

                            Args:
                                group: Exact column name for grouping.
                                metric: Exact numeric column name to sum.
                            """
                            try:
                                args = confirm(
                                    sheet, "", {"group": group, "metric": metric}
                                )
                                stats, files = report(data, args)
                            except Invalid as exc:
                                return str(exc)
                            updates["_stats"] = stats
                            outputs[:] = [
                                pair for pair in outputs if pair[0].endswith(".md")
                            ] + files
                            return stats["summary"]

                        sources = {item["url"]: item for item in d.get("_sources", [])}
                        req = Request(
                            {
                                **cfg["_agent"],
                                "timeout": min(
                                    node.get("timeout", 120),
                                    cfg["_agent"].get("timeout", 120),
                                ),
                            },
                            cfg["_model"]["model"],
                            cfg["_skills"],
                            history,
                            "\n".join(
                                filter(
                                    None,
                                    [
                                        value,
                                        display(render(node.get("mapping"), scope))
                                        if node.get("mapping")
                                        else "",
                                        "只返回一个 JSON 对象"
                                        if cfg["_agent"].get("output_format") == "json"
                                        else "",
                                        d["goal"] if msg != d["goal"] else "",
                                        scope["message"],
                                        d.get("_answer"),
                                    ],
                                )
                            ),
                            sheet,
                            summarize if sheet and sheet["numeric"] else None,
                            tuple(
                                functions(cfg["_agent"], data, outputs, sources)
                                + file_functions(cfg["_agent"], inputs, outputs)
                                + bound_tools(issuer, cfg["_agent"].get("bindings", []))
                            ),
                            inputs=inputs,
                            outputs=outputs,
                        )
                        updates["_answer"] = asyncio.run(ask(job, runtime, req))
                        if sources:
                            updates["_sources"] = list(sources.values())
                        if cfg["_agent"].get("output_format") == "json":
                            result = json.loads(updates["_answer"])
                            if not isinstance(result, dict):
                                raise Invalid("模型未返回 JSON 对象")
                            updates["_stats"] = result
                    if kind in COMPUTE:
                        result = compute(
                            issuer, node, scope, cfg.get("_subflows", []), write_key
                        )
                        updates.update(
                            _answer=display(result),
                            _stats=result
                            if isinstance(result, dict)
                            else {"value": result},
                        )
                    if kind in COMPUTE or kind in ("agent", "inspect", "report"):
                        out = (
                            result
                            if kind in COMPUTE
                            else updates.get(
                                "_stats",
                                updates.get("selection", updates.get("_answer")),
                            )
                        )
                        updates.update(
                            _last=out,
                            variables={
                                **d.get("variables", {}),
                                node.get("output") or k: out,
                            },
                        )
                    break
                except Stopped:
                    raise
                except Exception as failure:
                    if attempt + 1 < tries:
                        with db() as s:
                            t, _, _ = active(s, job)
                            event(s, t, "step.retry", node_id=k, attempt=attempt + 2)
                        continue
                    if write_key:
                        raise Invalid("写入结果待核对，已禁止自动重发") from failure
                    if "error" not in edges[k]:
                        raise
                    nxt = edges[k]["error"]
                    outputs = []
                    updates = {
                        "_last": {"error": type(failure).__name__},
                        "_answer": "已转入异常分支",
                    }
            with db() as s:
                t, r, turn = active(s, job)
                for name, raw in outputs:
                    a = add(
                        s, t.owner, "artifact", dict(name=name, size=len(raw)), t.id
                    )
                    path(a).write_bytes(raw)
                    item = dict(
                        artifact_id=a.id,
                        name=name,
                        download_url=f"/api/v1/artifacts/{a.id}/download",
                    )
                    t.data["artifacts"] = [*t.data["artifacts"], item]
                    event(s, t, "artifact.created", artifact=item)
                if "_last" in updates:
                    event(s, t, "step.completed", node_id=k, output=updates["_last"])
                updates.update(_approved=None, _action=None)
                step = t.data.get("_steps", 0) + 1
                t.data.update(
                    **updates,
                    _steps=step,
                    _node=nxt,
                    progress=min(99, int(100 * step / len(nodes))),
                )
                if kind in ("inspect", "report"):
                    event(s, t, "tool.completed", tool=kind)
                event(s, t, "task.progress", node_id=k, progress=t.data["progress"])
    except Stopped:
        return
    except Exception as exc:
        error = (
            str(exc)
            if isinstance(exc, Invalid)
            else f"执行失败（{type(exc).__name__}），请检查配置或服务状态"
        )
        logging.error("run %s: %s", job[1], type(exc).__name__)
        try:
            with db() as s:
                finish(s, *active(s, job), "failed", error)
        except Stopped:
            pass


def main():
    init()
    cursor = "$"
    while True:
        deliver_one()
        job = claim()
        if job:
            process(job)
        else:
            try:
                result = bus.xread({stream: cursor}, block=1000, count=100)
                if result:
                    cursor = result[0][1][-1][0]
            except RedisError:
                time.sleep(1)


if __name__ == "__main__":
    main()
