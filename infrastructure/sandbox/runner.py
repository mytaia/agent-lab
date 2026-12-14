"""Single-job server. Runs as PID 1 inside its own networkless Docker sandbox."""

import base64
import json
import os
import resource
import signal
import socket
import struct
import subprocess
import tempfile
import time
from pathlib import Path

SOCKET = "/ipc/runner.sock"
UID = 65534


def restrict():
    resource.setrlimit(resource.RLIMIT_FSIZE, (5_000_000, 5_000_000))
    resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    os.setgroups([])
    os.setgid(UID)
    os.setuid(UID)


def reap():
    # PID 1 adopts background children in this private PID namespace.
    for _ in range(20):
        for entry in Path("/proc").iterdir():
            if not entry.name.isdigit() or entry.name == "1":
                continue
            try:
                if entry.stat().st_uid == UID:
                    os.kill(int(entry.name), signal.SIGKILL)
            except ProcessLookupError:
                pass
            except FileNotFoundError:
                pass
        try:
            while os.waitpid(-1, os.WNOHANG)[0]:
                pass
        except ChildProcessError:
            return
        time.sleep(0.02)
    raise SystemExit(1)


def run(job):
    mode = job["mode"]
    code = job["code"]
    argv = {
        "python": ["/usr/local/bin/python", "-IB", "-c"],
        "shell": ["/bin/sh", "-c"],
    }[mode]
    if not code or len(code.encode()) > 64000:
        raise ValueError()
    with (
        tempfile.TemporaryDirectory(dir="/tmp") as name,
        tempfile.TemporaryFile() as log,
    ):
        work = Path(name)
        for filename, encoded in job["files"].items():
            if Path(filename).name != filename or filename in ("", ".", ".."):
                raise ValueError()
            p = work / filename
            p.write_bytes(base64.b64decode(encoded, validate=True))
            p.chmod(0o444)
        os.chown(work, UID, UID)
        try:
            proc = subprocess.run(
                argv + [code],
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                cwd=work,
                env={
                    "PATH": "/usr/local/bin:/usr/bin:/bin",
                    "HOME": name,
                    "TMPDIR": name,
                    "LANG": "C.UTF-8",
                },
                timeout=max(1, min(int(job["timeout"]), 30)),
                preexec_fn=restrict,
            )
        except subprocess.TimeoutExpired:
            return {"error": "执行超时，已终止"}
        finally:
            reap()
        log.seek(0)
        response = {
            "exit_code": proc.returncode,
            "output": log.read(16000).decode("utf-8", "replace"),
            "files": {},
        }
        if proc.returncode == 0 and job["export"]:
            for p in work.iterdir():
                if p.is_symlink() or not p.is_file() or p.stat().st_uid != UID:
                    continue
                if len(response["files"]) >= 5 or p.stat().st_size > 1_000_000:
                    continue
                response["files"][p.name] = base64.b64encode(p.read_bytes()).decode()
        return response


def main():
    if os.getpid() != 1:
        raise SystemExit("Requires dedicated PID namespace")
    os.chmod("/tmp", 0o711)
    Path(SOCKET).unlink(missing_ok=True)
    with socket.socket(socket.AF_UNIX) as server:
        server.bind(SOCKET)
        os.chmod(SOCKET, 0o600)
        os.chown(SOCKET, 10001, 10001)
        server.listen(4)
        while True:
            conn, _ = server.accept()
            with conn:
                conn.settimeout(5)
                if (
                    struct.unpack(
                        "3i", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
                    )[1]
                    != 10001
                ):
                    continue
                try:
                    with conn.makefile("rb") as fp:
                        req = json.loads(fp.readline(16_000_000))
                    result = run(req)
                except Exception:
                    result = {"error": "沙箱执行失败，请检查文件、命令或资源限制"}
                try:
                    conn.sendall(json.dumps(result).encode())
                except OSError:
                    pass


if __name__ == "__main__":
    main()
