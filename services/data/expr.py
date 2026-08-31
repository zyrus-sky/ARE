"""Calculated-field expressions → DuckDB SQL, safely.

Syntax is Python-like, the way spreadsheet and BI users write formulas:

    [Unit Price] * quantity              columns: bare names, or [brackets] for any name
    if(revenue > 0, profit / revenue, null)
    round(avg_temp, 1)   upper(country)   year(order_date)   concat(city, ', ', country)   x in (1, 2, 3)

The expression is parsed with ``ast`` and only whitelisted node types and functions are translated; anything else
is rejected. Identifiers are double-quoted and string literals single-quoted with escaping, so user text can never
become SQL syntax. Raw SQL is never accepted from the UI.
"""

from __future__ import annotations

import ast
import re

MAX_EXPR_CHARS = 2000
MAX_NODES = 400


class ExprError(ValueError):
    pass


def quote_ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def quote_str(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


# name → (min args, max args, SQL template using {0},{1}… or a callable)
_FUNCS: dict[str, tuple[int, int, str]] = {
    "abs": (1, 1, "abs({0})"), "round": (1, 2, "round({0}, {1})"), "floor": (1, 1, "floor({0})"),
    "ceil": (1, 1, "ceil({0})"), "sqrt": (1, 1, "sqrt({0})"), "exp": (1, 1, "exp({0})"), "ln": (1, 1, "ln({0})"),
    "log10": (1, 1, "log10({0})"), "log": (2, 2, "(ln({0}) / ln({1}))"), "power": (2, 2, "power({0}, {1})"),
    "sign": (1, 1, "sign({0})"), "least": (2, 8, "least({args})"), "greatest": (2, 8, "greatest({args})"),
    "upper": (1, 1, "upper({0})"), "lower": (1, 1, "lower({0})"), "trim": (1, 1, "trim({0})"),
    "length": (1, 1, "length({0})"), "concat": (2, 12, "concat({args})"),
    "substr": (2, 3, "substr({0}, {1}, {2})"), "replace": (3, 3, "replace({0}, {1}, {2})"),
    "contains": (2, 2, "contains({0}, {1})"), "startswith": (2, 2, "starts_with({0}, {1})"),
    "endswith": (2, 2, "ends_with({0}, {1})"), "left": (2, 2, "left({0}, {1})"), "right": (2, 2, "right({0}, {1})"),
    "coalesce": (2, 8, "coalesce({args})"), "iif": (3, 3, "CASE WHEN {0} THEN {1} ELSE {2} END"),
    "is_null": (1, 1, "({0} IS NULL)"), "not_null": (1, 1, "({0} IS NOT NULL)"),
    "int": (1, 1, "TRY_CAST({0} AS BIGINT)"), "float": (1, 1, "TRY_CAST({0} AS DOUBLE)"),
    "str": (1, 1, "CAST({0} AS VARCHAR)"), "date": (1, 1, "TRY_CAST({0} AS DATE)"),
    "datetime": (1, 1, "TRY_CAST({0} AS TIMESTAMP)"),
    "year": (1, 1, "year({0})"), "quarter": (1, 1, "quarter({0})"), "month": (1, 1, "month({0})"),
    "day": (1, 1, "day({0})"), "hour": (1, 1, "hour({0})"), "weekday": (1, 1, "dayofweek({0})"),
    "datediff": (3, 3, "date_diff({0}, {1}, {2})"),
}
_DATE_UNITS = {"year", "quarter", "month", "week", "day", "hour", "minute", "second"}
_BINOPS = {ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Div: "/", ast.Mod: "%", ast.FloorDiv: "//"}
_CMPOPS = {ast.Eq: "=", ast.NotEq: "<>", ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">="}
_BRACKET = re.compile(r"\[([^\[\]]+)\]")
# `if` is a Python keyword, so if(…) is renamed to iif(…) before parsing — outside string literals only
_IF_CALL = re.compile(r"""('(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*")|\bif\s*\(""")


def _rename_if(src: str) -> str:
    return _IF_CALL.sub(lambda m: m.group(1) if m.group(1) else "iif(", src)


def compile_expr(expr: str, columns: set[str]) -> str:
    """Translate ``expr`` to SQL. ``columns``: names that may be referenced (dataset + earlier calculated fields)."""
    if not expr or not expr.strip():
        raise ExprError("empty expression")
    if len(expr) > MAX_EXPR_CHARS:
        raise ExprError(f"expression longer than {MAX_EXPR_CHARS} characters")
    placeholders: dict[str, str] = {}

    def sub(m: re.Match) -> str:
        key = f"__col{len(placeholders)}__"
        placeholders[key] = m.group(1)
        return key
    src = _rename_if(_BRACKET.sub(sub, expr.strip()))
    try:
        tree = ast.parse(src, mode="eval")
    except SyntaxError as e:
        raise ExprError(f"syntax error at position {e.offset}: {e.msg}") from None
    if sum(1 for _ in ast.walk(tree)) > MAX_NODES:
        raise ExprError("expression too complex")
    lowered = {c.lower(): c for c in columns}

    def column(name: str) -> str:
        real = placeholders.get(name, name)
        if real in columns:
            return quote_ident(real)
        if real.lower() in lowered:
            return quote_ident(lowered[real.lower()])
        raise ExprError(f"unknown field '{real}'")

    def lit(v) -> str:
        if v is None:
            return "NULL"
        if isinstance(v, bool):
            return "TRUE" if v else "FALSE"
        if isinstance(v, (int, float)):
            if v != v or v in (float("inf"), float("-inf")):
                raise ExprError("number out of range")
            return repr(v)
        if isinstance(v, str):
            return quote_str(v)
        raise ExprError(f"unsupported literal {v!r}")

    def visit(n: ast.AST) -> str:
        if isinstance(n, ast.Expression):
            return visit(n.body)
        if isinstance(n, ast.Constant):
            return lit(n.value)
        if isinstance(n, ast.Name):
            if n.id in ("true", "True"):
                return "TRUE"
            if n.id in ("false", "False"):
                return "FALSE"
            if n.id in ("null", "None"):
                return "NULL"
            return column(n.id)
        if isinstance(n, ast.BinOp):
            if isinstance(n.op, ast.Pow):
                return f"power({visit(n.left)}, {visit(n.right)})"
            op = _BINOPS.get(type(n.op))
            if not op:
                raise ExprError(f"operator {type(n.op).__name__} is not supported")
            return f"({visit(n.left)} {op} {visit(n.right)})"
        if isinstance(n, ast.UnaryOp):
            if isinstance(n.op, ast.USub):
                return f"(-{visit(n.operand)})"
            if isinstance(n.op, ast.UAdd):
                return visit(n.operand)
            if isinstance(n.op, ast.Not):
                return f"(NOT {visit(n.operand)})"
            raise ExprError("operator not supported")
        if isinstance(n, ast.BoolOp):
            joiner = " AND " if isinstance(n.op, ast.And) else " OR "
            return "(" + joiner.join(visit(v) for v in n.values) + ")"
        if isinstance(n, ast.Compare):
            parts, left = [], n.left
            for op, right in zip(n.ops, n.comparators):
                if isinstance(op, (ast.In, ast.NotIn)):
                    if not isinstance(right, (ast.Tuple, ast.List, ast.Set)) or not right.elts:
                        raise ExprError("'in' needs a list of values, e.g. x in (1, 2)")
                    items = ", ".join(visit(e) for e in right.elts)
                    parts.append(f"({visit(left)} {'NOT IN' if isinstance(op, ast.NotIn) else 'IN'} ({items}))")
                elif type(op) in _CMPOPS:
                    parts.append(f"({visit(left)} {_CMPOPS[type(op)]} {visit(right)})")
                elif isinstance(op, (ast.Is, ast.IsNot)) and isinstance(right, ast.Constant) and right.value is None:
                    parts.append(f"({visit(left)} IS {'NOT ' if isinstance(op, ast.IsNot) else ''}NULL)")
                else:
                    raise ExprError("comparison not supported")
                left = right
            return parts[0] if len(parts) == 1 else "(" + " AND ".join(parts) + ")"
        if isinstance(n, ast.IfExp):
            return f"(CASE WHEN {visit(n.test)} THEN {visit(n.body)} ELSE {visit(n.orelse)} END)"
        if isinstance(n, ast.Call):
            if not isinstance(n.func, ast.Name) or n.keywords:
                raise ExprError("only plain function calls like round(x, 2) are allowed")
            name = n.func.id.lower()
            if name not in _FUNCS:
                raise ExprError(f"unknown function '{n.func.id}'")
            lo, hi, template = _FUNCS[name]
            if not lo <= len(n.args) <= hi:
                raise ExprError(f"{name}() takes {lo}{'' if lo == hi else f'-{hi}'} argument(s)")
            if name == "datediff":
                unit = n.args[0]
                if not (isinstance(unit, ast.Constant) and isinstance(unit.value, str) and unit.value in _DATE_UNITS):
                    raise ExprError(f"datediff unit must be one of {sorted(_DATE_UNITS)}")
            args = [visit(a) for a in n.args]
            if name == "round" and len(args) == 1:
                args.append("0")
            if name == "substr" and len(args) == 2:
                return f"substr({args[0]}, {args[1]})"
            return template.format(*args, args=", ".join(args))
        raise ExprError(f"'{type(n).__name__}' is not allowed in a formula")

    return visit(tree)
