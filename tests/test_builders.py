"""Builder integration tests: HTML, LaTeX (light/dark + pdf-theme-core), EPUB, Confluence, and ODT."""

from __future__ import annotations

import copy
import io
import zipfile
from pathlib import Path

from docutils import nodes
from docutils.core import publish_from_doctree
from docutils.frontend import get_default_settings
from docutils.parsers.rst import Parser
from docutils.utils import new_document
from docutils.writers import odf_odt
from sphinx.testing.util import SphinxTestApp


def _create_builder_project(tmp_path: Path, extra_conf: str = "") -> Path:
    src = tmp_path / "src"
    src.mkdir(parents=True, exist_ok=True)
    (src / "budget.csv").write_text(
        "Item,Status,Hours,Cost\n"
        "Compute,Done,10,500\n"
        "Network,Blocked,20,1000\n",
        encoding="utf-8",
    )
    (src / "conf.py").write_text(
        f"""
project = "SmartTableTest"
extensions = ["doxtr_smart_table"]
{extra_conf}
""",
        encoding="utf-8",
    )
    (src / "index.rst").write_text(
        """
Smart Table Builders
====================

.. smart-table:: Budget Overview
   :file: budget.csv
   :total-columns: Hours, Cost
   :row-tone: danger if Status == "Blocked", success if Status == "Done"
   :cell-tone: Cost:warning if val("Cost") >= 1000
   :interactive: true
   :export: csv, xlsx, ods
   :export-filename: budget-export
""",
        encoding="utf-8",
    )
    return src


def test_html_builder_interactive_and_exports(tmp_path: Path):
    src = _create_builder_project(tmp_path, extra_conf="doxtr_smart_table_autoload_theme_core = False")
    out = tmp_path / "out_html"
    app = SphinxTestApp(buildername="html", srcdir=src, builddir=out)
    try:
        app.build()
        assert app.statuscode == 0
        html = (out / "html" / "index.html").read_text(encoding="utf-8")
        assert "doxtr-smart-table-container" in html
        assert "doxtr-smart-table-sortable" in html
        assert "doxtr-smart-table-filter-input" in html
        assert "doxtr-smart-table-summary" in html
        assert "doxtr-tone-danger" in html
        assert "smart-table.js" in html
        assert "smart-table.css" in html
        for ext in ("csv", "xlsx", "ods"):
            exp_file = out / "html" / "_smart_table_exports" / f"budget-export.{ext}"
            assert exp_file.is_file(), f"Missing exported file {exp_file}"
            assert f"budget-export.{ext}" in html
    finally:
        app.cleanup()


def test_latex_builder_light_and_dark_with_pdf_theme_core(tmp_path: Path):
    for mode, dark_flag in (("light", "False"), ("dark", "True")):
        sub = tmp_path / mode
        src = _create_builder_project(
            sub,
            extra_conf=(
                'extensions = ["doxtr_theme_core", "doxtr_pdf_layout_core", "doxtr_smart_table"]\n'
                f"doxtr_dark_mode = {dark_flag}\n"
            ),
        )
        out = sub / "out_latex"
        app = SphinxTestApp(buildername="latex", srcdir=src, builddir=out)
        try:
            app.build()
            assert app.statuscode == 0
            tex_files = list((out / "latex").glob("*.tex"))
            assert tex_files
            tex = tex_files[0].read_text(encoding="utf-8")
            assert "ddSmartTableSummaryBg" in tex
            assert r"\doxtrSmartTableCellColor{ddSmartTableToneDanger}" in tex
            assert r"\doxtrSmartTableCellColor{ddSmartTableToneWarning}" in tex
            assert r"\doxtrSmartTableCellColor{ddSmartTableSummaryBg}" in tex
        finally:
            app.cleanup()


def test_epub_builder_static_no_js(tmp_path: Path):
    src = _create_builder_project(
        tmp_path,
        extra_conf='extensions = ["doxtr_theme_core", "doxtr_epub_layout_core", "doxtr_smart_table"]',
    )
    out = tmp_path / "out_epub"
    app = SphinxTestApp(buildername="epub", srcdir=src, builddir=out)
    try:
        app.build()
        assert app.statuscode == 0
        xhtml = (out / "epub" / "index.xhtml").read_text(encoding="utf-8")
        assert "doxtr-smart-table" in xhtml
        assert "doxtr-smart-table-filter-input" not in xhtml
        assert "smart-table.js" not in xhtml
        assert (out / "epub" / "_static" / "smart-table.css").is_file()
    finally:
        app.cleanup()


def test_confluence_builder_tables_and_attachments(tmp_path: Path):
    src = _create_builder_project(
        tmp_path,
        extra_conf=(
            'extensions = ["sphinxcontrib.confluencebuilder", "doxtr_smart_table"]\n'
            "doxtr_smart_table_autoload_theme_core = False\n"
            "confluence_publish = False\n"
            'confluence_adv_restricted = ["ext-sphinxcontrib.mermaid"]\n'
        ),
    )
    out = tmp_path / "out_conf"
    app = SphinxTestApp(buildername="confluence", srcdir=src, builddir=out)
    try:
        app.build()
        assert app.statuscode == 0
        conf_text = (out / "confluence" / "index.conf").read_text(encoding="utf-8")
        assert "<table" in conf_text
        assert "Compute" in conf_text
        assert "budget-export.csv" in conf_text
        assert "budget-export.xlsx" in conf_text
        assert "budget-export.ods" in conf_text
    finally:
        app.cleanup()


def test_odt_docutils_writer_round_trip(tmp_path: Path):
    src = _create_builder_project(tmp_path, extra_conf="doxtr_smart_table_autoload_theme_core = False")
    out = tmp_path / "out_xml"
    app = SphinxTestApp(buildername="html", srcdir=src, builddir=out)
    try:
        app.build()
        doctree = app.env.get_doctree("index")
    finally:
        app.cleanup()

    tbl = next(doctree.findall(nodes.table))
    doc = new_document("<odt-test>", get_default_settings(Parser, odf_odt.Writer()))
    doc += copy.deepcopy(tbl)

    odt_bytes = publish_from_doctree(doc, writer=odf_odt.Writer())
    with zipfile.ZipFile(io.BytesIO(odt_bytes), "r") as zf:
        content_xml = zf.read("content.xml").decode("utf-8")
        assert "<table:table" in content_xml
        assert "Compute" in content_xml
        assert "Network" in content_xml
        assert "1500" in content_xml
