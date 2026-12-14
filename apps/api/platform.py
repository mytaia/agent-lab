import json
import os
import secrets
import time
from copy import deepcopy
from typing import Annotated, Literal

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from apps.api.main import (
    Approval,
    Config,
    Input,
    Node,
    Owner,
    P,
    catalog,
    configure,
    control,
    find,
    own,
)
from packages.analysis import Invalid
from packages.core import Record, add, db, digest, enqueue, event, get, notify, rows
from packages.integrations import HOOKS, allowed_url, credentials, external
from packages.steps import check_steps, compute, condition, render

router = APIRouter(prefix=P)
Name = Annotated[str, Field(min_length=1, max_length=80)]


@router.get("/agents/{agent}/runs")
def history(agent: str, u: Owner):
    with db() as s:
        ids = {
            r.id
            for r in rows(s, u, "session")
            if agent in (r.data["agent_id"], r.data["_agent"].get("series"))
        }
        return [r.public() for r in reversed(rows(s, u, "task")) if r.parent in ids][
            :50
        ]


@router.post("/agents/{agent}/release")
def release(agent: str, u: Owner, version_id: str = "", enabled: bool = True):
    with db() as s:
        d = own(s, u, agent, "directory", True)
        if version_id:
            if not any(
                x.data.get("series") == agent
                and x.data["id"] == version_id
                and x.data["published"]
                for x in rows(s, u, "config", "agents")
            ):
                raise Invalid("请选择本智能体已发布版本")
            d.data["active"] = version_id
        d.data["enabled"] = enabled
        return d.public()


class Connector(BaseModel):
    name: Name
    kind: Literal["http", "mcp"]
    url: str
    credential: str = ""
    method: Literal["GET", "POST"] = "GET"
    description: str = Field("", max_length=300)


@router.post("/connectors")
def connect(body: Connector, u: Owner):
    cfg = body.model_dump()
    allowed_url(body.url)
    if body.credential and not admin(u):
        raise HTTPException(403, "仅管理员可以绑定服务端凭据")
    credentials(body.credential, body.url)
    tools = (
        external(cfg)
        if body.kind == "mcp"
        else [
            dict(
                name="request",
                description=body.description or body.name,
                schema={"type": "object"},
                write=body.method == "POST",
            )
        ]
    )
    with db() as s:
        return add(
            s,
            u,
            "connector",
            dict(
                **cfg,
                enabled=True,
                tools=tools,
                grants=[t["name"] for t in tools if not t["write"]],
            ),
        ).public()


class Access(BaseModel):
    grants: list[str]
    enabled: bool


@router.post("/connectors/{cid}/access")
def access(cid: str, body: Access, u: Owner):
    with db() as s:
        c = own(s, u, cid, "connector", True)
        if set(body.grants) - {t["name"] for t in c.data["tools"]}:
            raise Invalid("工具不存在")
        c.data.update(body.model_dump())
        return c.public()


@router.post("/connectors/{cid}/test")
def probe(cid: str, u: Owner):
    with db() as s:
        cfg = own(s, u, cid, "connector").data
    if not cfg["enabled"]:
        raise Invalid("连接已停用")
    if cfg["kind"] == "http" and cfg["method"] == "POST":
        import httpx

        try:
            r = httpx.options(allowed_url(cfg["url"]), timeout=5, trust_env=False)
            return {"status": "已收到 OPTIONS 响应，未执行写入", "code": r.status_code}
        except httpx.HTTPError:
            raise Invalid("无法连接")
    value = external(cfg)
    return {"status": "连接正常", "tools": value if cfg["kind"] == "mcp" else []}


@router.post("/steps/test")
def test_step(body: Node, u: Owner, scope: dict):
    n = body.model_dump()
    with db() as s:
        flows = catalog(s, u)["workflows"]
        check_steps(s, u, [n], flows)
    if body.kind == "condition":
        return condition(n, scope)
    if body.kind in ("connector", "transform", "loop", "parallel", "subflow"):
        return compute(u, n, scope, flows)
    return {"preview": render(n["value"], scope)}


class Service(BaseModel):
    name: Name
    agent_id: str
    workflow_id: str = ""


@router.post("/services")
def publish(body: Service, u: Owner):
    with db() as s:
        c = catalog(s, u)
        a = find(c, "agents", body.agent_id)
        f = (
            find(c, "workflows", body.workflow_id)
            if body.workflow_id
            else (c["workflows"][0] if a["model"] == "local" else None)
        )
        if (
            a["model"] == "local"
            and f
            and any(n["kind"] == "agent" for n in f["nodes"])
        ):
            raise Invalid("流程需要语言模型")
        snapshot = dict(
            _agent=a,
            _model=find(c, "models", a["model"]),
            _skills=[find(c, "skills", k) for k in a["skills"]],
            _flow=f,
            _subflows=[
                v
                for v in c["workflows"]
                if f and any(n.get("ref") == v["id"] for n in f["nodes"])
            ],
            _issuer=u,
        )
        return add(
            s,
            u,
            "service",
            dict(
                **body.model_dump(),
                version_id=a.get("version_id", a["id"]),
                _snapshot=snapshot,
            ),
        ).public()


class Client(BaseModel):
    name: Name
    services: list[str]
    quota: int = Field(100, ge=1, le=1000000)
    enabled: bool = True
    url: str = ""
    signer: str = ""
    events: list[str] = Field(default_factory=lambda: sorted(HOOKS))
    inbound: bool = False


def rotate(app):
    key = "lab_" + app.id + "." + secrets.token_urlsafe(32)
    app.data["_hash"] = digest(key)
    return {**app.public(), "key": key}


@router.post("/applications")
def application(body: Client, u: Owner, app_id: str = ""):
    if set(body.events) - HOOKS:
        raise Invalid("回调事件无效")
    if body.signer and not admin(u):
        raise HTTPException(403, "仅管理员可以绑定签名凭据")
    if body.url and not credentials(
        body.signer, allowed_url(body.url), purpose="webhook"
    ):
        raise Invalid("必须指定 Webhook 签名凭据")
    with db() as s:
        for k in body.services:
            own(s, u, k, "service")
        if app_id:
            app = own(s, u, app_id, "application", True)
            app.data.update(body.model_dump())
            return app.public()
        return rotate(add(s, u, "application", dict(**body.model_dump(), used=0)))


@router.post("/applications/{aid}/rotate")
def rotate_key(aid: str, u: Owner):
    with db() as s:
        return rotate(own(s, u, aid, "application", True))


@router.get("/platform")
def platform(u: Owner):
    with db() as s:
        apps = rows(s, u, "application")
        calls = [r.public() for a in apps for r in rows(s, a.id, "task")]
        return {
            "applications": [a.public() for a in apps],
            "services": [r.public() for r in rows(s, u, "service")],
            "calls": sorted(calls, key=lambda r: -r["created"])[:100],
            "deliveries": [r.public() for r in rows(s, u, "delivery")[-100:][::-1]],
            "events": sorted(HOOKS),
            "origins": os.getenv("LAB_ORIGINS", "").split(","),
            "credentials": [
                k
                for k, v in json.loads(os.getenv("LAB_CREDENTIALS") or "{}").items()
                if v.get("purpose", "connector") == "connector"
            ]
            if admin(u)
            else [],
            "signers": [
                k
                for k, v in json.loads(os.getenv("LAB_CREDENTIALS") or "{}").items()
                if v.get("purpose") == "webhook"
            ]
            if admin(u)
            else [],
        }


@router.post("/deliveries/{did}/replay")
def replay(did: str, u: Owner):
    with db() as s:
        r = own(s, u, did, "delivery", True)
        r.data.update(status="pending", due=time.time(), attempts=0)
        return r.public()


@router.post("/applications/{aid}/tasks/{tid}/approvals")
def decide(aid: str, tid: str, body: Approval, u: Owner):
    with db() as s:
        own(s, u, aid, "application")
    return control(tid, "approvals", aid, body)


def invoke_service(sid, u, body, idem, inbound):
    if not u.startswith("application_"):
        raise HTTPException(403, "请使用应用密钥")
    if body.task_id:
        raise Invalid("使用会话接口续接任务")
    with db() as s:
        app = get(s, u, True)
        if (
            not app.data["enabled"]
            or sid not in app.data["services"]
            or (inbound and not app.data["inbound"])
        ):
            raise HTTPException(403, "应用未授权")
        svc = own(s, app.owner, sid, "service")
        h = digest(body.model_dump())
        key = digest(["service", u, sid, idem])
        prev = get(s, key)
        if prev:
            if prev.data["hash"] != h:
                raise HTTPException(409, "幂等键冲突")
            return prev.data["response"]
        if app.data["used"] >= app.data["quota"]:
            raise HTTPException(429, "已达任务配额")
        snap = svc.data["_snapshot"]
        if (
            snap["_agent"].get("series")
            and not own(s, app.owner, snap["_agent"]["series"], "directory").data[
                "enabled"
            ]
        ):
            raise Invalid("智能体已停用")
        if body.file_ids:
            own(s, u, body.file_ids[0], "file")
        if (
            snap["_flow"]
            and any(n["kind"] == "inspect" for n in snap["_flow"]["nodes"])
            and not body.file_ids
        ):
            raise Invalid("需要表格文件")
        app.data["used"] += 1
        sess = add(
            s,
            u,
            "session",
            dict(
                **snap,
                title=body.message[:60],
                status="active",
                agent_id=svc.data["agent_id"],
                workflow_id=svc.data["workflow_id"],
            ),
        )
        t = add(
            s,
            u,
            "task",
            dict(
                application_id=u,
                service_id=sid,
                version_id=svc.data["version_id"],
                session_id=sess.id,
                goal=body.message,
                params=body.params,
                file_ids=body.file_ids,
                progress=0,
                status="queued",
                artifacts=[],
            ),
            sess.id,
        )
        event(s, t, "task.created")
        turn = add(
            s,
            u,
            "turn",
            dict(session_id=sess.id, task_id=t.id, message=body.message),
            sess.id,
        )
        run = enqueue(s, t, turn)
        resp = turn.public()
        add(s, u, "request", dict(hash=h, response=resp), sess.id, key)
    notify(run)
    return resp


Idem = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=200)]


@router.post("/services/{sid}/tasks", status_code=202)
def start(sid: str, body: Input, u: Owner, idem: Idem):
    return invoke_service(sid, u, body, idem, False)


@router.post("/hooks/{sid}", status_code=202)
def inbound(sid: str, body: Input, u: Owner, idem: Idem):
    return invoke_service(sid, u, body, idem, True)


class Listing(BaseModel):
    kind: Literal["agents", "workflows", "skills", "plugins"]
    source: str = ""
    name: Name
    notes: Name
    example: str = ""
    manifest: dict = Field(default_factory=dict)


def admin(u):
    first = digest(os.environ["LAB_API_KEYS"].split(",")[0].strip())
    return u == json.loads(os.getenv("LAB_IDENTITIES") or "{}").get(first, first)


def manifest_for(body, c):
    if body.kind == "plugins":
        m = body.manifest
        if (
            set(m) - {"requires", "tools", "instructions", "mcp_tools"}
            or m.get("requires") != "1.3"
        ):
            raise Invalid("仅支持 1.3 声明式插件清单")
        if not all(
            isinstance(m.get(k, []), list)
            and all(isinstance(x, str) for x in m.get(k, []))
            for k in ("tools", "mcp_tools")
        ) or not isinstance(m.get("instructions", ""), str):
            raise Invalid("插件清单格式错误")
        if set(m.get("tools", [])) - set(c["tools"]) or "mcp" in m.get("tools", []):
            raise Invalid("请使用内置工具或显式绑定 MCP 工具")
        value = Config(
            name=body.name,
            tools=m.get("tools", []),
            model="default",
            prompt=m.get("instructions", ""),
            bindings=m.get("mcp_tools", []),
        ).model_dump()
    else:
        value = deepcopy(find(c, body.kind, body.source))
    if value.get("mode") in ("realtime", "a2a"):
        raise Invalid("远程和语音配置不能作为模板共享")
    slots = {}

    def slot(b):
        if not b:
            return ""
        if b not in slots:
            slots[b] = "binding_" + str(len(slots) + 1)
        return slots[b]

    value["bindings"] = [slot(b) for b in value.get("bindings", [])]
    for n in value.get("nodes", []):
        if n.get("ref"):
            raise Invalid("请先将子流程展开，再分享模板")
        for part in [n, *n.get("branches", [])]:
            part["binding"] = slot(part.get("binding"))
    if value.get("model") not in ("local", "default"):
        value["model"] = "default"
    if "mcp" in value.get("tools", []):
        raise Invalid("共享前请改用明确的连接器授权")
    for k in (
        "id",
        "series",
        "source_agent",
        "manager",
        "version",
        "version_id",
        "created",
    ):
        value.pop(k, None)
    value["skills"] = [k for k in value.get("skills", []) if k == "analysis"]
    return value, list(slots.values())


@router.post("/market")
def listing(body: Listing, u: Owner):
    with db() as s:
        template, slots = manifest_for(body, catalog(s, u))
        series = digest([u, body.kind, body.name])
        version = 1 + len(rows(s, u, "listing", series))
        return add(
            s,
            u,
            "listing",
            dict(
                name=body.name,
                kind=body.kind,
                series=series,
                notes=body.notes,
                example=body.example,
                version=version,
                slots=slots,
                permissions=template.get("tools", []),
                template=template,
                requires="1.3",
                status="review",
            ),
            series,
        ).public()


@router.get("/market")
def market(u: Owner):
    with db() as s:
        return dict(
            admin=admin(u),
            items=[
                r.public()
                for r in s.scalars(
                    select(Record)
                    .where(Record.kind == "listing")
                    .order_by(Record.created.desc())
                )
                if admin(u) or r.owner == u or r.data["status"] == "published"
            ],
            installed=[r.public() for r in rows(s, u, "install")],
        )


@router.post("/market/{lid}/review")
def review(lid: str, u: Owner, approve: bool):
    if not admin(u):
        raise HTTPException(403, "需要市场管理员")
    with db() as s:
        r = get(s, lid, True)
        if not r or r.kind != "listing":
            raise Invalid("找不到模板")
        r.data["status"] = "published" if approve else "rejected"
        return r.public()


class Installation(BaseModel):
    bindings: dict[str, str] = Field(default_factory=dict)
    accepted: list[str]


@router.post("/market/{lid}/install")
def install(lid: str, body: Installation, u: Owner):
    with db() as s:
        item = get(s, lid)
        if not item or item.kind != "listing" or item.data["status"] != "published":
            raise Invalid("模板未上架")
        d = item.data
        if (
            sorted(body.accepted) != sorted(d["permissions"])
            or set(body.bindings) != set(d["slots"])
            or not all(body.bindings.values())
        ):
            raise Invalid("需要确认全部权限并重新绑定连接")
        x = deepcopy(d["template"])
        x.update(name=d["name"], published=True)
        x["bindings"] = [body.bindings[k] for k in x.get("bindings", [])]
        for n in x.get("nodes", []):
            for part in [n, *n.get("branches", [])]:
                if part.get("binding"):
                    part["binding"] = body.bindings[part["binding"]]
        previous = rows(s, u, "install", d["series"])
        if previous and previous[-1].data.get("directory"):
            x["series"] = previous[-1].data["directory"]
    kind = "agents" if d["kind"] == "plugins" else d["kind"]
    cfg = configure(kind, Config(**x), u)
    with db() as s:
        for prev in rows(s, u, "install", d["series"]):
            prev.data["active"] = False
            if kind != "agents":
                for r in rows(s, u, "config", kind):
                    if r.data["id"] == prev.data["copy"]:
                        r.data["published"] = False
        return add(
            s,
            u,
            "install",
            dict(
                name=d["name"],
                listing=lid,
                kind=kind,
                copy=cfg["id"],
                directory=cfg.get("series"),
                active=True,
                version=d["version"],
                series=d["series"],
            ),
            d["series"],
        ).public()


@router.post("/installs/{iid}/remove")
def remove(iid: str, u: Owner):
    with db() as s:
        r = own(s, u, iid, "install", True)
        if not r.data["active"]:
            raise Invalid("该版本已停用")
        if r.data["directory"]:
            folder = own(s, u, r.data["directory"], "directory", True)
            folder.data["enabled"] = False
        else:
            for cfg in rows(s, u, "config", r.data["kind"]):
                if cfg.data["id"] == r.data["copy"]:
                    cfg.data["published"] = False
        r.data["active"] = False
        return r.public()


@router.get("/applications/{aid}/tasks/{tid}/review")
def review_task(aid: str, tid: str, u: Owner):
    with db() as s:
        own(s, u, aid, "application")
        task = own(s, aid, tid, "task")
        return own(s, aid, task.data["turn_id"], "turn").data.get("output", {})
