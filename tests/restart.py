"""Manual integration check on local Compose. Restarts API + Worker only."""

import subprocess
import time
from pathlib import Path

import httpx
from dotenv import dotenv_values

client = httpx.Client(
    base_url="http://127.0.0.1:8000/api/v1/",
    headers={
        "Authorization": "Bearer " + dotenv_values(".env")["LAB_API_KEYS"].split(",")[0]
    },
    trust_env=False,
)


def create(route, **kw):
    return client.post(route, **kw).raise_for_status().json()


sid = create("sessions", json={"title": "跨服务重启验证"})["session_id"]
file = create(
    "files", files={"file": ("sample.csv", Path("examples/sales.csv").read_bytes())}
)
url = "sessions/" + sid + "/turns"
a = create(url, json={"message": "分析示例表格", "file_ids": [file["file_id"]]})
tid = a["task_id"]


def wait_for(status):
    for i in range(90):
        try:
            r = client.get("tasks/" + tid)
            if r.is_success and r.json()["status"] == status:
                return r.json()
        except httpx.HTTPError:
            pass
        time.sleep(1)
    raise RuntimeError(status)


wait_for("waiting_input")
subprocess.run(
    [
        "docker",
        "compose",
        "-f",
        "compose.yaml",
        "-f",
        "compose.dev.yaml",
        "restart",
        "api",
        "worker",
    ],
    check=True,
)
wait_for("waiting_input")
create(
    url,
    json={
        "message": "确认",
        "selection": {"group": "地区", "metric": "销售额"},
        "task_id": tid,
    },
)
r = wait_for("succeeded")
assert len(r["runs"]) == 2 and r["result"]["data"]["total"] == "350"
assert client.get("turns/" + a["turn_id"]).json()["status"] == "completed"
print("PASS restart", tid)
