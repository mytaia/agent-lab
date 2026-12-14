"""Pipe into docker compose exec -T worker python - to check the isolated runtime."""

import json

from packages.workspace import file_functions

outputs = []
agent = {
    "tools": ["read_file", "write_file", "run_python", "run_shell"],
    "tool_options": {"timeout": 2},
}


def bound(a, source, files):
    return {fn.__name__: fn for fn in file_functions(a, source, files)}


tools = bound(agent, {"input.txt": b"Alpha\nBeta\n"}, outputs)
assert tools["read_file"]("input.txt", 6, 4) == "Beta"
tools["write_file"]("../invalid.txt", "blocked")
tools["write_file"]("input.txt", "blocked")
assert outputs == []
tools["write_file"]("note.txt", "test")
shell = json.loads(
    tools["run_shell"]("wc -l < input.txt; tr a-z A-Z < note.txt > uppercase.txt")
)
assert shell["exit_code"] == 0 and shell["output"].strip() == "2", shell
assert tools["read_file"]("uppercase.txt") == "TEST"
check = json.loads(
    tools["run_python"]("""
import os
assert os.getuid()!=0
assert not os.path.exists('/workspace')
assert not os.path.exists('/var/run/docker.sock')
assert not os.getenv('MODEL_API_KEY')
assert os.listdir('/sys/class/net')==['lo']
print(open('uppercase.txt').read())
open('result.txt','w').write('success')
""")
)
assert (
    check["output"].strip() == "TEST" and tools["read_file"]("result.txt") == "success"
), check
assert "超时" in tools["run_python"]("import time; time.sleep(4)")
isolated = bound({"tools": ["run_shell"]}, {"input.txt": b"no"}, [])
assert json.loads(isolated["run_shell"]("ls -A"))["output"] == ""
assert not json.loads(isolated["run_shell"]("echo x > ignored.txt"))["downloads"]
print("PASS isolated command runtime, files, timeout, task isolation and permissions")
