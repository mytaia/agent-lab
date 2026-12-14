"""Local, opt-in capabilities. File tools only receive the current task's data."""

import ast
import json
import operator
import re
from datetime import date, datetime, timedelta
from decimal import Decimal, DecimalException, localcontext
from zoneinfo import ZoneInfo

from packages.analysis import numeric
from packages.network import NETWORK, network_functions

ZONES = [
    "Asia/Shanghai",
    "Asia/Tokyo",
    "Asia/Singapore",
    "Europe/London",
    "America/New_York",
    "America/Los_Angeles",
    "UTC",
]
COMMON = [
    "calculate",
    "current_time",
    "date_offset",
    "date_difference",
    "convert_unit",
    "text_stats",
    "json_query",
]
NATIVE = {
    "TaskCreate": ("创建计划项", "将本轮工作拆解为多个步骤。", "任务规划"),
    "TaskList": ("查看计划", "列出本轮计划与进度。", "任务规划"),
    "TaskGet": ("查询计划项", "按编号查询本轮步骤的详情。", "任务规划"),
    "TaskUpdate": ("更新计划项", "记录本轮计划的状态和依赖。", "任务规划"),
    "Read": ("读取任务文本", "按行读取本任务的 UTF-8 文本。", "文件处理"),
    "Write": ("生成文本文件", "在 /work 下生成可下载文件，不覆盖原件。", "文件处理"),
    "Edit": (
        "编辑文本文件",
        "替换本轮生成的文本，配合 Read 和 Write 使用。",
        "文件处理",
    ),
}
CATALOG = {
    **NATIVE,
    **NETWORK,
    "read_file": (
        "读取文件",
        "列出本任务文件，读取 UTF-8 文本。允许沙箱读取本任务上传的文件。",
        "工作区",
    ),
    "write_file": (
        "写入文件",
        "生成可下载的文本文件，并保留沙箱输出，不覆盖输入文件。",
        "工作区",
    ),
    "run_shell": ("执行 Shell", "使用断网 Linux 沙箱的 /bin/sh 执行命令。", "沙箱"),
    "run_python": ("执行 Python", "在独立沙箱中运行 Python 3.12 标准库代码。", "沙箱"),
    "calculate": ("计算器", "精确计算四则运算、括号和余数。", "日常"),
    "current_time": ("当前时间", "查询指定时区的日期、星期和时间。", "日常"),
    "date_offset": ("日期推算", "按自然日计算之前或之后的日期。", "日常"),
    "date_difference": ("日期间隔", "计算两个日期相差的天数。", "日常"),
    "convert_unit": ("单位换算", "换算长度、质量、时间、容量和温度。", "日常"),
    "text_stats": ("文本统计", "统计行数、字符数、汉字和英文单词。", "文本"),
    "json_query": ("JSON 查询", "格式化 JSON 或按路径提取字段。", "文本"),
    "inspect": ("表格结构", "读取本任务表格的列名、行数和数值列。", "表格"),
    "sheet_rows": ("表格检索", "按关键词筛选行并将匹配内容提供给模型。", "表格"),
    "column_stats": (
        "数值统计",
        "计算指定列的有效条数、最小值、最大值、合计和平均值。",
        "表格",
    ),
    "report": ("分组报告", "按列汇总并生成 HTML 和 Excel 文件。", "交付"),
    "save_markdown": (
        "导出 Markdown",
        "将生成的内容保存为本任务可下载的 .md 文件。",
        "交付",
    ),
    "mcp": ("外部 MCP", "连接管理员配置的服务，仅使用声明为只读的工具。", "外部"),
}


def calculate(expression: str) -> str:
    """Calculate decimal arithmetic with +, -, *, /, % (remainder), and parentheses."""
    ops = {
        ast.Add: operator.add,
        ast.Sub: operator.sub,
        ast.Mult: operator.mul,
        ast.Div: operator.truediv,
        ast.Mod: operator.mod,
    }

    def visit(node):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return Decimal(ast.get_source_segment(expression, node))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            return (
                -visit(node.operand)
                if isinstance(node.op, ast.USub)
                else visit(node.operand)
            )
        if isinstance(node, ast.BinOp) and type(node.op) in ops:
            return ops[type(node.op)](visit(node.left), visit(node.right))
        raise ValueError

    try:
        expression = expression.strip()
        if not re.fullmatch(r"[0-9.+*/%() -]{1,256}", expression):
            raise ValueError
        with localcontext() as ctx:
            ctx.prec = 38
            return str(visit(ast.parse(expression, mode="eval").body))
    except (ValueError, SyntaxError, DecimalException):
        return "无效表达式，请检查运算符、括号和除数。"


def date_offset(start: str, days: int) -> str:
    """Add signed calendar days to an ISO date (YYYY-MM-DD)."""
    try:
        return (date.fromisoformat(start) + timedelta(days=days)).isoformat()
    except (ValueError, OverflowError):
        return "日期或天数无效"


def date_difference(start: str, end: str) -> str:
    """Return end minus start in calendar days. Both dates must be YYYY-MM-DD."""
    try:
        return str((date.fromisoformat(end) - date.fromisoformat(start)).days)
    except ValueError:
        return "日期无效，请用 YYYY-MM-DD"


def text_stats(text: str) -> str:
    """Count characters including whitespace, lines, Chinese characters and English words."""
    return json.dumps(
        dict(
            characters=len(text),
            lines=len(text.splitlines()),
            han=len(re.findall(r"[一-鿿]", text)),
            words=len(re.findall(r"[A-Za-z]+", text)),
        )
    )


def json_query(document: str, path: str = "") -> str:
    """Format JSON or select a dotted path, e.g. items.0.price. Empty path returns all."""
    try:
        if len(document) > 50000 or len(path) > 256:
            raise ValueError
        item = json.loads(document)
        for key in path.split(".") if path else []:
            item = item[int(key)] if isinstance(item, list) else item[key]
        return json.dumps(item, ensure_ascii=False, indent=2, allow_nan=False)[:8000]
    except (LookupError, ValueError, TypeError, RecursionError):
        return "JSON 格式、长度或路径无效"


def convert_unit(value: float, source: str, target: str) -> str:
    """Convert between units in the same group: mm cm m km in ft mi; g kg lb; s min h day; ml l; C F."""
    groups = [
        dict(mm=0.001, cm=0.01, m=1, km=1000, ft=0.3048, mi=1609.344, **{"in": 0.0254}),
        dict(g=1, kg=1000, lb=453.59237),
        dict(s=1, min=60, h=3600, day=86400),
        dict(ml=1, l=1000),
    ]
    for group in groups:
        if source in group and target in group:
            return f"{value * group[source] / group[target]:.12g} {target}"
    if {source, target} == {"C", "F"}:
        result = value * 1.8 + 32 if source == "C" else (value - 32) / 1.8
        return f"{result:.12g} {target}"
    return "不支持的单位组合"


def functions(agent, data=None, files=None, sources=None):
    options = agent.get("tool_options", {})

    def current_time() -> str:
        """Return current date, weekday and time in the configured time zone."""
        zone = options.get("timezone", "Asia/Shanghai")
        now = datetime.now(ZoneInfo(zone))
        return f"{now.isoformat(timespec='seconds')} 星期{'一二三四五六日'[now.weekday()]} {zone}"

    def sheet_rows(keyword: str = "") -> str:
        """Read rows of this task's spreadsheet, optionally matching a literal keyword in any column."""
        header, rows = data
        selected = []
        for row in rows:
            if not keyword or any(
                keyword.casefold() in cell.casefold() for cell in row
            ):
                selected.append(dict(zip(header, row)))
                if len(selected) >= options.get("row_limit", 10):
                    break
        return json.dumps(selected, ensure_ascii=False)[:12000]

    def column_stats(column: str) -> str:
        """Compute min, max, sum, mean and valid count of one numeric column in the current spreadsheet."""
        header, rows = data
        if column not in header:
            return "列名不存在"
        index = header.index(column)
        vals = [v for row in rows if (v := numeric(row[index])) is not None]
        if not vals:
            return "没有有效数值"
        total = sum(vals)
        return json.dumps(
            dict(
                count=len(vals),
                skipped=len(rows) - len(vals),
                min=min(vals),
                max=max(vals),
                sum=total,
                mean=total / len(vals),
            ),
            default=str,
        )

    def save_markdown(title: str, content: str) -> str:
        """Prepare one Markdown download in this task. Supply the full document text and a short title."""
        if not content.strip() or len(content) > 100000:
            return "文件为空或超过 10 万字符"
        if sum(name.endswith(".md") for name, _ in files) >= 3:
            return "每步最多生成三份 Markdown 文件"
        name = (re.sub(r"[^\w -]", "_", title.strip())[:60] or "工作成果") + ".md"
        files.append((name, content.encode()))
        return "已准备下载文件 " + name

    available = [
        calculate,
        current_time,
        date_offset,
        date_difference,
        text_stats,
        json_query,
        convert_unit,
    ]
    if data:
        available.extend([sheet_rows, column_stats])
    if files is not None:
        available.append(save_markdown)
    return [
        fn for fn in available if fn.__name__ in agent["tools"]
    ] + network_functions(agent, sources)
