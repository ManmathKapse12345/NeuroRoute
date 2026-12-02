"""Calculator tool (blueprint 6.7): right answers for support arithmetic, nothing unsafe runs."""

import pytest

from app.tools.calculator import (
    CALCULATE_TOOL,
    CalculatorError,
    evaluate,
    format_result,
    run_expression,
    run_tool,
)


@pytest.fixture
def limits(settings):
    return settings.policy.calculator


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("(4999 - 1999) * 15 / 30 * 1.18", 1770),  # prorated Starter -> Pro upgrade with GST
        ("(12999 - 4999) * 6 / 30", 1600),  # the handbook's worked example
        ("1600 * 1.18", 1888),
        ("49990 * 1.18", 58988.2),  # a year of Pro on annual billing, with GST
        ("12999 * 0.18", 2339.82),
        ("₹1999 × 12", 23988),  # symbols models like to write
        ("12 ÷ 4 − 1", 2),
        ("round(8000 * 10 / 30 * 1.18, 2)", 3146.67),
        ("max(399 * 2, 500) + abs(-1)", 799),
        ("sqrt(16) ** 2", 16),
        ("17 // 5 + 17 % 5", 5),
        ("2 ** 10", 1024),
        ("1_000 + 1", 1001),
    ],
)
def test_support_arithmetic(expression, expected, limits):
    assert evaluate(expression, limits) == pytest.approx(expected)


@pytest.mark.parametrize(
    ("expression", "message"),
    [
        ("__import__('os').system('echo hi')", "can be called"),
        ("(1).real", "Attribute"),
        ("x + 1", "Name"),
        ("open('secrets.txt')", "can be called"),
        ("[1, 2, 3]", "List"),
        ("lambda: 1", "Lambda"),
        ("'a' * 3", "only numbers"),
        ("True + 1", "only numbers"),
        ("2 ** 100", "exponents above 10 "),
        ("9 ** 10 ** 10", "exponents"),
        ("((9 ** 10) ** 10) ** 10", "too large"),  # each step is checked, not just the end
        ("1e15 + 1", "too large"),
        ("1,999 * 2", "thousands separators"),
        ("round(2.5, ndigits=1)", "keyword"),
        ("round(1, -999999999999)", "digits above 10"),  # would build 10**999999999999
        ("round(1, -10 ** 9)", "digits above 10"),
        ("1 +", "cannot parse"),
        ("1" * 201, "longer than"),
    ],
)
def test_unsafe_or_oversized_expressions_are_rejected(expression, message, limits):
    with pytest.raises(CalculatorError, match=message):
        evaluate(expression, limits)


def test_errors_go_back_to_the_model_as_text(limits):
    assert run_expression("1 / 0", limits) == ("error: ZeroDivisionError: division by zero", False)
    text, ok = run_expression("sqrt(-1)", limits)
    assert not ok and text.startswith("error:")
    text, ok = run_expression("min()", limits)
    assert not ok and text.startswith("error:")


def test_results_are_formatted_plainly():
    assert format_result(1770.0) == "1770"
    assert format_result(58988.2) == "58988.2"
    assert format_result(3146.6666666666) == "3146.666667"
    assert format_result(-0.5) == "-0.5"


def test_tool_call_arguments(limits):
    assert run_tool('{"expression": "(4999 - 1999) * 15 / 30 * 1.18"}', limits) == ("1770", True)
    assert run_tool("not json", limits)[1] is False
    assert run_tool("{}", limits)[1] is False
    assert run_tool('{"expression": 42}', limits)[1] is False
    assert run_tool("[1, 2]", limits)[1] is False


def test_tool_definition_is_a_function_named_calculate():
    assert CALCULATE_TOOL["type"] == "function"
    assert CALCULATE_TOOL["function"]["name"] == "calculate"
    assert CALCULATE_TOOL["function"]["parameters"]["required"] == ["expression"]
