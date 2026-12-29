"""Bounded Office interchange. Imported files stay intact; exports are new files."""

import ast
from functools import lru_cache
import io
import math
import operator
from pathlib import Path
import re
import uuid

from .local_tool_runtime import workspace_path
from .office_charts import CHART_FIELD, chart_scene, parse_chart
from .office_chart_excel import add_excel_chart
from .office_import import import_file, export_word
from .office_values import numeric

FORMATS = {"document": ".docx", "spreadsheet": ".xlsx", "presentation": ".pptx"}
OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}
CELL = re.compile(r"([A-Z]{1,2})([1-9][0-9]{0,3})\Z")
CELL_TOKEN = re.compile(r"(?<![A-Z0-9.])[A-Z]{1,2}[1-9][0-9]{0,3}(?![A-Z0-9.])")


@lru_cache(maxsize=256)
def _formula_tree(template):
    """Share the bounded syntax of filled-down formulas, never their cell values."""
    tree = ast.parse(template, mode="eval")
    if sum(1 for _ in ast.walk(tree)) > 120:
        raise ValueError
    return tree.body


def col_num(name):
    value = 0
    for c in name:
        value = value * 26 + ord(c) - 64
    return value


def col_name(number):
    out = ""
    while number:
        number, rem = divmod(number - 1, 26)
        out = chr(65 + rem) + out
    return out


def calculated(fields):
    cache = {}
    budget = [80000]

    def value(key, visiting):
        if key in cache:
            return cache[key]
        raw = fields.get(key, "")
        if not raw.startswith("="):
            return raw
        if key in visiting or len(visiting) >= 40 or len(raw) > 512:
            raise ValueError
        prefix = key.rpartition(".")[0]
        prefix = prefix + "." if prefix else ""

        def referenced(ref):
            budget[0] -= 1
            if budget[0] < 0:
                raise ValueError
            return value(prefix + ref, visiting | {key})

        def aggregate(match):
            start, end = CELL.fullmatch(match[2]), CELL.fullmatch(match[3])
            left, right = col_num(start[1]), col_num(end[1])
            top, bottom = int(start[2]), int(end[2])
            if (
                left > right
                or top > bottom
                or (right - left + 1) * (bottom - top + 1) > 5000
            ):
                raise ValueError
            values = []
            for row in range(top, bottom + 1):
                for col in range(left, right + 1):
                    cell_value = referenced(col_name(col) + str(row))
                    if cell_value == "#ERROR!":
                        raise ValueError
                    number = numeric(cell_value)
                    if number is not None:
                        values.append(number)
            fn = {
                "SUM": sum,
                "MIN": min,
                "MAX": max,
                "AVERAGE": lambda a: sum(a) / len(a),
                "COUNT": len,
            }[match[1]]
            if not values and match[1] == "AVERAGE":
                raise ValueError
            return str(fn(values) if values else 0)

        expression = re.sub(
            r"(SUM|AVERAGE|MIN|MAX|COUNT)\(([A-Z]{1,2}[1-9]\d{0,3}):([A-Z]{1,2}[1-9]\d{0,3})\)",
            aggregate,
            raw[1:].strip().upper(),
        )
        if not re.fullmatch(r"[A-Z0-9.+*/() \t-]+", expression):
            raise ValueError
        references = {}

        def placeholder(match):
            token = f"_{len(references)}"
            references[token] = match[0]
            return token

        # The original grammar excludes underscores. A placeholder cannot alias
        # a literal input, and exponents such as 1E3 stay part of the number.
        tree = _formula_tree(CELL_TOKEN.sub(placeholder, expression))

        def evaluate(node):
            if isinstance(node, ast.Constant) and type(node.value) in (int, float):
                return float(node.value)
            if isinstance(node, ast.Name) and node.id in references:
                return float(referenced(references[node.id]) or 0)
            if isinstance(node, ast.BinOp) and type(node.op) in OPS:
                return OPS[type(node.op)](evaluate(node.left), evaluate(node.right))
            if isinstance(node, ast.UnaryOp) and isinstance(
                node.op, (ast.UAdd, ast.USub)
            ):
                return evaluate(node.operand) * (
                    -1 if isinstance(node.op, ast.USub) else 1
                )
            raise ValueError

        result = evaluate(tree)
        if not math.isfinite(result):
            raise ValueError
        cache[key] = format(result, ".15g")
        return cache[key]

    for key, raw in fields.items():
        if CELL.fullmatch(key.rsplit(".", 1)[-1]) and raw.startswith("="):
            try:
                value(key, set())
            except (
                ValueError,
                SyntaxError,
                ZeroDivisionError,
                OverflowError,
                RecursionError,
            ):
                cache[key] = "#ERROR!"
    return cache


def indices(fields, prefix):
    return sorted(
        {
            int(m[1])
            for key in fields
            if (m := re.fullmatch(prefix + r"([1-9]\d*)(?:\..+)?", key))
        }
    )


def export_file(workspace, d):
    f, kind = d["fields"], d["kind"]
    out = io.BytesIO()
    if kind == "document":
        book = export_word(f, indices(f, "P"))
    elif kind == "presentation":
        from .office_powerpoint import build_presentation
        book = build_presentation(f)
    else:
        import openpyxl

        book = openpyxl.Workbook()
        sheets = {}
        for i in sorted(set(indices(f, "T")) | {1}):
            sheet = book.active if i == 1 else book.create_sheet()
            sheet.title = f.get(f"T{i}.name") or f"Sheet{i}"
            sheets[i] = sheet
        formulas = calculated(f)
        charts = {}
        for key, raw in f.items():
            match = CHART_FIELD.fullmatch(key)
            if match:
                charts[int(match[1])] = chart_scene(key, parse_chart(raw), f, formulas)
        for key, raw in f.items():
            sheet_id, _, ref = key.rpartition(".")
            if not CELL.fullmatch(ref):
                continue
            cell = sheets[int(sheet_id[1:]) if sheet_id else 1][ref]
            if raw.startswith("=") and formulas.get(key) != "#ERROR!":
                cell.value = raw
            elif (number := numeric(raw)) is not None:
                cell.value = number
            else:
                cell.value = raw
                cell.data_type = "s"
        for sheet_id, scene in charts.items():
            add_excel_chart(book, sheets[sheet_id], scene)
    book.save(out)
    stem = re.sub(r"[^\w -]+", "_", f["title"]).strip()[:64] or "Office"
    filename = stem + "-" + uuid.uuid4().hex[:10] + FORMATS[kind]
    dest = workspace_path(workspace, str(Path("Office") / "Exports" / filename))
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("xb") as stream:
        try:
            stream.write(out.getbuffer())
            stream.flush()
        except OSError:
            stream.close()
            dest.unlink(missing_ok=True)
            raise
    return dest
