import io
import json
import os
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook

tmp = tempfile.TemporaryDirectory()
os.environ.update(
    DATABASE_URL="sqlite:///" + tmp.name + "/test.db",
    WORKSPACE=tmp.name,
    LAB_API_KEYS="test,other",
    MODEL_NAME="stub",
    MODEL_API_KEY="stub",
)
from apps.api.main import app
from apps.worker.main import claim, process
from packages.core import db, engine, get


@pytest.fixture
def client():
    with (
        patch("apps.api.main.notify"),
        TestClient(
            app,
            base_url="http://testserver/api/v1/",
            headers={"Authorization": "Bearer test"},
        ) as c,
    ):
        yield c
    engine.dispose()


def send(c, route, **kw):
    res = c.post(route, json=kw)
    assert res.is_success, res.text
    return res.json()


def test_sheet(client):
    c = client
    wb = Workbook()
    for row in [
        ["地区", "收入", "利润"],
        ["南", 20, 10],
        ["北", 10, 7],
        ["南", 15, 5],
        ["北", None, None],
    ]:
        wb.active.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    fid = c.post("files", files={"file": ("销售.xlsx", buf.getvalue())}).json()[
        "file_id"
    ]
    sid = send(c, "sessions")["session_id"]
    url = f"sessions/{sid}/turns"
    args = dict(
        headers={"Idempotency-Key": "test"}, json=dict(message="分析", file_ids=[fid])
    )
    a = c.post(url, **args).json()
    assert c.post(url, **args).json() == a
    assert c.post(url, json={"message": "并发"}).status_code == 409
    job = claim()
    with db() as s:
        run = get(s, job[1])
        run.data["lease"] = 0
    engine.dispose()
    process(claim())
    process(job)
    tid = a["task_id"]
    base = "tasks/" + tid
    assert c.get(base + "/result").status_code == 202
    assert c.get("turns/" + a["turn_id"]).json()["task_status"] == "waiting_input"
    engine.dispose()
    b = send(c, url, message="按地区分组，收入求和", task_id=tid)
    process(claim())
    result = c.get(base + "/result").json()
    assert result["status"] == "succeeded", result
    assert result["result"]["data"]["total"] == "45"
    assert b["task_id"] == tid
    assert len(c.get(f"sessions/{sid}/turns").json()) == 2
    assert (
        "task.succeeded" in c.get(base + "/events", headers={"Last-Event-ID": "1"}).text
    )
    assert c.get(base, headers={"Authorization": "Bearer other"}).status_code == 404
    x = result["artifacts"][1]["artifact_id"]
    data = c.get("artifacts/" + x + "/download").content
    assert load_workbook(io.BytesIO(data)).active["B2"].value == 35


def test_approval(client):
    c = client
    nodes = [
        dict(id=str(i), kind=k, x=0, y=i, value="通过")
        for i, k in enumerate(["start", "condition", "approval", "end"])
    ]
    edges = [
        dict(source="0", target="1"),
        dict(source="1", target="2", branch="yes"),
        dict(source="1", target="3", branch="no"),
        dict(source="2", target="3"),
    ]
    assert (
        c.post("config/workflows", json=dict(name="错误", nodes=nodes)).status_code
        == 422
    )
    w = send(c, "config/workflows", name="审批", nodes=nodes, edges=edges)
    sid = send(c, "sessions", workflow_id=w["id"])["session_id"]
    for msg in ["通过", "其他"]:
        a = send(c, f"sessions/{sid}/tasks", message=msg)
        process(claim())
        base = "tasks/" + a["task_id"]
        if msg == "通过":
            assert c.get(base).json()["status"] == "waiting_approval"
            send(c, base + "/approvals", approved=True, turn_id=a["turn_id"])
            process(claim())
        assert c.get(base).json()["status"] == "succeeded"


def test_adapter(client, monkeypatch):
    offered = []

    judgments = []

    class Model(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["content-length"])))
            offered.append({t["function"]["name"] for t in body.get("tools", [])})
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            response = [
                ({"role": "assistant", "content": "pong"}, None),
                ({}, "stop"),
            ]
            fn = "write_file" if "write_file" in offered[-1] else "group_report"
            if "Write" in offered[-1]:
                fn = "Write"
            elif "WebSearch" in offered[-1]:
                fn = "WebSearch"
            if fn in offered[-1] and not any(
                m["role"] == "tool" for m in body["messages"]
            ):
                call = dict(
                    index=0,
                    id="call_1",
                    type="function",
                    function=dict(
                        name=fn,
                        arguments=json.dumps(
                            {"query": "Python"}
                            if fn == "WebSearch"
                            else {"file_path": "/work/answer.txt", "content": "native"}
                            if fn == "Write"
                            else {"filename": "answer.txt", "content": "done"}
                            if fn == "write_file"
                            else {"group": "region", "metric": "amount"}
                        ),
                    ),
                )
                response = [
                    ({"role": "assistant", "tool_calls": [call]}, None),
                    ({}, "tool_calls"),
                ]
            if "GenerateStructuredOutput" in offered[-1] or (
                "TeamAssign" in offered[-1]
                and not any(m["role"] == "tool" for m in body["messages"])
            ):
                if "TeamAssign" in offered[-1]:
                    name, args = "TeamAssign", dict(member="Member1", prompt="check")
                else:
                    name = "GenerateStructuredOutput"
                    schema = next(
                        t["function"]["parameters"]
                        for t in body["tools"]
                        if t["function"]["name"] == name
                    )
                    args = (
                        dict(report="完整报告")
                        if "report" in schema["properties"]
                        else dict(result=judgments.pop(0), message="缺少交付")
                    )
                call = dict(
                    index=0,
                    id="call_" + str(len(offered)),
                    type="function",
                    function=dict(name=name, arguments=json.dumps(args)),
                )
                response = [
                    ({"role": "assistant", "tool_calls": [call]}, None),
                    ({}, "tool_calls"),
                ]
            for delta, end in response:
                chunk = dict(
                    id="ab",
                    model="stub",
                    created=1,
                    object="chat.completion.chunk",
                    choices=[dict(index=0, delta=delta, finish_reason=end)],
                )
                self.wfile.write(("data: " + json.dumps(chunk) + "\n\n").encode())
            self.wfile.write(b"data: [DONE]\n\n")

    server = ThreadingHTTPServer(("127.0.0.1", 0), Model)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("MODEL_BASE_URL", f"http://127.0.0.1:{server.server_port}/v1")
    try:
        c = client
        sid = send(c, "sessions", agent_id="general")["session_id"]
        a = send(c, f"sessions/{sid}/turns", message="ping")
        process(claim())
        res = c.get("turns/" + a["turn_id"]).json()
        assert res["output"]["text"] == "pong", res
        assert "message.delta" in c.get("tasks/" + a["task_id"] + "/events").text
        assert "calculate" in offered[-1] and "save_markdown" not in offered[-1]
        agent = send(
            c,
            "config/agents",
            name="tool-agent",
            model="default",
            tools=["inspect", "report"],
            skills=["analysis"],
        )
        sid = send(c, "sessions", agent_id=agent["id"])["session_id"]
        fid = c.post(
            "files", files={"file": ("sample.csv", b"region,amount\nNorth,3\nNorth,5")}
        ).json()["file_id"]
        a = send(c, f"sessions/{sid}/turns", message="sum", file_ids=[fid])
        process(claim())
        result = c.get("tasks/" + a["task_id"] + "/result").json()
        assert result.get("result", {}).get("data", {}).get("total") == "8", result
        assert "group_report" in offered[-1] and "calculate" not in offered[-1]
        custom = send(
            c,
            "config/agents",
            name="文件处理",
            model="default",
            tools=["read_file", "write_file", "run_shell", "run_python"],
        )
        sid = send(c, "sessions", agent_id=custom["id"])["session_id"]
        source = c.post("files", files={"file": ("input.txt", b"hello")}).json()[
            "file_id"
        ]
        a = send(c, f"sessions/{sid}/turns", message="write", file_ids=[source])
        process(claim())
        result = c.get("tasks/" + a["task_id"] + "/result").json()
        assert result["status"] == "succeeded", result
        assert {
            "read_file",
            "list_files",
            "write_file",
            "run_python",
            "run_shell",
        } <= offered[-1]
        artifact = result["artifacts"][0]["artifact_id"]
        assert c.get(f"artifacts/{artifact}/download").content == b"done"
        assert "write_file" in c.get("tasks/" + a["task_id"] + "/events").text
        native = [
            "Read",
            "Write",
            "Edit",
            "TaskCreate",
            "TaskGet",
            "TaskList",
            "TaskUpdate",
        ]
        from packages.network import NETWORK

        assert not set(NETWORK).intersection(offered[0])
        cfg = send(
            c,
            "config/agents",
            name="native",
            model="default",
            tools=native + list(NETWORK),
        )
        sid = send(c, "sessions", agent_id=cfg["series"])["session_id"]
        a = send(c, f"sessions/{sid}/turns", message="write")
        process(claim())
        result = c.get("tasks/" + a["task_id"] + "/result").json()
        assert set(native + list(NETWORK)) <= offered[-1], offered[-1]
        assert result.get("artifacts"), result
        assert (
            c.get(
                result["artifacts"][0]["download_url"].removeprefix("/api/v1/")
            ).content
            == b"native"
        )
        cfg = send(
            c, "config/agents", name="搜索", model="default", tools=["WebSearch"]
        )
        sid = send(c, "sessions", agent_id=cfg["series"])["session_id"]
        a = send(c, f"sessions/{sid}/turns", message="search")
        source = dict(title="Example", url="https://example.org/", source="Google")
        with patch(
            "packages.network.request",
            return_value=json.dumps({"results": [source, source]}),
        ) as request:
            process(claim())
            request.assert_called_once_with(
                dict(tool="Search", category="general", query="Python", limit=5)
            )
        result = c.get("tasks/" + a["task_id"] + "/result").json()
        assert result["result"]["sources"] == [source]
        assert c.get("turns/" + a["turn_id"]).json()["output"]["sources"] == [source]
        for mode, verdicts, expected in [
            ("team", [], "pong"),
            ("goal", ["fail", "pass"], "完整报告"),
            ("goal", ["impossible"], None),
            ("goal", ["fail", "fail"], None),
        ]:
            judgments[:] = verdicts
            cfg = send(
                c,
                "config/agents",
                name=mode,
                mode=mode,
                model="default",
                members=["核对"],
                attempts=2,
            )
            sid = send(c, "sessions", agent_id=cfg["series"])["session_id"]
            a = send(c, f"sessions/{sid}/turns", message="report")
            process(claim())
            result = c.get("tasks/" + a["task_id"]).json()
            assert not judgments, result
            if expected:
                assert result.get("result", {}).get("summary") == expected, result
            else:
                assert result["status"] == "failed" and "缺少交付" in result["error"], (
                    result
                )
    finally:
        server.shutdown()
        server.server_close()


def test_tools(client):
    from packages.tools import functions

    catalog = client.get("catalog").json()
    assert len(catalog["tools"]) >= 12
    assert (
        client.post(
            "config/agents", json=dict(name="bad", model="default", tools=["unknown"])
        ).status_code
        == 422
    )
    assert (
        client.post(
            "config/agents",
            json=dict(name="bad", model="default", tool_options={"row_limit": 0}),
        ).status_code
        == 422
    )
    agent = send(
        client,
        "config/agents",
        name="办公",
        model="default",
        tools=catalog["tools"],
        tool_options={"timezone": "UTC", "row_limit": 1},
    )
    files = []
    data = (["city", "price"], [["A", "25"], ["B", "5"]])
    tools = {fn.__name__: fn for fn in functions(agent, data, files)}
    assert tools["calculate"]("0.1+0.2") == "0.3"
    assert "无效" in tools["calculate"]("2**50")
    assert "UTC" in tools["current_time"]()
    assert tools["date_offset"]("2024-02-28", 1) == "2024-02-29"
    assert tools["date_difference"]("2024-02-28", "2024-03-01") == "2"
    assert tools["convert_unit"](1, "km", "m") == "1000 m"
    assert json.loads(tools["text_stats"]("你好 Test"))["han"] == 2
    assert tools["json_query"]('{"items":[123]}', "items.0") == "123"
    assert len(json.loads(tools["sheet_rows"]())) == 1
    assert json.loads(tools["column_stats"]("price"))["mean"] == "15"
    tools["save_markdown"]("../report", "# title")
    assert "/" not in files[0][0] and files[0][1] == b"# title"
    assert not functions({"tools": []}, data, files)


def test_cancel(client):
    c = client
    sid = send(c, "sessions", agent_id="general")["session_id"]
    a = send(c, f"sessions/{sid}/turns", message="取消")
    base = "tasks/" + a["task_id"]
    job = claim()
    send(c, base + "/cancel")
    process(job)
    assert c.get(base).json()["runs"][0]["status"] == "cancelled"
    assert c.get("turns/" + a["turn_id"]).json()["status"] == "cancelled"
    assert c.post(base + "/retry").status_code == 409


def test_retry(client):
    c = client
    sid = send(c, "sessions", agent_id="general")["session_id"]
    a = send(c, f"sessions/{sid}/turns", message="需要重试")
    base = "tasks/" + a["task_id"]

    class Stub:
        async def execute(self, request):
            if self.fail:
                raise TimeoutError()
            yield "final", "已恢复"

    stub = Stub()
    stub.fail = True
    process(claim(), stub)
    assert c.get(base).json()["status"] == "failed"
    send(c, base + "/retry")
    stub.fail = False
    process(claim(), stub)
    assert c.get(base + "/result").json()["result"]["summary"] == "已恢复"
    assert len(c.get(base).json()["runs"]) == 2


def test_v13(client, monkeypatch):
    import hmac

    from packages.integrations import deliver_one

    c = client
    a = send(c, "config/agents", name="versioned", model="default")
    old = send(c, "sessions", agent_id=a["series"])
    b = send(
        c,
        "config/agents",
        series=a["series"],
        name="v2",
        model="default",
        published=False,
    )
    assert c.post("sessions", json={"agent_id": b["id"]}).status_code == 422
    send(c, "sessions", agent_id=b["id"], preview=True)
    new = send(c, "config/agents", series=a["series"], name="v2", model="default")
    assert new["version"] == 2
    with db() as s:
        assert get(s, old["session_id"]).data["_agent"]["name"] == "versioned"
    send(c, f"agents/{a['series']}/release?version_id={a['id']}")
    assert c.get("catalog").json()["agents"][-1]["name"] == "versioned"
    monkeypatch.setenv("LAB_ORIGINS", "https://example.test")
    monkeypatch.setenv(
        "LAB_CREDENTIALS",
        json.dumps(
            {
                "callback": {
                    "origin": "https://example.test",
                    "purpose": "webhook",
                    "token": "secret",
                }
            }
        ),
    )

    def connection(method):
        return send(
            c,
            "connectors",
            name="demo",
            kind="http",
            method=method,
            url="https://example.test/endpoint",
        )["connector_id"]

    read = connection("GET")
    write = connection("POST")
    send(c, f"connectors/{write}/access", enabled=True, grants=["request"])
    assert (
        c.post(
            "config/agents",
            json={"model": "default", "name": "x", "bindings": [write + "/request"]},
        ).status_code
        == 422
    )
    nodes = [
        dict(id=str(i), kind=k, x=10, y=10)
        for i, k in enumerate(["start", "parallel", "condition", "connector", "end"])
    ]
    nodes[1].update(
        branches=[dict(binding=read + "/request"), dict(mapping={"stock": 99})],
        output="sales",
    )
    nodes[2].update(field="sales.0.amount", op="gt", value="50")
    nodes[3].update(binding=write + "/request", mapping={"value": "{{sales.0.amount}}"})
    edges = [
        dict(source="0", target="1"),
        dict(source="1", target="2"),
        dict(source="2", target="3", branch="yes"),
        dict(source="2", target="4", branch="no"),
        dict(source="3", target="4"),
    ]
    flow = send(c, "config/workflows", name="周报", nodes=nodes, edges=edges)
    svc = send(c, "services", name="svc", agent_id=a["series"], workflow_id=flow["id"])
    app = send(
        c,
        "applications",
        name="CRM",
        services=[svc["service_id"]],
        url="https://example.test/hook",
        signer="callback",
    )
    aid = app["application_id"]
    headers = {"Authorization": "Bearer " + app["key"], "Idempotency-Key": "crm-1"}
    url = "services/" + svc["service_id"] + "/tasks"
    t = c.post(url, json={"message": "go"}, headers=headers)
    assert t.status_code == 202, t.text
    assert t.json() == c.post(url, json={"message": "go"}, headers=headers).json()
    assert c.post(url, json={"message": "changed"}, headers=headers).status_code == 409
    assert (
        c.post(
            "hooks/" + svc["service_id"], json={"message": "go"}, headers=headers
        ).status_code
        == 403
    )
    tid = t.json()["task_id"]
    with patch("packages.integrations.external", return_value={"amount": 71}) as ext:
        process(claim())
        assert ext.call_count == 1
        r = c.get("tasks/" + tid, headers=headers).json()
        assert r["status"] == "waiting_approval", r
        send(
            c,
            f"applications/{aid}/tasks/{tid}/approvals",
            turn_id=r["turn_id"],
            approved=True,
        )
        process(claim())
        assert ext.call_count == 2
    assert c.get("tasks/" + tid, headers=headers).json()["status"] == "succeeded"
    new_key = send(c, "applications/" + aid + "/rotate")["key"]
    assert c.get("tasks/" + tid, headers=headers).status_code == 401
    headers["Authorization"] = "Bearer " + new_key
    assert c.get("tasks/" + tid, headers=headers).status_code == 200
    assert c.get("platform", headers=headers).status_code == 401
    with patch("packages.integrations.httpx.stream", side_effect=TimeoutError):
        assert deliver_one()
    failed = next(d for d in c.get("platform").json()["deliveries"] if d["attempts"])
    assert failed["status"] == "pending"
    send(c, "deliveries/" + failed["delivery_id"] + "/replay")
    with patch("packages.integrations.httpx.stream") as outgoing:
        outgoing.return_value.__enter__.return_value.status_code = 200
        assert deliver_one()
        kw = outgoing.call_args.kwargs
        ts = kw["headers"]["X-Lab-Time"].encode()
        expected = hmac.digest(b"secret", ts + b"." + kw["content"], "sha256").hex()
        assert kw["headers"]["X-Lab-Signature"] == expected
        assert json.loads(kw["content"]) == failed["payload"]
        assert deliver_one()
        assert not deliver_one()
    assert len(c.get("platform").json()["deliveries"]) == 2
    send(c, f"connectors/{read}/access", enabled=False, grants=[])
    assert c.post("steps/test", json={"body": nodes[1], "scope": {}}).status_code == 422


def test_loop_and_subflow(client):
    nodes = [
        dict(id=str(i), kind=k, x=0, y=0)
        for i, k in enumerate(["start", "loop", "end"])
    ]
    nodes[1].update(field="input.rows", mapping={"number": "{{item.n}}"}, limit=2)
    flow = send(
        client,
        "config/workflows",
        name="清单",
        nodes=nodes,
        edges=[dict(source="0", target="1"), dict(source="1", target="2")],
    )
    step = dict(
        mapping={"rows": "{{input.rows}}"},
        id="sub",
        kind="subflow",
        ref=flow["id"],
        x=0,
        y=0,
    )
    scope = {"input": {"rows": [{"n": 1}, {"n": 2}]}}
    assert send(client, "steps/test", body=step, scope=scope) == [
        {"number": 1},
        {"number": 2},
    ]
    scope["input"]["rows"].append({"n": 3})
    assert (
        client.post("steps/test", json={"body": step, "scope": scope}).status_code
        == 422
    )


def test_store(client):
    c = client
    listing = send(
        c,
        "market",
        name="示例包",
        kind="plugins",
        notes="v1",
        manifest={"requires": "1.3", "tools": ["calculate"]},
    )
    url = "market/" + listing["listing_id"]
    assert c.post(url + "/install", json={"accepted": ["calculate"]}).status_code == 422
    send(c, url + "/review?approve=true")
    another = {"Authorization": "Bearer other"}
    assert (
        c.post(url + "/install", json={"accepted": []}, headers=another).status_code
        == 422
    )
    item = c.post(
        url + "/install", json={"accepted": ["calculate"]}, headers=another
    ).json()
    assert c.get("catalog", headers=another).json()["agents"][-1]["tools"] == [
        "calculate"
    ]
    assert c.post(
        "installs/" + item["install_id"] + "/remove", headers=another
    ).is_success
    assert len(c.get("catalog", headers=another).json()["agents"]) == 2


def test_local_mcp(client, monkeypatch):
    import socket
    import time

    import uvicorn
    from mcp.server.fastmcp import FastMCP
    from mcp.types import ToolAnnotations

    server = FastMCP("inventory", stateless_http=True, json_response=True)

    @server.tool(annotations=ToolAnnotations(readOnlyHint=True))
    def total(n: int) -> int:
        return 2 * n

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        origin = f"http://127.0.0.1:{sock.getsockname()[1]}"
        monkeypatch.setenv("LAB_ORIGINS", origin)
        listener = uvicorn.Server(
            uvicorn.Config(server.streamable_http_app(), log_level="error")
        )
        thread = threading.Thread(
            target=listener.run, kwargs={"sockets": [sock]}, daemon=True
        )
        thread.start()
        try:
            for _ in range(100):
                if listener.started:
                    break
                time.sleep(0.05)
            conn = send(
                client, "connectors", kind="mcp", url=origin + "/mcp", name="inventory"
            )
            assert conn["grants"] == ["total"]
            cid = conn["connector_id"]
            node = dict(
                id="step",
                kind="connector",
                x=0,
                y=0,
                binding=cid + "/total",
                mapping={"n": 4},
            )
            assert send(client, "steps/test", body=node, scope={}) == {"result": 8}
            send(client, f"connectors/{cid}/access", enabled=True, grants=[])
            assert (
                client.post("steps/test", json={"body": node, "scope": {}}).status_code
                == 422
            )
        finally:
            listener.should_exit = True
            thread.join(4)


def test_edit_preset(client):
    c = client
    before = c.get("catalog").json()
    data = dict(name="改名", model="default", source_agent="general")
    draft = send(c, "config/agents", **data, published=False)
    assert send(c, "config/agents", **data, published=False)["id"] == draft["id"]
    v = send(c, "config/agents", **data)
    new = send(c, "config/agents", name="改名2", model="default", series=v["series"])
    assert v["series"] == draft["series"] == new["series"]
    after = c.get("catalog").json()
    assert len(after["agents"]) == len(before["agents"])
    assert next(a for a in after["agents"] if a["id"] == "general")["name"] == "改名2"
    send(c, "sessions", agent_id="general")
    send(c, "sessions", agent_id=v["id"])


def test_network_fallback():
    from packages.network import network_functions

    empty = json.dumps({"results": [], "links": ["https://www.google.com/"]})
    news = json.dumps(
        {
            "results": [
                {"source": "Google", "title": "report", "url": "https://example.org/"}
            ],
            "engines": [],
        }
    )
    with patch("packages.network.search", side_effect=[empty, empty, news]) as call:
        assert network_functions({"tools": ["WebSearch"]})[0]("example") == empty
        assert call.call_count == 1
        sources = {}
        response = network_functions({"tools": ["WebSearch", "NewsSearch"]}, sources)[
            0
        ]("example")
        assert json.loads(response)["results"][0]["category"] == "news"
        assert sources["https://example.org/"]["source"] == "Google 新闻"


def test_external_modes(client, monkeypatch):
    import asyncio
    from unittest.mock import AsyncMock

    from a2a.types import AgentCard, StreamResponse

    class Peer:
        async def send_message(self, request):
            yield StreamResponse(
                message={"message_id": "reply", "parts": [{"text": "A2A OK"}]}
            )

        async def close(self):
            pass

    class Voice:
        def __init__(self):
            self.ready = asyncio.Event()

        async def send(self, data):
            if json.loads(data)["type"] == "response.create":
                self.ready.set()

        async def close(self):
            pass

        async def __aiter__(self):
            await self.ready.wait()
            for item in [
                dict(type="response.output_item.added", item={"id": "voice"}),
                dict(type="response.output_audio.delta", delta="AAAAAA=="),
                dict(type="response.output_audio_transcript.delta", delta="voice OK"),
                dict(type="response.done"),
            ]:
                yield json.dumps(item)
            await asyncio.Event().wait()

    c = client
    monkeypatch.setenv("LAB_A2A", json.dumps({"sample": "https://peer.example"}))
    monkeypatch.setenv("LAB_VOICE_MODEL", "gpt-realtime-2.1")
    monkeypatch.setenv("LAB_VOICE_KEY", "test")
    card = AgentCard(
        name="Peer",
        supported_interfaces=[
            {
                "url": "https://peer.example/api",
                "protocol_binding": "JSONRPC",
                "protocol_version": "1.0",
            }
        ],
    )
    with (
        patch(
            "a2a.client.A2ACardResolver.get_agent_card",
            new=AsyncMock(return_value=card),
        ),
        patch("a2a.client.ClientFactory.create", return_value=Peer()),
        patch("websockets.connect", new=AsyncMock(return_value=Voice())),
    ):
        for mode, expected in [("a2a", "A2A OK"), ("realtime", "voice OK")]:
            cfg = send(
                c,
                "config/agents",
                name=mode,
                mode=mode,
                model="default",
                remote="sample",
                timeout=6,
            )
            sid = send(c, "sessions", agent_id=cfg["series"])["session_id"]
            a = send(c, f"sessions/{sid}/turns", message="test")
            process(claim())
            result = c.get("tasks/" + a["task_id"]).json()
            assert result.get("result", {}).get("summary") == expected, result.get(
                "error"
            )
            if mode == "realtime":
                artifact = result["artifacts"][0]["artifact_id"]
                assert c.get(f"artifacts/{artifact}/download").content.startswith(
                    b"RIFF"
                )
