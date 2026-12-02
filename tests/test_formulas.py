"""Unit tests for ``doxtr_smart_table.formulas``."""

import pytest

from doxtr_smart_table.formulas import (
    build_formula_context,
    evaluate_formula,
    format_formula_result,
    parse_assignments,
    parse_summary_rows,
)


def test_dynacsv_parity_and_extended_aggregates():
    headers = ["Task", "Done", "Hours", "Cost"]
    filtered_rows = [
        ["Auth", "True", "10", "$500"],
        ["API", "True", "20", "$1,000"],
        ["Docs", "False", "5", "$250"],
    ]
    all_rows = filtered_rows + [
        ["Archived", "False", "15", "$750"],
    ]
    ctx = build_formula_context(
        filtered_rows,
        all_rows,
        headers,
        extra_functions={"double": lambda x: x * 2},
    )

    assert evaluate_formula('SUM(col(2))', ctx) == 35.0
    assert evaluate_formula('sum(col("Hours"))', ctx) == 35.0
    assert evaluate_formula('SUM(all_col("Hours"))', ctx) == 50.0
    assert evaluate_formula('COUNT(col("Task"))', ctx) == 3
    assert evaluate_formula('COUNTA(col(0))', ctx) == 3
    assert evaluate_formula('COUNTIF(col(1), "True")', ctx) == 2
    assert evaluate_formula('COUNTIF(col("Done"), "!True")', ctx) == 1
    assert evaluate_formula('COUNTIF(col("Task"), "A*")', ctx) == 2
    assert evaluate_formula('COUNTIF(col("Task"), "/^Do/")', ctx) == 1
    assert evaluate_formula('SUMIF(col(1), "True", col("Cost"))', ctx) == 1500.0
    assert evaluate_formula('SUMIF(col("Hours"), ">8")', ctx) == 30.0
    assert evaluate_formula('ROUND(AVG(col("Hours")), 2)', ctx) == 11.67
    assert evaluate_formula('MEDIAN(col("Hours"))', ctx) == 10.0
    assert evaluate_formula('MIN(col("Hours"))', ctx) == 5.0
    assert evaluate_formula('MAX(col("Hours"))', ctx) == 20.0
    assert evaluate_formula('PERCENT(SUM(col("Hours")), SUM(all_col("Hours")), 0)', ctx) == "70%"
    assert evaluate_formula('JOIN(col("Task"), " | ")', ctx) == "Auth | API | Docs"
    assert evaluate_formula('double(SUM(col("Hours")))', ctx) == 70.0

    # Security: no eval escapes
    warnings = []
    assert evaluate_formula('().__class__.__bases__[0]', ctx, warn_cb=warnings.append) is None
    assert len(warnings) == 1


def test_parse_assignments_summary_rows_and_formatting():
    parsed = parse_assignments('Hours=SUM(col("Hours")), Done=COUNTIF(col(1), "True")')
    assert parsed == [("Hours", 'SUM(col("Hours"))'), ("Done", 'COUNTIF(col(1), "True")')]

    srows = parse_summary_rows(
        'Subtotal | Hours=SUM(col("Hours")), Cost=SUM(col("Cost"))\n'
        'All Rows | Hours=SUM(all_col("Hours"))'
    )
    assert len(srows) == 2
    assert srows[0][0] == "Subtotal"
    assert srows[1][1] == [("Hours", 'SUM(all_col("Hours"))')]

    assert format_formula_result(12.0) == "12"
    assert format_formula_result(12.345) == "12.35"
    assert format_formula_result(True) == "True"
    assert format_formula_result(None) == ""

    with pytest.raises(ValueError, match="Invalid formula"):
        parse_assignments("bad_no_equals")
