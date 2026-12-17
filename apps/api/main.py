import asyncio
import json
import os
import secrets
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, UploadFile
from fastapi import Request as HTTPRequest
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

from packages.analysis import Invalid, confirm, read
from packages.core import (
    add,
    configured,
    db,
    digest,
    enqueue,
    event,
    events_after,
    get,
    init,
    notify,
    path,
    rows,
    terminal,
)
from packages.graph import validate
from packages.integrations import resolve
from packages.network import NETWORK
from packages.steps import check_steps
from packages.tools import CATALOG, NATIVE, ZONES
from packages.workspace import TEXT, allowed


@asynccontextmanager
async def lifespan(app):
    init()
    yield


app = FastAPI(title="Agent Lab", version="1.3", lifespan=lifespan)
P = "/api/v1"


def identity(
    request: HTTPRequest,
    auth: Annotated[HTTPAuthorizationCredentials, Depends(HTTPBearer())],
):
    for token in os.environ["LAB_API_KEYS"].split(","):
        if token.strip() and secrets.compare_digest(
            auth.credentials.encode(), token.strip().encode()
        ):
            token_id = digest(token.strip())
            return json.loads(os.getenv("LAB_IDENTITIES") or "{}").get(
                token_id, token_id
            )
    route = request.scope["route"].path
    if (
        auth.credentials.startswith("lab_")
        and (
            route.startswith(
                (
                    P + "/services/",
                    P + "/hooks/",
                    P + "/turns/",
                    P + "/tasks/",
                    P + "/files",
                    P + "/{kind}/",
                )
            )
            or route == P + "/sessions/{sid}/turns"
        )
        and not route.endswith(("/approvals", "/retry"))
    ):
        app_id = auth.credentials.split(".", 1)[0][4:]
        with db() as s:
            client = get(s, app_id)
            if (
                client
                and client.kind == "application"
                and client.data["enabled"]
                and secrets.compare_digest(
                    client.data["_hash"], digest(auth.credentials)
                )
            ):
                return client.id
    raise HTTPException(401, "访问密钥无效")


Owner = Annotated[str, Depends(identity)]


def own(s, u, k, kind, lock=False):
    r = get(s, k, lock)
    if not r or r.owner != u or r.kind != kind:
        raise HTTPException(404, "资源不存在")
    return r


@app.exception_handler(Invalid)
async def invalid(request, exc):
    return JSONResponse({"detail": str(exc)}, 422)


class NewSession(BaseModel):
    title: str = Field("新会话", min_length=1, max_length=100)
    agent_id: str = "analyst"
    workflow_id: str | None = None
    preview: bool = False
    external_id: str | None = None


class Input(BaseModel):
    message: str = Field(min_length=1, max_length=16000)
    file_ids: list[str] = Field(default_factory=list, max_length=1)
    task_id: str | None = None
    selection: dict[str, str] | None = None
    params: dict = Field(default_factory=dict)


class Branch(BaseModel):
    binding: str = ""
    mapping: dict = Field(default_factory=dict)


class Node(Branch):
    field: str = ""
    op: Literal["contains", "eq", "gt", "gte", "lt", "lte"] = "contains"
    output: str = Field("", pattern=r"^[a-zA-Z_0-9-]{0,64}$")
    ref: str = ""
    timeout: int = Field(10, ge=1, le=30)
    retries: int = Field(0, ge=0, le=2)
    limit: int = Field(10, ge=1, le=20)
    branches: list[Branch] = Field(default_factory=list, max_length=6)
    id: str = Field(min_length=1, max_length=90)
    kind: Literal[
        "start",
        "end",
        "input",
        "approval",
        "condition",
        "inspect",
        "report",
        "agent",
        "connector",
        "parallel",
        "transform",
        "loop",
        "subflow",
    ]
    x: float
    y: float
    value: str = Field("", max_length=1000)


class Edge(BaseModel):
    source: str
    target: str
    branch: Literal["", "yes", "no", "error"] = ""


class ToolOptions(BaseModel):
    timeout: int = Field(10, ge=1, le=30)
    timezone: str = "Asia/Shanghai"
    row_limit: int = Field(10, ge=1, le=50)


class Config(BaseModel):
    mode: Literal["react", "goal", "team", "a2a", "realtime"] = "react"
    criteria: str = Field("", max_length=1800)
    attempts: int = Field(3, ge=1, le=6)
    members: list[Annotated[str, Field(min_length=1, max_length=600)]] = Field(
        default_factory=list, max_length=6
    )
    remote: str = Field("", max_length=128)

    series: str = ""
    source_agent: str = ""
    description: str = Field("", max_length=500)
    avatar: str = Field("", max_length=12)
    manager: str = "本人"
    tags: list[str] = Field(default_factory=list, max_length=10)
    bindings: list[str] = Field(default_factory=list, max_length=20)
    max_steps: int = Field(8, ge=1, le=30)
    timeout: int = Field(120, ge=5, le=120)
    input_example: str = ""
    output_format: Literal["markdown", "json"] = "markdown"
    require_approval: bool = False
    name: str = Field(min_length=1, max_length=64)
    model: str = Field("", max_length=120)
    prompt: str = Field("", max_length=4000)
    instructions: str = Field("", max_length=4000)
    skills: list[str] = Field(default_factory=list, max_length=10)
    tools: list[str] = Field(default_factory=list, max_length=len(CATALOG))
    tool_options: ToolOptions = Field(default_factory=ToolOptions)
    nodes: list[Node] = Field(default_factory=list, max_length=40)
    edges: list[Edge] = Field(default_factory=list, max_length=80)
    published: bool = True


def catalog(s, u):
    c = {k: configured(s, u, k) for k in ("models", "agents", "skills", "workflows")}
    c["models"].append(
        dict(id="default", name="默认模型", model=os.getenv("MODEL_NAME", ""))
    )
    c["tools"] = [
        k for k in CATALOG if k != "mcp" or os.getenv("MCP_ENABLED") == "true"
    ]
    c["tool_details"] = [
        dict(
            id=k,
            name=name,
            description=description,
            category=category,
            native=k in NATIVE,
            network=k in NETWORK,
        )
        for k, (name, description, category) in CATALOG.items()
        if k in c["tools"]
    ]
    c["remotes"] = list(json.loads(os.getenv("LAB_A2A") or "{}"))
    c["voice_model"] = (
        os.getenv("LAB_VOICE_MODEL", "")
        if os.getenv("LAB_VOICE_READY") == "yes" or os.getenv("LAB_VOICE_KEY")
        else ""
    )
    c["timezones"] = ZONES
    records = rows(s, u, "config", "agents")
    c["versions"] = [{**r.data, "created": r.created} for r in records]
    c["agents"] = [a for a in c["agents"] if not a.get("series")]
    c["directories"] = [r.public() for r in rows(s, u, "directory")]
    c["connections"] = [r.public() for r in rows(s, u, "connector")]
    for directory in c["directories"]:
        source = directory.get("source_agent")
        if source and (not directory["enabled"] or directory["active"]):
            c["agents"] = [a for a in c["agents"] if a["id"] != source]
        if directory["enabled"] and directory["active"]:
            a = next((x for x in c["versions"] if x["id"] == directory["active"]), None)
            if a:
                c["agents"].append(
                    {
                        **a,
                        "id": source or directory["directory_id"],
                        "version_id": a["id"],
                    }
                )
    return c


def find(c, k, key):
    if k == "agents":
        for x in c["versions"]:
            if (
                x["id"] == key
                and x["published"]
                and x.get("series")
                and any(a.get("series") == x["series"] for a in c["agents"])
            ):
                return x
    for r in c[k]:
        if r["id"] == key:
            return r
    raise Invalid("找不到配置 " + str(key))


@app.get(P + "/catalog")
def list_config(u: Owner):
    with db() as s:
        c = catalog(s, u)
        c["activity"] = {}
        sessions_by_id = {
            r.id: r.data["_agent"].get("series") or r.data["agent_id"]
            for r in rows(s, u, "session")
        }
        for t in rows(s, u, "task"):
            if t.parent in sessions_by_id:
                c["activity"][sessions_by_id[t.parent]] = t.created
        c["drafts"] = [
            r.data for r in rows(s, u, "config", "workflows") if not r.data["published"]
        ]
        return c


@app.post(P + "/config/{kind}")
def configure(
    kind: Literal["models", "agents", "skills", "workflows"], cfg: Config, u: Owner
):
    with db() as s:
        c = catalog(s, u)
        d = cfg.model_dump()
        directory = None
        if kind == "workflows" and cfg.published:
            validate(d)
            check_steps(s, u, d["nodes"], c["workflows"])
        if kind == "agents":
            if cfg.mode != "react" and cfg.model == "local":
                raise Invalid("表格流程不能使用此执行方式")
            if cfg.mode in ("a2a", "realtime"):
                if (
                    cfg.tools
                    or cfg.bindings
                    or cfg.skills
                    or cfg.output_format != "markdown"
                ):
                    raise Invalid(
                        "远程与语音助手仅支持文本输出配置，不允许附加本地工具或技能"
                    )
                if (
                    cfg.mode == "a2a"
                    and cfg.published
                    and cfg.remote not in c["remotes"]
                ):
                    raise Invalid("请先配置受信任的 A2A 服务")
                if cfg.mode == "realtime" and cfg.published and not c["voice_model"]:
                    raise Invalid("请先配置 LAB_VOICE_MODEL 和 LAB_VOICE_KEY")
            if (
                cfg.mode == "team"
                and cfg.published
                and (not cfg.members or any(not m.strip() for m in cfg.members))
            ):
                raise Invalid("请配置团队成员职责")
            for b in cfg.bindings:
                if resolve(s, u, b)[1]["write"]:
                    raise Invalid("写操作请通过工作流审批")
            if cfg.series:
                directory = own(s, u, cfg.series, "directory", True)
            elif cfg.source_agent:
                key = "directory_" + digest([u, cfg.source_agent])
                directory = get(s, key, True)
                if not directory:
                    original = find(c, "agents", cfg.source_agent)
                    if original.get("series"):
                        raise Invalid("请通过智能体目录进行编辑")
                    directory = add(
                        s,
                        u,
                        "directory",
                        dict(active="", enabled=True, source_agent=cfg.source_agent),
                        key=key,
                    )
            else:
                directory = add(s, u, "directory", dict(active="", enabled=True))
            d["source_agent"] = directory.data.get("source_agent", "")
            d["series"] = directory.id
        if kind == "agents":
            find(c, "models", cfg.model)
            for k in cfg.skills:
                find(c, "skills", k)
            if set(cfg.tools) - set(c["tools"]):
                raise Invalid("工具未开启")
            if cfg.tool_options.timezone not in ZONES:
                raise Invalid("不支持的时区")
            if cfg.model == "local" and set(cfg.tools) - {"inspect", "report"}:
                raise Invalid("本地表格流程仅支持检查表格与分组报告，请选择语言模型")
        if kind == "models" and not cfg.model.strip():
            raise Invalid("模型名称不能为空")
        if kind == "skills" and not cfg.instructions.strip():
            raise Invalid("请填写技能指令")
        d.update(
            id=uuid.uuid4().hex,
            version=1
            + sum(r.data["name"] == cfg.name for r in rows(s, u, "config", kind)),
        )
        if directory:
            versions = [
                v
                for v in rows(s, u, "config", kind)
                if v.data.get("series") == directory.id
            ]
            d["version"] = 1 + sum(v.data["published"] for v in versions)
            if not cfg.published:
                d["id"] = next(
                    (v.data["id"] for v in versions if not v.data["published"]), d["id"]
                )
            for v in versions:
                if not v.data["published"]:
                    s.delete(v)
            if cfg.published:
                directory.data.update(active=d["id"], enabled=True)
        add(s, u, "config", d, kind)
        return d


@app.post(P + "/sessions")
def create(body: NewSession, u: Owner):
    with db() as s:
        c = catalog(s, u)
        agent = (
            next((x for x in c["versions"] if x["id"] == body.agent_id), None)
            if body.preview
            else None
        )
        agent = agent or find(c, "agents", body.agent_id)
        model = find(c, "models", agent["model"])
        skills = [find(c, "skills", k) for k in agent["skills"]]
        flow = find(c, "workflows", body.workflow_id) if body.workflow_id else None
        if not flow and agent["model"] == "local":
            flow = c["workflows"][0]
        if (
            flow
            and any(n["kind"] == "agent" for n in flow["nodes"])
            and agent["model"] == "local"
        ):
            raise Invalid("流程包含智能体节点，请选择通用助手或已配置语言模型的智能体")
        return add(
            s,
            u,
            "session",
            dict(
                **body.model_dump(),
                status="active",
                _agent=agent,
                _model=model,
                _skills=skills,
                _flow=flow,
                _subflows=[
                    v
                    for v in c["workflows"]
                    if flow and any(n.get("ref") == v["id"] for n in flow["nodes"])
                ],
            ),
        ).public()


@app.get(P + "/sessions")
def sessions(u: Owner):
    with db() as s:
        return [r.public() for r in reversed(rows(s, u, "session"))]


@app.get(P + "/sessions/{sid}")
def session(sid: str, u: Owner):
    with db() as s:
        return own(s, u, sid, "session").public()


@app.get(P + "/sessions/{sid}/{collection}")
def history(sid: str, collection: Literal["turns", "tasks"], u: Owner):
    with db() as s:
        own(s, u, sid, "session")
        return [r.public() for r in rows(s, u, collection[:-1], sid)]


@app.post(P + "/sessions/{sid}/turns", status_code=202)
@app.post(P + "/sessions/{sid}/tasks", status_code=202)
def submit(
    sid: str,
    body: Input,
    u: Owner,
    idempotency_key: Annotated[str | None, Header()] = None,
):
    with db() as s:
        sess = own(s, u, sid, "session", True)
        h = digest(
            body.model_dump() if body.params else body.model_dump(exclude={"params"})
        )
        if u.startswith("application_") and not body.task_id:
            raise HTTPException(403, "请使用已授权服务创建任务")
        if idempotency_key:
            key = digest([u, sid, idempotency_key])
            prev = get(s, key)
            if prev:
                if prev.data["hash"] != h:
                    raise HTTPException(409, "幂等键已用于其他请求")
                return prev.data["response"]
        if any(
            r.data["status"] in ("running", "queued") for r in rows(s, u, "task", sid)
        ):
            raise HTTPException(409, "会话执行中")
        if body.task_id:
            t = own(s, u, body.task_id, "task", True)
            if t.parent != sid or t.data["status"] != "waiting_input":
                raise HTTPException(409, "任务未等待输入")
            if body.file_ids:
                raise Invalid("请新建任务更换文件")
            if t.data.get("selection"):
                t.data["selection"] = confirm(
                    t.data["selection"], body.message, body.selection
                )
        else:
            if body.file_ids:
                own(s, u, body.file_ids[0], "file")
            if (
                sess.data["_flow"]
                and any(n["kind"] == "inspect" for n in sess.data["_flow"]["nodes"])
                and not body.file_ids
            ):
                raise Invalid("请先上传 Excel 或 CSV")
            t = add(
                s,
                u,
                "task",
                dict(
                    session_id=sid,
                    goal=body.message,
                    params=body.params,
                    file_ids=body.file_ids,
                    progress=0,
                    status="queued",
                    artifacts=[],
                ),
                sid,
            )
            event(s, t, "task.created")
        turn = add(
            s, u, "turn", dict(session_id=sid, task_id=t.id, message=body.message), sid
        )
        run = enqueue(s, t, turn)
        resp = turn.public()
        if idempotency_key:
            add(s, u, "request", dict(hash=h, response=resp), sid, key)
    notify(run)
    return resp


@app.get(P + "/turns/{tid}")
def turn(tid: str, u: Owner):
    with db() as s:
        r = own(s, u, tid, "turn")
        return dict(**r.public(), task_status=get(s, r.data["task_id"]).data["status"])


@app.get(P + "/tasks/{tid}")
def task(tid: str, u: Owner):
    with db() as s:
        t = own(s, u, tid, "task")
        return dict(**t.public(), runs=[r.public() for r in rows(s, u, "run", tid)])


@app.get(P + "/tasks/{tid}/result")
def result(tid: str, u: Owner):
    with db() as s:
        t = own(s, u, tid, "task")
        return JSONResponse(t.public(), 200 if t.data["status"] in terminal else 202)


@app.get(P + "/tasks/{tid}/events")
def events(
    tid: str,
    u: Owner,
    last_event_id: Annotated[int, Header()] = 0,
    after: int = 0,
    once: bool = False,
):
    cursor = max(last_event_id, after)

    def batch(pos):
        with db() as s:
            t = own(s, u, tid, "task")
            return t.data["status"], events_after(s, t, pos)

    first = batch(cursor)
    if once:
        return first[1]

    async def send():
        pos = cursor
        current = first
        count = 0
        while True:
            status, items = current
            for item in items:
                pos = item["seq"]
                yield f"id: {pos}\nevent: {item['type']}\ndata: {json.dumps(item, ensure_ascii=False)}\n\n"
            if status in terminal or status.startswith("waiting"):
                break
            count += 1
            if count % 50 == 0:
                yield ": ping\n\n"
            await asyncio.sleep(0.3)
            current = await asyncio.to_thread(batch, pos)

    return StreamingResponse(
        send(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


class Approval(BaseModel):
    approved: bool
    turn_id: str


@app.post(P + "/tasks/{tid}/cancel")
def cancel(tid: str, u: Owner):
    return control(tid, "cancel", u)


@app.post(P + "/tasks/{tid}/retry", status_code=202)
def retry(tid: str, u: Owner):
    return control(tid, "retry", u)


@app.post(P + "/tasks/{tid}/approvals")
def approval(tid: str, u: Owner, body: Approval):
    return control(tid, "approvals", u, body)


def control(
    tid: str,
    action: Literal["cancel", "retry", "approvals"],
    u: Owner,
    body: Approval | None = None,
):
    run = None
    with db() as s:
        sid = own(s, u, tid, "task").parent
        own(s, u, sid, "session", True)
        t = own(s, u, tid, "task", True)
        d = t.data
        turn = get(s, d["turn_id"])
        if action == "approvals":
            if not body or body.turn_id != turn.id or d["status"] != "waiting_approval":
                raise HTTPException(409, "审批已过期")
            if body.approved and d.get("_pending"):
                d["_approved"] = d.pop("_pending")
            event(s, t, "approval.decided", approved=body.approved)
        if action == "cancel" or (action == "approvals" and not body.approved):
            if d["status"] in terminal:
                raise HTTPException(409, "任务已结束")
            d["status"] = "cancelled"
            if turn.data["status"] != "completed":
                turn.data["status"] = "cancelled"
                active_run = get(s, d["run_id"], True)
                active_run.data["status"] = "cancelled"
            event(s, t, "task.cancelled")
        else:
            if action == "retry" and d["status"] != "failed":
                raise HTTPException(409, "仅可重试失败任务")
            if any(
                r.data["status"] in ("running", "queued")
                for r in rows(s, u, "task", sid)
            ):
                raise HTTPException(409, "会话执行中")
            next_turn = add(
                s,
                u,
                "turn",
                dict(
                    session_id=sid,
                    task_id=tid,
                    message="已批准" if action == "approvals" else turn.data["message"],
                ),
                sid,
            )
            run = enqueue(s, t, next_turn)
        response = t.public()
    if run:
        notify(run)
    return response


@app.post(P + "/files")
def upload(file: UploadFile, u: Owner):
    raw = file.file.read(5_000_001)
    if len(raw) > 5_000_000:
        raise HTTPException(413, "文件不能超过 5 MB")
    name = (file.filename or "").replace(chr(92), "/").split("/")[-1][:180]
    try:
        if not allowed(name):
            raise Invalid("文件名或格式不支持")
        if Path(name).suffix.lower() in {".csv", ".xlsx"}:
            read(raw, name)
        elif name.lower().endswith(".wav"):
            import io
            import wave

            with wave.open(io.BytesIO(raw), "rb") as audio:
                if (
                    audio.getnchannels(),
                    audio.getsampwidth(),
                    audio.getframerate(),
                ) != (1, 2, 24000):
                    raise Invalid("语音输入需为单声道 24 kHz PCM16 WAV")
        elif Path(name).suffix.lower() in TEXT:
            raw.decode("utf-8-sig")
        else:
            raise Invalid("仅支持 UTF-8 文本、WAV、CSV 或 XLSX")
    except Invalid:
        raise
    except Exception:
        raise Invalid("请检查表格格式或 CSV 的 UTF-8 编码")
    with db() as s:
        f = add(s, u, "file", dict(name=name, size=len(raw)))
        path(f).write_bytes(raw)
        return f.public()


@app.get(P + "/files")
def files(u: Owner):
    with db() as s:
        return [f.public() for f in reversed(rows(s, u, "file"))]


@app.get(P + "/{kind}/{fid}/download")
def download(kind: Literal["files", "artifacts"], fid: str, u: Owner):
    with db() as s:
        f = own(s, u, fid, kind[:-1])
        return FileResponse(
            path(f), filename=f.data["name"], media_type="application/octet-stream"
        )


from apps.api.platform import router as platform_router  # noqa: E402

app.include_router(platform_router)
