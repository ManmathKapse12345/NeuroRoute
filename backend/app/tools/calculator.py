"""The calculator tool: safe arithmetic for the models (blueprint 6.7).

Why a tool: models are unreliable at multi-step arithmetic (prorated upgrades, 18% GST), and the
numbers they need are found mid-answer, so the model calls `calculate(expression)` itself.

Why not eval: an expression comes from model output, which can be steered by text in a question or
a handbook chunk. The expression is parsed with Python's `ast` module and only a whitelist of node
types is evaluated: numbers, + - * / // % **, unary minus, parentheses, and the functions round,
abs, min, max and sqrt. Names, attributes, calls to anything else, strings, comprehensions and
lambdas are rejected before anything runs. Limits (from policy.yaml) stop huge inputs, exponents and
results.

Errors come back to the model as text ("error: ..."), so it can fix the expression and try again
within the generate node's call limit.
"""

import ast
import json
import math
import operator
from collections.abc import Callable
from typing import Any

from app.settings import CalculatorPolicy

# The tool definition the models see (OpenAI function-calling format). Fixed text: it is part of
# every cached request that offers the calculator, so changing it changes those cache keys.
CALCULATE_TOOL: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "calculate",
        "description": (
            "Evaluate an arithmetic expression and return the result. Use plain numbers without "
            "currency symbols or thousands separators. Supports + - * / // % ** and parentheses, "
            "and the functions round, abs, min, max and sqrt."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "expression": {
                    "type": "string",
                    "description": "For example (4999 - 1999) * 15 / 30 * 1.18",
                }
            },
            "required": ["expression"],
        },
    },
}

_BINARY: dict[type[ast.operator], Callable[[Any, Any], Any]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_UNARY: dict[type[ast.unaryop], Callable[[Any], Any]] = {
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}
_FUNCTIONS: dict[str, Callable[..., Any]] = {
    "round": round,
    "abs": abs,
    "min": min,
    "max": max,
    "sqrt": math.sqrt,
}
# Symbols models often write that Python spells differently; currency signs carry no maths.
_REPLACEMENTS = {"×": "*", "÷": "/", "−": "-", "₹": "", "$": "", "Rs.": ""}


class CalculatorError(ValueError):
    """The expression is not allowed, cannot be parsed, or breaks a limit."""


def evaluate(expression: str, limits: CalculatorPolicy) -> float:
    """Evaluate `expression` under the whitelist and limits; raise CalculatorError otherwise."""
    if len(expression) > limits.max_chars:
        raise CalculatorError(f"expression longer than {limits.max_chars} characters")
    text = expression.strip()
    for symbol, replacement in _REPLACEMENTS.items():
        text = text.replace(symbol, replacement)
    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError as e:
        raise CalculatorError(f"cannot parse {expression!r}") from e
    result = _eval(tree.body, limits)
    if isinstance(result, bool) or not isinstance(result, int | float):
        raise CalculatorError("the expression must produce a single number")
    if not math.isfinite(result) or abs(result) >= limits.max_abs_result:
        raise CalculatorError("result too large")
    return float(result)


def format_result(value: float) -> str:
    """A result as the model sees it: whole numbers without ".0", others to 6 decimal places."""
    if value == int(value):
        return str(int(value))
    return f"{value:.6f}".rstrip("0").rstrip(".")


def run_tool(arguments: str, limits: CalculatorPolicy) -> tuple[str, bool]:
    """Run one `calculate` tool call from its JSON arguments; return (text for the model, ok)."""
    try:
        payload = json.loads(arguments or "{}")
    except ValueError:
        payload = None
    expression = payload.get("expression") if isinstance(payload, dict) else None
    if not isinstance(expression, str) or not expression.strip():
        return 'error: arguments must be JSON like {"expression": "2 + 2"}', False
    return run_expression(expression, limits)


def run_expression(expression: str, limits: CalculatorPolicy) -> tuple[str, bool]:
    """Evaluate one expression; return (text for the model, ok). Never raises."""
    try:
        return format_result(evaluate(expression, limits)), True
    except CalculatorError as e:
        return f"error: {e}", False
    except (ZeroDivisionError, OverflowError, ValueError, TypeError) as e:
        return f"error: {type(e).__name__}: {e}", False


def _checked(value: Any, limits: CalculatorPolicy) -> Any:
    """Stop at every step, not just the end: (9**10)**10... would otherwise grow without bound."""
    if isinstance(value, complex):  # (-8) ** 0.5 gives a complex number in Python
        raise CalculatorError("the result is not a real number")
    if not math.isfinite(value) or abs(value) >= limits.max_abs_result:
        raise CalculatorError("result too large")
    return value


def _eval(node: ast.AST, limits: CalculatorPolicy) -> Any:
    """Evaluate one whitelisted AST node, recursively. Anything else raises CalculatorError."""
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool) or not isinstance(node.value, int | float):
            raise CalculatorError("only numbers are allowed")
        return _checked(node.value, limits)
    if isinstance(node, ast.BinOp) and type(node.op) in _BINARY:
        left, right = _eval(node.left, limits), _eval(node.right, limits)
        if isinstance(node.op, ast.Pow) and abs(right) > limits.max_exponent:
            raise CalculatorError(f"exponents above {limits.max_exponent:g} are not allowed")
        return _checked(_BINARY[type(node.op)](left, right), limits)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY:
        return _UNARY[type(node.op)](_eval(node.operand, limits))
    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name) or node.func.id not in _FUNCTIONS:
            raise CalculatorError("only round, abs, min, max and sqrt can be called")
        if node.keywords:
            raise CalculatorError("keyword arguments are not allowed")
        args = [_eval(arg, limits) for arg in node.args]
        # round(x, n) computes 10 ** n inside, so n obeys the same limit as **: round(1, -10**9)
        # would otherwise build a number with a billion digits and stall the server.
        if node.func.id == "round" and len(args) > 1 and abs(args[1]) > limits.max_exponent:
            raise CalculatorError(f"round() digits above {limits.max_exponent:g} are not allowed")
        return _checked(_FUNCTIONS[node.func.id](*args), limits)
    if isinstance(node, ast.Tuple):
        raise CalculatorError("write numbers without thousands separators (1999, not 1,999)")
    raise CalculatorError(f"{type(node).__name__} is not allowed")
