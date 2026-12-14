from packages.analysis import Invalid


def validate(g):
    nodes = {n["id"]: n for n in g["nodes"]}
    if len(nodes) != len(g["nodes"]) or not 2 <= len(nodes) <= 40:
        raise Invalid("节点 ID 需唯一，数量为 2–40")
    starts = [k for k, n in nodes.items() if n["kind"] == "start"]
    if len(starts) != 1:
        raise Invalid("请设置一个开始节点")
    seen = set()
    edges = {k: {} for k in nodes}
    for e in g["edges"]:
        f, t = e["source"], e["target"]
        b = e.get("branch", "")
        if f not in nodes or t not in nodes or b in edges[f]:
            raise Invalid("连线无效或存在重复出口")
        edges[f][b] = t

    def visit(k, stack, cap):
        if k in stack:
            raise Invalid("流程不支持环路")
        n = nodes[k]
        kind = n["kind"]
        if kind not in (
            "start",
            "inspect",
            "input",
            "approval",
            "condition",
            "report",
            "agent",
            "connector",
            "transform",
            "parallel",
            "loop",
            "subflow",
            "end",
        ):
            raise Invalid("未知节点")
        if kind == "condition" and not n.get("value"):
            raise Invalid("条件请填写消息关键词")
        if kind == "report" and "inspect" not in cap:
            raise Invalid("生成报告之前请先检查表格")
        if (k, cap) in seen:
            return
        seen.add((k, cap))
        expected = (
            {"yes", "no"} if kind == "condition" else set() if kind == "end" else {""}
        )
        if "error" in edges[k] and kind in {
            "transform",
            "connector",
            "parallel",
            "loop",
            "subflow",
            "agent",
            "inspect",
            "report",
        }:
            expected.add("error")
        if set(edges[k]) != expected:
            raise Invalid("请连接每个出口，条件节点需分别连接是、否两条线")
        for label, dest in edges[k].items():
            visit(dest, stack | {k}, cap if label == "error" else cap | {kind})

    visit(starts[0], set(), frozenset())
    if len({i for i, _ in seen}) != len(nodes):
        raise Invalid("存在无法到达的节点")
    return starts[0], edges
