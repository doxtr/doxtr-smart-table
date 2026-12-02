"""Round-trip tests for CSV, XLSX, and ODS export generators."""

from __future__ import annotations

import datetime
from pathlib import Path

import openpyxl

from doxtr_data_core.model import Cell, Row, TableModel
from doxtr_data_core.readers import read_csv_file, read_ods_file, read_xlsx_file
from doxtr_smart_table.exporters import (
    EXPORT_DIR_NAME,
    copy_exports_to_outdir,
    parse_export_formats,
    write_csv_export,
    write_ods_export,
    write_xlsx_export,
)


def _export_sample_model() -> TableModel:
    return TableModel(
        headers=[Row(cells=[Cell("Item", is_header=True), Cell("Date", is_header=True), Cell("Amount", is_header=True)], is_header=True)],
        rows=[
            Row(cells=[Cell("Server"), Cell("2026-01-10", value=datetime.date(2026, 1, 10)), Cell("120", value=120)]),
            Row(cells=[Cell("Storage"), Cell("2026-02-01", value=datetime.date(2026, 2, 1)), Cell("80.5", value=80.5)]),
        ],
        summary_rows=[
            Row(cells=[Cell("Total", is_summary=True), Cell("", is_summary=True), Cell("200.5", value=200.5, is_summary=True)], is_summary=True)
        ],
    )


def test_parse_export_formats():
    assert parse_export_formats("csv, xlsx") == ["csv", "xlsx"]
    assert parse_export_formats("all") == ["csv", "xlsx", "ods"]
    assert parse_export_formats("none", ["csv"]) == []


def test_export_round_trips(tmp_path: Path):
    model = _export_sample_model()

    # CSV round trip
    csv_path = tmp_path / "out.csv"
    write_csv_export(model, csv_path)
    m_csv = read_csv_file(csv_path)
    assert m_csv.header_names == ["Item", "Date", "Amount"]
    assert len(m_csv.rows) == 3  # 2 body + 1 summary
    assert m_csv.rows[2].cells[2].raw == "200.5"

    # XLSX round trip + styling verification
    xlsx_path = tmp_path / "out.xlsx"
    write_xlsx_export(model, xlsx_path, palette_ctx={"palette": {"primary": "#183060"}, "summary_bg": "#EEF2F7"})
    wb = openpyxl.load_workbook(xlsx_path)
    ws = wb.active
    assert ws["A1"].font.bold is True
    assert ws["C4"].font.bold is True
    assert ws["C4"].value == 200.5
    wb.close()
    m_xlsx = read_xlsx_file(xlsx_path)
    assert len(m_xlsx.rows) == 3

    # ODS round trip
    ods_path = tmp_path / "out.ods"
    write_ods_export(model, ods_path)
    m_ods = read_ods_file(ods_path)
    assert m_ods.header_names == ["Item", "Date", "Amount"]
    assert len(m_ods.rows) == 3
    assert m_ods.rows[2].cells[2].raw == "200.5"


def test_copy_exports_skips_epub_and_copies_html_and_confluence(tmp_path: Path):
    from types import SimpleNamespace

    cached = tmp_path / "cache" / "sample.csv"
    cached.parent.mkdir(parents=True, exist_ok=True)
    cached.write_text("A,B\n1,2\n", encoding="utf-8")

    env = SimpleNamespace(_doxtr_smart_table_exports={"sample.csv": str(cached)})

    epub_out = tmp_path / "epub_out"
    epub_app = SimpleNamespace(
        builder=SimpleNamespace(name="epub", format="html"),
        env=env,
        outdir=str(epub_out),
    )
    copy_exports_to_outdir(epub_app)
    assert not (epub_out / EXPORT_DIR_NAME).exists()

    for bname, bfmt in (("html", "html"), ("confluence", "confluence")):
        out = tmp_path / f"{bname}_out"
        app = SimpleNamespace(
            builder=SimpleNamespace(name=bname, format=bfmt),
            env=env,
            outdir=str(out),
        )
        copy_exports_to_outdir(app)
        assert (out / EXPORT_DIR_NAME / "sample.csv").is_file()
