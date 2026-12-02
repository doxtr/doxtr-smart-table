"""Unit tests for ``doxtr_smart_table.pipeline``."""

from __future__ import annotations

import datetime
from pathlib import Path

import openpyxl
import pytest

from doxtr_data_core.model import Cell, Row, TableModel
from doxtr_data_core.periods import make_resolution_context
from doxtr_smart_table.pipeline import PipelineOptions, run_pipeline


def _sample_model() -> TableModel:
    headers = ["Task", "Status", "Tags", "Start", "End", "Hours", "Rate"]
    data = [
        ["Auth", "Done", "eng, security", "2026-11-10", "@start() + 10 days", "10", "100"],
        ["Billing", "Blocked", "eng, deprecated", "2026-11-15", "2026-12-20", "25", "120"],
        ["Search", "Open", "ops, search", "2026-12-05", "2026-12-30", "15", "100"],
        ["Legacy", "Closed", "legacy", "2025-01-01", "2025-03-01", "8", "80"],
    ]
    return TableModel(
        headers=[Row(cells=[Cell(h, is_header=True) for h in headers], is_header=True)],
        rows=[Row(cells=[Cell(v) for v in r], source_index=i) for i, r in enumerate(data)],
    )


def test_pipeline_compute_filter_tags_query_sort_totals_columns_tones(tmp_path: Path):
    xlsx = tmp_path / "cal.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "PI"
    ws.append(["Name", "Start", "End"])
    ws.append(["PI27-01", datetime.date(2026, 11, 9), datetime.date(2027, 1, 29)])
    wb.save(xlsx)
    wb.close()

    ctx = make_resolution_context(
        today=datetime.date(2026, 12, 10),
        config={"period_calendars": {"current-pi": {"file": str(xlsx), "sheet": "PI"}}},
    )

    opts = PipelineOptions(
        compute='Cost=val("Hours") * val("Rate"), Status=upper(Status)',
        filter_expr='Status=!CLOSED',
        tags_expr='!deprecated and (eng or ops)',
        query_expr='val("Cost") >= 1000',
        period_opt='current-pi',
        sort_by='Cost:desc',
        total_columns='Hours',
        formulas='Cost=SUM(col("Cost")), Task=COUNT(col("Task"))',
        total_label='Summary',
        total_label_column='Status',
        row_tone='success if Status == "DONE", warning if val("Cost") > 1200',
        cell_tone='Cost:info if val("Cost") >= 1500',
        columns='Task, Status, End, Hours, Cost as Budget',
        widths_list=[30, 15, 15, 10, 15],
        custom_functions={'tag_boost': lambda x: x + 1},
    )

    res = run_pipeline(_sample_model(), opts, ctx)
    m = res.model

    assert m.header_names == ["Task", "Status", "End", "Hours", "Budget"]
    # Search (1500) sorted first, Auth (1000, End resolved to 2026-11-20) second
    assert [r.cells[0].raw for r in m.rows] == ["Search", "Auth"]
    assert m.rows[1].cells[2].raw == "2026-11-20"
    assert m.rows[0].tone == "warning"
    assert m.rows[0].cells[4].tone == "info"
    assert m.rows[1].tone == "success"

    # Summary row
    assert len(m.summary_rows) == 1
    assert [c.raw for c in m.summary_rows[0].cells] == ["2", "Summary", "", "25", "2500"]
    assert m.col_widths == [30, 15, 15, 10, 15]


def test_pipeline_exclude_columns_and_merges_and_empty_warning():
    m = TableModel(
        headers=[Row(cells=[Cell("A", is_header=True), Cell("B", is_header=True), Cell("C", is_header=True)], is_header=True)],
        rows=[
            Row(cells=[Cell("Grp", rowspan=2), Cell("x"), Cell("1")]),
            Row(cells=[Cell(is_covered=True), Cell("y"), Cell("2")]),
        ],
        has_merges=True,
    )
    ctx = make_resolution_context(today=datetime.date(2026, 12, 10))
    res = run_pipeline(
        m,
        PipelineOptions(filter_expr="A=Grp", columns="!C", unmerge_fill="repeat"),
        ctx,
    )
    assert res.had_merges_unmerged is True
    assert res.model.header_names == ["A", "B"]
    assert len(res.model.rows) == 2
    assert res.model.rows[1].cells[0].raw == "Grp"

    res_empty = run_pipeline(
        _sample_model(),
        PipelineOptions(filter_expr="Status=NonExistent"),
        ctx,
    )
    assert len(res_empty.model.rows) == 0
    assert any("zero rows" in w for w in res_empty.warnings)


def test_pipeline_error_paths():
    ctx = make_resolution_context(today=datetime.date(2026, 12, 10))
    with pytest.raises(ValueError, match="Cannot mix"):
        run_pipeline(_sample_model(), PipelineOptions(columns="!Task, Status"), ctx)
    with pytest.raises(ValueError, match="Unknown tone"):
        run_pipeline(_sample_model(), PipelineOptions(row_tone='purple if Status == "Done"'), ctx)
    with pytest.raises(ValueError, match="date column"):
        m_nodate = TableModel(
            headers=[Row(cells=[Cell("Item", is_header=True)], is_header=True)],
            rows=[Row(cells=[Cell("A")])],
        )
        run_pipeline(m_nodate, PipelineOptions(period_opt="current-month"), ctx)
