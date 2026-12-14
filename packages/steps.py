import json
import operator
import re
from concurrent.futures import ThreadPoolExecutor

from packages.analysis import Invalid
from packages.graph import validate
from packages.integrations import call, resolve

COMPUTE = {"transform", "parallel", "loop", "connector", "subflow"}


def lookup(scope, key):
    value = scope
    try:
        for part in key.split("."):
            value = value[int(part)] if isinstance(value, list) else value[part]
        return value
    except (KeyError, TypeError, IndexError, ValueError):
        raise Invalid("找不到变量 " + key)


def render(value, scope):
    if isinstance(value, list):
        return [render(x, scope) for x in value]
    if isinstance(value, dict):
        return {k: render(v, scope) for k, v in value.items()}
    if not isinstance(value, str):
        return value
    pat = r"\{\{([\w.-]+)\}\}"
    found = re.fullmatch(pat, value)
    if found:
        return lookup(scope, found[1])
    return re.sub(pat, lambda m: display(lookup(scope, m[1])), value)


def display(v):
    return v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)


def condition(node, scope):
    if not node.get("field"):
        return node["value"] in scope["message"]
    left = lookup(scope, node["field"])
    right = render(node["value"], scope)
    op = node.get("op", "contains")
    if op == "contains":
        return str(right) in str(left)
    if op == "eq":
        return str(left) == str(right)
    try:
        return {
            "gt": operator.gt,
            "gte": operator.ge,
            "lt": operator.lt,
            "lte": operator.le,
        }[op](float(left), float(right))
    except (KeyError, ValueError, TypeError):
        raise Invalid("条件比较需要数字")


def check_steps(s, owner, nodes, flows):
    for n in nodes:
        kind = n["kind"]
        if kind == "subflow":
            sub = next((f for f in flows if f["id"] == n.get("ref")), None)
            if not sub or any(
                x["kind"]
                not in {
                    "start",
                    "end",
                    "condition",
                    "parallel",
                    "transform",
                    "loop",
                    "connector",
                }
                for x in sub["nodes"]
            ):
                raise Invalid("请选择已发布的只读数据处理子流程")
            check_steps(s, owner, sub["nodes"], [])
            for x in sub["nodes"]:
                if x.get("binding") and resolve(s, owner, x["binding"])[1]["write"]:
                    raise Invalid("子流程不允许写操作")
        if kind == "parallel" and not 2 <= len(n.get("branches", [])) <= 6:
            raise Invalid("并行节点需要 2–6 个分支")
        if kind == "connector" and not n.get("binding"):
            raise Invalid("请选择连接器工具")
        for b in [n] if kind in ("loop", "connector") else n.get("branches", []):
            if (
                b.get("binding")
                and resolve(s, owner, b["binding"])[1]["write"]
                and kind != "connector"
            ):
                raise Invalid("写操作只能使用独立连接器节点")


def compute(owner, node, scope, flows=(), key=None):
    kind = node["kind"]

    def single(n, context):
        args = render(n.get("mapping", {}), context)
        if not n.get("binding"):
            return args
        if not isinstance(args, dict):
            raise Invalid("工具输入应为 JSON 对象")
        return call(owner, n["binding"], args, node.get("timeout", 10), key)

    if kind == "parallel":
        branches = node["branches"]
        with ThreadPoolExecutor(max_workers=6) as pool:
            result = list(pool.map(lambda b: single(b, scope), branches))
    elif kind == "loop":
        data = lookup(scope, node["field"])
        if not isinstance(data, list) or len(data) > node["limit"]:
            raise Invalid("循环输入需要数组，且不能超过限制")
        result = [
            single(node, {**scope, "item": x, "index": i}) for i, x in enumerate(data)
        ]
    elif kind == "subflow":
        sub = next((f for f in flows if f["id"] == node["ref"]), None)
        if not sub:
            raise Invalid("找不到子流程版本")
        k, edges = validate(sub)
        local = {**scope, "input": render(node.get("mapping", {}), scope)}
        while True:
            n = next(x for x in sub["nodes"] if x["id"] == k)
            branch = ""
            if n["kind"] == "end":
                result = render(n.get("value") or "{{last}}", local)
                break
            if n["kind"] == "condition":
                branch = "yes" if condition(n, local) else "no"
            elif n["kind"] != "start":
                local["last"] = local[n.get("output") or k] = compute(owner, n, local)
            k = edges[k][branch]
    else:
        result = single(node, scope)
    if len(display(result)) > 256000:
        raise Invalid("节点输出过大")
    return result
