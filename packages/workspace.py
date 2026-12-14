"""Virtual task files and a client for the isolated, offline command runner."""

import base64
import json
import re
import socket
from pathlib import Path

TEXT = {
    ".txt",
    ".md",
    ".json",
    ".csv",
    ".tsv",
    ".log",
    ".xml",
    ".yaml",
    ".yml",
    ".py",
    ".sh",
    ".sql",
    ".html",
    ".js",
    ".css",
}
EXPORT = TEXT | {".wav", ".xlsx", ".pdf", ".png", ".jpg", ".zip"}


def allowed(name):
    return (
        0 < len(name.encode()) <= 200
        and not name.startswith(".")
        and not re.search(r'[<>:"/\\|?*\x00-\x1f]', name)
        and Path(name).suffix.lower() in EXPORT
    )


def invoke(job):
    with socket.socket(socket.AF_UNIX) as conn:
        conn.settimeout(job["timeout"] + 8)
        conn.connect("/ipc/runner.sock")
        conn.sendall(json.dumps(job).encode() + b"\n")
        with conn.makefile("rb") as fp:
            return json.loads(fp.read(8_000_000))


def file_functions(agent, inputs, outputs):
    enabled = agent["tools"]

    def snapshot():
        return {**(inputs if "read_file" in enabled else {}), **dict(outputs)}

    def list_files() -> str:
        """List this task's readable files and sizes in bytes."""
        return json.dumps(
            {name: len(data) for name, data in snapshot().items()}, ensure_ascii=False
        )

    def read_file(filename: str, offset: int = 0, length: int = 4000) -> str:
        """Read a UTF-8 task file by exact name. Offset and length count characters, at most 12000 per call."""
        data = snapshot().get(filename)
        if data is None:
            return "文件不存在，请先 list_files"
        if Path(filename).suffix.lower() not in TEXT:
            return "二进制文件，请使用对应格式工具"
        try:
            return data.decode("utf-8-sig")[
                max(offset, 0) : max(offset, 0) + min(max(length, 1), 12000)
            ]
        except UnicodeDecodeError:
            return "仅支持 UTF-8 文本"

    def store(name, data):
        if (
            not allowed(name)
            or name in inputs
            or len(data) > 1_000_000
            or len(outputs) >= 10
        ):
            return False
        outputs[:] = [pair for pair in outputs if pair[0] != name]
        outputs.append((name, data))
        return True

    def write_file(filename: str, content: str) -> str:
        """Create or replace a UTF-8 task download. Use a simple filename such as result.txt, result.csv, notes.md or output.json. Cannot overwrite inputs."""
        if Path(filename).suffix.lower() in TEXT and store(filename, content.encode()):
            return "已生成 " + filename
        return "请使用新的文本文件名，无路径，单文件不超过 1 MB"

    def execute(mode, code):
        files = snapshot()
        if sum(map(len, files.values())) > 10_000_000:
            return "工作文件合计超过 10 MB"
        job = dict(
            mode=mode,
            code=code,
            timeout=agent.get("tool_options", {}).get("timeout", 10),
            export="write_file" in enabled,
            files={
                k: base64.b64encode(v).decode() for k, v in files.items() if allowed(k)
            },
        )
        try:
            result = invoke(job)
        except (OSError, ValueError):
            return "独立沙箱不可用或已超时，未在本机执行"
        if "error" in result:
            return result["error"]
        saved = []
        if job["export"]:
            for name, encoded in result["files"].items():
                if store(name, base64.b64decode(encoded, validate=True)):
                    saved.append(name)
        return json.dumps(
            dict(
                exit_code=result["exit_code"], output=result["output"], downloads=saved
            ),
            ensure_ascii=False,
        )

    def run_shell(command: str) -> str:
        """Run a POSIX /bin/sh command in a fresh offline Linux sandbox. Use relative filenames. Only allowlisted downloads persist if file writing is enabled."""
        return execute("shell", command)

    def run_python(code: str) -> str:
        """Run Python 3.12 standard library code offline in a fresh sandbox. Print results, save downloads in the current directory with new names if writing is enabled."""
        return execute("python", code)

    candidates = [write_file, run_shell, run_python]
    return ([list_files, read_file] if "read_file" in enabled else []) + [
        fn for fn in candidates if fn.__name__ in enabled
    ]
