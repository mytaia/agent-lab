import csv
import html
import io
import re
import zipfile
from collections import defaultdict
from decimal import Decimal, InvalidOperation

from openpyxl import Workbook, load_workbook


class Invalid(ValueError):
    pass


def read(raw, name):
    if name.lower().endswith(".csv"):
        records = csv.reader(io.StringIO(raw.decode("utf-8-sig")))
    elif name.lower().endswith(".xlsx"):
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            if (
                sum(i.file_size for i in z.infolist()) > 32_000_000
                or len(z.filelist) > 500
            ):
                raise Invalid("解压后文件过大")
        book = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
        records = book.active.iter_rows(values_only=True)
    else:
        raise Invalid("仅支持 .csv 和 .xlsx")
    output = []
    for row in records:
        if len(row) > 100 or len(output) > 20000:
            raise Invalid("最多 100 列、20000 行数据")
        values = [str(x).strip() if x is not None else "" for x in row]
        if any(len(x) > 2048 for x in values):
            raise Invalid("单元格过长")
        if any(values):
            output.append(values)
    if len(output) < 2:
        raise Invalid("需要表头及数据")
    h = output[0]
    if len(h) != len(set(h)) or not all(h) or any(len(k) > 80 for k in h):
        raise Invalid("列名须唯一、非空且不超过 80 字")
    if any(len(row) != len(h) for row in output):
        raise Invalid("列数不一致")
    return h, output[1:]


def numeric(x):
    if not re.fullmatch(r"[+-]?\d{1,18}(?:\.\d{1,8})?", x):
        return None
    try:
        return Decimal(x)
    except InvalidOperation:
        return None


def inspect(data):
    h, rows = data
    nums = [
        k for i, k in enumerate(h) if any(numeric(row[i]) is not None for row in rows)
    ]
    if not nums:
        raise Invalid("未找到可求和的数字列")
    return dict(columns=h, numeric=nums, count=len(rows), group=h[0], metric=nums[-1])


def confirm(info, message, selection):
    if selection:
        group, metric = selection.get("group"), selection.get("metric")
    elif message.strip() in ("确认", "确认生成", "继续", "同意"):
        return info
    else:
        match = re.fullmatch(r"按(.+?)分组[，, ]+(.+?)求和", message.strip())
        if not match:
            raise Invalid("请发送“确认”或“按地区分组，销售额求和”")
        group, metric = match.groups()
    if group not in info["columns"] or metric not in info["numeric"]:
        raise Invalid("请选择有效的分组列与数值列")
    return {**info, "group": group, "metric": metric}


def report(data, info):
    h, rows = data
    a, b = info["group"], info["metric"]
    groups = defaultdict(Decimal)
    skipped = 0
    i, j = h.index(a), h.index(b)
    for row in rows:
        val = numeric(row[j])
        if not row[i] or val is None:
            skipped += 1
        else:
            groups[row[i]] += val
    if not groups:
        raise Invalid("没有有效记录")
    total = sum(groups.values())
    title = f"按{a}分组 · {b}合计 {total:f}，共 {len(groups)} 组，跳过 {skipped} 行"
    wb = Workbook()
    ws = wb.active
    ws.title = "分组汇总"

    def literal(n, value):
        cell = ws.cell(n, 1, value)
        cell.data_type = "s"

    literal(1, a)
    ws.cell(1, 2, b + "合计").data_type = "s"
    ws.column_dimensions["A"].width = 36
    ws.column_dimensions["B"].width = 28
    ws.freeze_panes = "A2"
    esc = html.escape
    body = f'<!doctype html><meta charset="UTF-8"><title>分析报告</title><style>body{{font:16px system-ui;max-width:900px;margin:6% auto;color:#172e51}}table{{width:100%;text-align:left;border-collapse:collapse}}td,th{{padding:12px;border-bottom:1px solid #ddd}}div{{background:#0f6cbd;height:10px;border-radius:5px}}</style><h1>数据分析报告</h1><p>{esc(title)}</p><table><tr><th>{esc(a)}</th><th>{esc(b)}合计</th><th style="width:40%">绝对值对比</th></tr>'
    scale = max(map(abs, groups.values())) or 1
    for n, (k, v) in enumerate(sorted(groups.items(), key=lambda p: -p[1]), 2):
        literal(n, k)
        ws.cell(n, 2, float(v))
        body += f'<tr><td>{esc(k)}</td><td>{v:f}</td><td><div style="width:{abs(v) * 100 / scale:.2f}%"></div></td></tr>'
    buf = io.BytesIO()
    wb.save(buf)
    return dict(summary=title, total=str(total), groups=len(groups), skipped=skipped), [
        ("分析报告.html", (body + "</table>").encode()),
        ("分组汇总.xlsx", buf.getvalue()),
    ]
