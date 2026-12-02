"""Tests for inline :xlink: and :xlink-columns: across HTML, LaTeX, and Confluence."""

from __future__ import annotations

from pathlib import Path

from sphinx.testing.util import SphinxTestApp


def _setup_xlink_project(tmp_path: Path) -> Path:
    src = tmp_path / "src"
    src.mkdir(exist_ok=True)
    xlinks = src / "xlinks"
    xlinks.mkdir()
    (xlinks / "refs.xlink").write_text(
        "sphinx-home :: Sphinx Docs :: https://www.sphinx-doc.org/ :: docs\n"
        "python-home :: Python :: https://www.python.org/ :: lang\n",
        encoding="utf-8",
    )
    (src / "data.csv").write_text(
        "Item,Ref,Inline\n"
        "Builder,sphinx-home,:xlink:`Python Site <python-home>`\n",
        encoding="utf-8",
    )
    (src / "index.rst").write_text(
        """
XLink Table
===========

.. smart-table:: Links Demo
   :file: data.csv
   :xlink-columns: Ref
""",
        encoding="utf-8",
    )
    return src


def test_xlink_columns_html_latex_confluence(tmp_path: Path):
    src = _setup_xlink_project(tmp_path)
    (src / "conf.py").write_text(
        """
extensions = ["doxtr_xlink", "doxtr_smart_table"]
doxtr_smart_table_autoload_theme_core = False
xlink_generate_vscode_snippets = False
xlink_latex_show_urls = "footnote"
""",
        encoding="utf-8",
    )

    # 1. HTML
    html_out = tmp_path / "out_html"
    app_html = SphinxTestApp(buildername="html", srcdir=src, builddir=html_out)
    try:
        app_html.build()
        html = (html_out / "html" / "index.html").read_text(encoding="utf-8")
        assert "https://www.sphinx-doc.org/" in html
        assert "Sphinx Docs" in html
        assert "Python Site" in html
    finally:
        app_html.cleanup()

    # 2. LaTeX (verifies xlink_latex_show_urls footnote macro!)
    tex_out = tmp_path / "out_latex"
    app_tex = SphinxTestApp(buildername="latex", srcdir=src, builddir=tex_out)
    try:
        app_tex.build()
        tex_files = list((tex_out / "latex").glob("*.tex"))
        assert tex_files
        tex = tex_files[0].read_text(encoding="utf-8")
        assert r"\sphinxhref{https://www.sphinx-doc.org/}{Sphinx Docs}\footnote{" in tex
    finally:
        app_tex.cleanup()

    # 3. Confluence
    (src / "conf.py").write_text(
        """
extensions = ["sphinxcontrib.confluencebuilder", "doxtr_xlink", "doxtr_smart_table"]
doxtr_smart_table_autoload_theme_core = False
xlink_generate_vscode_snippets = False
xlink_latex_show_urls = "footnote"
confluence_publish = False
confluence_adv_restricted = ["ext-sphinxcontrib.mermaid"]
""",
        encoding="utf-8",
    )
    conf_out = tmp_path / "out_conf"
    app_conf = SphinxTestApp(
        buildername="confluence",
        srcdir=src,
        builddir=conf_out,
    )
    try:
        app_conf.build()
        conf_file = conf_out / "confluence" / "index.conf"
        assert conf_file.is_file()
        conf_xml = conf_file.read_text(encoding="utf-8")
        assert "https://www.sphinx-doc.org/" in conf_xml
        assert "Sphinx Docs" in conf_xml
        assert "xlink-icon" not in conf_xml
    finally:
        app_conf.cleanup()
