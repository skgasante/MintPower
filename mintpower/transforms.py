"""Local text transformations for explicit clipboard actions."""

import ast
import csv
import io
import json
import math
import operator
import re


def evaluate(expression):
    if not expression or len(expression) > 160:
        raise ValueError("Enter a calculation of 160 characters or fewer.")
    binary = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
              ast.Div: operator.truediv, ast.Mod: operator.mod}
    unary = {ast.UAdd: operator.pos, ast.USub: operator.neg}

    def visit(node):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            result = node.value
        elif isinstance(node, ast.BinOp) and type(node.op) in binary:
            result = binary[type(node.op)](visit(node.left), visit(node.right))
        elif isinstance(node, ast.UnaryOp) and type(node.op) in unary:
            result = unary[type(node.op)](visit(node.operand))
        else:
            raise ValueError("Use numbers, parentheses, +, −, ×, ÷ or %.")
        if abs(result) > 1e100 or not math.isfinite(result):
            raise ValueError("Result is outside the supported range.")
        return result

    try:
        return str(visit(ast.parse(expression.replace("×", "*").replace("÷", "/").replace("−", "-"), mode="eval").body))
    except (ArithmeticError, SyntaxError) as error:
        raise ValueError("The calculation could not be evaluated.") from error


def markdown_table(value):
    rows = list(csv.reader(io.StringIO(value), delimiter="\t"))
    if not rows or len(rows[0]) < 2 or any(len(row) != len(rows[0]) for row in rows):
        raise ValueError("Copy a rectangular tab-separated table first.")

    def line(row):
        return "| " + " | ".join(cell.replace("\\", "\\\\").replace("|", "\\|").replace("\n", " ") for cell in row) + " |"

    return "\n".join([line(rows[0]), line(["---"] * len(rows[0])), *(line(row) for row in rows[1:])])


def as_csv(value):
    source = csv.reader(io.StringIO(value), delimiter="\t")
    result = io.StringIO(newline="")
    csv.writer(result).writerows(source)
    return result.getvalue()


TRANSFORMS = {
    "Plain text": str,
    "Uppercase": str.upper,
    "Lowercase": str.lower,
    "Collapse whitespace": lambda value: " ".join(value.split()),
    "Join wrapped PDF lines": lambda value: "\n\n".join(
        " ".join(re.sub(r"(?<=\w)-[ \t]*\n[ \t]*(?=\w)", "", paragraph).split())
        for paragraph in re.split(r"\n[ \t]*\n", value)
    ),
    "Tab-separated table to Markdown": markdown_table,
    "Tab-separated table to CSV": as_csv,
    "Format JSON": lambda value: json.dumps(json.loads(value), ensure_ascii=False, indent=2),
}


def convert_units(expression):
    match = re.fullmatch(r"(-?\d+(?:\.\d+)?)\s*([a-z]+)\s+(?:to|in)\s+([a-z]+)",
                         expression.strip().casefold())
    if not match:
        raise ValueError("Enter a conversion such as 5 km to mi.")
    value, source, target = match.groups()
    quantity = float(value)
    if not math.isfinite(quantity):
        raise ValueError("The value is out of range.")
    scales = (
        {"mm": .001, "cm": .01, "m": 1, "km": 1000, "in": .0254, "ft": .3048, "mi": 1609.344},
        {"g": .001, "kg": 1, "lb": .45359237, "oz": .028349523125},
        {"s": 1, "min": 60, "h": 3600, "day": 86400},
    )
    for scale in scales:
        if source in scale and target in scale:
            result = quantity * scale[source] / scale[target]
            if math.isfinite(result):
                return f"{result:.10g} {target}"
            raise ValueError("The result is out of range.")
    if source in {"c", "f", "k"} and target in {"c", "f", "k"}:
        celsius = {"c": quantity, "f": (quantity - 32) * (5/9), "k": quantity - 273.15}[source]
        result = {"c": celsius, "f": celsius * (9/5) + 32, "k": celsius + 273.15}[target]
        if math.isfinite(result):
            return f"{result:.10g} {target.upper()}"
    raise ValueError("Choose two compatible length, mass, time or temperature units.")
