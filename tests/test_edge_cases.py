"""Additional directive and pipeline edge-case coverage tests."""

from __future__ import annotations

import datetime
from pathlib import Path

from docutils import nodes
from sphinx.testing.util import SphinxTestApp


def test_directive_globs_summary_rows_literal_cells_and_non_interactive(tmp_path: Path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "p1.csv").write_text("Task,Date,Hours\nA,2026-01-10,4\n", encoding="utf-8")
    (src / "p2.csv").write_text("Task,Date,Hours\nB,2026-02-15,6\n", encoding="utf-8")
    (src / "cal.csv").write_text("name,start,end\nWin,2026-01-01,2026-01-31\n", encoding="utf-8")
    (src / "conf.py").write_text(
        'extensions = ["doxtr_smart_table"]\n'
        "doxtr_smart_table_autoload_theme_core = False\n",
        encoding="utf-8",
    )
    (src / "index.rst").write_text(
        """
Advanced Directives
===================

.. smart-table:: Multi-CSV Summary
   :file: p*.csv
   :calendar-file: cal.csv
   :period: Win
   :period-match: within
   :interactive: false
   :literal-cells:
   :summary-rows:
      Filtered | Hours=SUM(col("Hours"))
      All | Hours=SUM(all_col("Hours"))
   :widths: auto
   :align: center
""",
        encoding="utf-8",
    )
    out = tmp_path / "out"
    app = SphinxTestApp(buildername="html", srcdir=src, builddir=out)
    try:
        app.build()
        assert app.statuscode == 0
        html = (out / "html" / "index.html").read_text(encoding="utf-8")
        assert "doxtr-smart-table-scroll" in html
        assert "doxtr-smart-table-filter-input" not in html
        assert "Filtered" in html
        assert "10" in html  # all_col sum across both CSVs
    finally:
        app.cleanup()
