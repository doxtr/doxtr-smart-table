"""End-to-end Sphinx input format & directive tests for ``doxtr-smart-table``."""

from __future__ import annotations

import datetime
from pathlib import Path

import openpyxl
from docutils import nodes
from odf.opendocument import OpenDocumentSpreadsheet
from odf.table import Table, TableCell, TableRow
from odf.text import P
from sphinx.testing.util import SphinxTestApp


def _build_html(tmp_path: Path, rst_body: str, extra_conf: str = "") -> tuple[SphinxTestApp, str, object]:
    src = tmp_path / "src"
    out = tmp_path / "out"
    src.mkdir(exist_ok=True)
    (src / "conf.py").write_text(
        f"""
extensions = ["doxtr_smart_table"]
doxtr_smart_table_autoload_theme_core = False
{extra_conf}
""",
        encoding="utf-8",
    )
    (src / "index.rst").write_text(
        f"""
Test Page
=========

{rst_body}
""",
        encoding="utf-8",
    )
    app = SphinxTestApp(buildername="html", srcdir=src, builddir=out)
    app.build()
    doctree = app.env.get_doctree("index")
    html = (out / "html" / "index.html").read_text(encoding="utf-8")
    return app, html, doctree


def test_inline_grid_simple_list_and_csv(tmp_path: Path):
    rst = """
.. smart-table:: Grid Demo
   :total-columns: Hours

   +--------+-------+
   | Task   | Hours |
   +========+=======+
   | Design | 4     |
   +--------+-------+
   | Build  | 6     |
   +--------+-------+

.. smart-table:: Simple Demo
   :sort-by: Score:desc

   =====  =====
   Name   Score
   =====  =====
   Alpha  10
   Beta   30
   =====  =====

.. smart-table-list:: List Demo
   :header-rows: 1

   * - Item
     - Status
   * - Lint
     - Ready

.. smart-table-csv:: Inline CSV Demo
   :delim: ;
   :formulas: 1=SUM(col(1))

   Item;Qty
   Pen;3
   Pad;7
"""
    app, html, doctree = _build_html(tmp_path, rst)
    try:
        assert app.statuscode == 0
        tables = list(doctree.findall(nodes.table))
        assert len(tables) == 4
        assert "10" in html  # total Hours
        assert "Beta" in html
        assert "Lint" in html
        assert "Pad" in html
    finally:
        app.cleanup()


def test_file_xlsx_ods_fods_and_dynacsv_compat(tmp_path: Path):
    src = tmp_path / "src"
    src.mkdir()

    # XLSX multi-sheet
    xlsx = src / "data.xlsx"
    wb = openpyxl.Workbook()
    ws0 = wb.active
    ws0.title = "Overview"
    ws0.append(["Skip"])
    ws1 = wb.create_sheet("Budget")
    ws1.append(["Team", "Spend", "Quarter"])
    ws1.append(["Core", 400, "Q1"])
    ws1.append(["Docs", 150, "Q1"])
    wb.save(xlsx)
    wb.close()

    # ODS
    ods = src / "metrics.ods"
    doc = OpenDocumentSpreadsheet()
    t = Table(name="KPIs")
    for row_vals in [("Metric", "Val"), ("Uptime", "99.9")]:
        tr = TableRow()
        for rv in row_vals:
            tc = TableCell(valuetype="string")
            tc.addElement(P(text=rv))
            tr.addElement(tc)
        t.addElement(tr)
    doc.spreadsheet.addElement(t)
    doc.save(str(ods))

    # FODS
    (src / "flat.fods").write_text(
        """<?xml version="1.0" encoding="UTF-8"?>
<office:document xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
                 xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0"
                 xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0">
  <office:body><office:spreadsheet>
    <table:table table:name="F">
      <table:table-row>
        <table:table-cell office:value-type="string"><text:p>Key</text:p></table:table-cell>
        <table:table-cell office:value-type="string"><text:p>Note</text:p></table:table-cell>
      </table:table-row>
      <table:table-row>
        <table:table-cell office:value-type="string"><text:p>K1</text:p></table:table-cell>
        <table:table-cell office:value-type="string"><text:p>FlatODF</text:p></table:table-cell>
      </table:table-row>
    </table:table>
  </office:spreadsheet></office:body>
</office:document>""",
        encoding="utf-8",
    )

    # CSV for dynacsv compat
    (src / "tasks.csv").write_text(
        "Task,Completed,Hours\nDesign,True,4\nTest,False,2\n",
        encoding="utf-8",
    )

    rst = """
.. smart-table-sheet:: Sheet Table
   :file: data.xlsx
   :sheet: Budget
   :cell-range: A1:B3
   :total-columns: Spend

.. smart-table:: ODS Table
   :file: metrics.ods

.. smart-table:: FODS Table
   :file: flat.fods

.. csv-table-with-total:: Compat Table
   :file: tasks.csv
   :header-rows: 1
   :formulas: 2=SUMIF(col(1), "True", col(2))
"""
    app, html, _ = _build_html(tmp_path, rst)
    try:
        assert app.statuscode == 0
        assert "550" in html  # XLSX Spend sum
        assert "99.9" in html
        assert "FlatODF" in html
        assert "Design" in html
    finally:
        app.cleanup()
