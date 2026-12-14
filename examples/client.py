"""Run from repository root after starting Docker Compose."""

import time
from pathlib import Path

import httpx
from dotenv import dotenv_values

api = httpx.Client(
    base_url="http://127.0.0.1:8000/api/v1/",
    headers={
        "Authorization": "Bearer " + dotenv_values(".env")["LAB_API_KEYS"].split(",")[0]
    },
    timeout=15,
)


def post(route, **kw):
    return api.post(route, **kw).raise_for_status().json()


def wait(tid):
    for _ in range(120):
        task = api.get(f"tasks/{tid}").raise_for_status().json()
        if task["status"] not in ("queued", "running"):
            return task
        time.sleep(0.5)
    raise TimeoutError(tid)


sid = post("sessions", json={"title": "销售分析 API 示例"})["session_id"]
f = post(
    "files", files={"file": ("sales.csv", Path("examples/sales.csv").read_bytes())}
)
url = f"sessions/{sid}/turns"
a = post(url, json={"message": "分析销售额", "file_ids": [f["file_id"]]})
tid = a["task_id"]
assert wait(tid)["status"] == "waiting_input"
print(api.get("turns/" + a["turn_id"]).json()["output"])
b = post(url, json={"message": "按地区分组，销售额求和", "task_id": tid})
assert wait(tid)["status"] == "succeeded"
print(api.get("turns/" + b["turn_id"]).json()["output"]["text"])
result = api.get("tasks/" + tid + "/result").raise_for_status().json()["result"]
assert result["data"]["total"] == "350"
out = Path("output") / tid
out.mkdir(parents=True, exist_ok=True)
for item in result["artifacts"]:
    (out / item["name"]).write_bytes(
        api.get("artifacts/" + item["artifact_id"] + "/download")
        .raise_for_status()
        .content
    )
print(out)
