"""Outbound destinations are provisioned by the operator, never inferred from model input."""

import asyncio
import hashlib
import hmac
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

import httpx
from sqlalchemy import select

from packages.analysis import Invalid
from packages.core import Record, db, get

HOOKS = {
    "task.waiting_input",
    "task.waiting_approval",
    "task.failed",
    "task.succeeded",
    "task.cancelled",
}


def allowed_url(url):
    try:
        p = urlsplit(url)
        if (
            p.scheme in {"http", "https"}
            and p.hostname
            and not p.username
            and not p.password
            and not p.query
            and not p.fragment
            and not re.search(r"[\\\s]", url)
            and f"{p.scheme}://{p.netloc}" in os.getenv("LAB_ORIGINS", "").split(",")
        ):
            return url
    except ValueError:
        pass
    raise Invalid("请使用管理员在 LAB_ORIGINS 中允许的地址，不得携带凭据或查询参数")


def credentials(ref, url, *, purpose="connector"):
    if not ref:
        return ""
    secret = json.loads(os.getenv("LAB_CREDENTIALS") or "{}").get(ref, {})
    u = urlsplit(url)
    if (
        secret.get("purpose", "connector") != purpose
        or not secret.get("token")
        or secret.get("origin") != f"{u.scheme}://{u.netloc}"
    ):
        raise Invalid("凭据未配置或与目标不匹配")
    return secret["token"]


async def mcp(config, tool, params, timeout):
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    url = allowed_url(config["url"])
    token = credentials(config["credential"], url)

    # Use a client that does not follow redirects to unapproved destinations.
    async with (
        asyncio.timeout(timeout),
        httpx.AsyncClient(
            headers={"Authorization": "Bearer " + token} if token else {},
            follow_redirects=False,
            trust_env=False,
            timeout=timeout,
        ) as client,
        streamable_http_client(url, http_client=client) as (rx, tx, _),
    ):
        async with ClientSession(rx, tx) as session:
            await session.initialize()
            discovered = (await session.list_tools()).tools
            if not tool:
                return [
                    dict(
                        name=t.name,
                        description=(t.description or "")[:300],
                        schema=t.inputSchema,
                        write=not bool(t.annotations and t.annotations.readOnlyHint),
                    )
                    for t in discovered
                ]
            live = next((t for t in discovered if t.name == tool["name"]), None)
            if (
                not live
                or live.inputSchema != tool["schema"]
                or (
                    not tool["write"]
                    and not (live.annotations and live.annotations.readOnlyHint)
                )
            ):
                raise Invalid("工具定义已变化")
            res = await session.call_tool(tool["name"], params)
            if res.isError:
                raise Invalid("MCP 调用失败")
            return res.structuredContent or [
                x.text for x in res.content if x.type == "text"
            ]


def external(config, tool=None, params=None, timeout=10, key=None):
    try:
        url = allowed_url(config["url"])
        if config["kind"] == "mcp":
            return asyncio.run(mcp(config, tool, params, timeout))
        token = credentials(config["credential"], url)
        headers = {"Authorization": "Bearer " + token} if token else {}
        if key:
            headers["Idempotency-Key"] = key
        write = tool and tool["write"]
        with httpx.stream(
            "POST" if write else "GET",
            url,
            headers=headers,
            params=None if write else params,
            json=params if write else None,
            timeout=timeout,
            trust_env=False,
        ) as r:
            r.raise_for_status()
            raw = bytearray()
            for part in r.iter_bytes():
                raw.extend(part)
                if len(raw) > 256000:
                    raise Invalid("返回内容超过 256KB")
        return json.loads(raw) if raw else {}
    except Invalid:
        raise
    except Exception:
        raise Invalid("连接失败，请检查地址、授权或返回格式") from None


def resolve(s, owner, binding):
    cid, _, name = binding.partition("/")
    c = get(s, cid)
    if not c or c.kind != "connector" or c.owner != owner or not c.data["enabled"]:
        raise Invalid("连接不存在或已停用")
    tool = next(
        (t for t in c.data["tools"] if t["name"] == name and name in c.data["grants"]),
        None,
    )
    if not tool:
        raise Invalid("工具未获授权")
    return c.data, tool


def call(owner, binding, args, timeout=10, key=None):
    with db() as s:
        cfg, tool = resolve(s, owner, binding)
    if tool["write"] and not key:
        raise Invalid("写操作必须经过流程审批")
    return external(cfg, tool, args, timeout, key)


def bound_tools(owner, bindings):
    def wrap(index, binding, tool):
        def query(arguments: str = "{}") -> str:
            # A fresh transaction checks revocation on each invocation.
            try:
                args = json.loads(arguments)
                if not isinstance(args, dict):
                    return "请输入 JSON 对象"
                with ThreadPoolExecutor(1) as pool:
                    result = pool.submit(call, owner, binding, args).result()
                return json.dumps(result, ensure_ascii=False)[:12000]
            except (Invalid, ValueError):
                return "调用失败或授权已失效"

        query.__name__ = (
            "connection_"
            + str(index)
            + "_"
            + re.sub("[^a-zA-Z0-9_]", "_", tool["name"])[:36]
        )
        query.__doc__ = (
            "Read "
            + tool["description"]
            + "; arguments is a JSON object string. Schema: "
            + json.dumps(tool["schema"])[:1500]
        )
        return query

    out = []
    with db() as s:
        for i, b in enumerate(bindings):
            _, t = resolve(s, owner, b)
            if t["write"]:
                raise Invalid("写工具仅允许绑定至审批流程")
            out.append(wrap(i, b, t))
    return out


def deliver_one():
    with db() as s:
        row = s.scalar(
            select(Record)
            .where(
                Record.kind == "delivery",
                Record.data["status"].as_string() == "pending",
                Record.data["due"].as_float() <= time.time(),
            )
            .order_by(Record.created)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if not row:
            return False
        app = get(s, row.parent)
        d = row.data
        d["attempts"] += 1
        if not app or not app.data["enabled"] or app.data["url"] != d["_destination"]:
            d.update(status="disabled")
            return True
        try:
            url = allowed_url(app.data["url"])
            timestamp = str(int(time.time()))
            body = json.dumps(d["payload"], separators=(",", ":")).encode()
            secret = credentials(app.data["signer"], url, purpose="webhook")
            if not secret:
                raise Invalid("缺少签名凭据")
            sig = hmac.new(
                secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256
            ).hexdigest()
            with httpx.stream(
                "POST",
                url,
                content=body,
                headers={
                    "Content-Type": "application/json",
                    "X-Lab-Time": timestamp,
                    "X-Lab-Signature": sig,
                },
                timeout=5,
                trust_env=False,
            ) as res:
                res.raise_for_status()
                d.update(status="delivered", code=res.status_code)
        except Exception:
            d.update(
                status="failed" if d["attempts"] >= 5 else "pending",
                due=time.time() + 5 * 2 ** d["attempts"],
            )
        return True
