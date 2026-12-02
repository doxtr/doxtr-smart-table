"""Unified Sphinx smart-table extension."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any, Dict

from docutils.parsers.rst import directives as rst_directives
from sphinx.util import logging

from doxtr_data_core import add_config_value_if_missing

from .builders import (
    SmartTableConfluencePostTransform,
    SmartTableEpubPostTransform,
    SmartTableHtmlPostTransform,
    SmartTableLatexPostTransform,
    register_latex_preamble,
)
from .directive import (
    CSVTableWithTotalCompatDirective,
    SmartTableCsvDirective,
    SmartTableDirective,
    SmartTableListDirective,
    SmartTableSheetDirective,
)
from .exporters import copy_exports_to_outdir

__version__ = "0.1.0"

logger = logging.getLogger(__name__)


def _autoload_theme_core(app: Any) -> None:
    if not getattr(app.config, "doxtr_smart_table_autoload_theme_core", True):
        return
    if importlib.util.find_spec("doxtr_theme_core") is None:
        return
    try:
        app.setup_extension("doxtr_theme_core")
    except Exception as exc:  # pragma: no cover
        logger.debug("[doxtr-smart-table] could not auto-load doxtr_theme_core: %s", exc)


def _register_dynacsv_compat(app: Any, config: Any) -> None:
    if not getattr(config, "doxtr_smart_table_dynacsv_compat", True):
        return
    exts = getattr(config, "extensions", None) or []
    if "doxtr_dynacsv" in exts:
        return
    # Avoid overriding an already-registered directive (e.g. if doxtr_dynacsv loaded directly)
    existing = getattr(rst_directives, "_directives", {})
    if "csv-table-with-total" in existing:
        return
    app.add_directive("csv-table-with-total", CSVTableWithTotalCompatDirective)


def _register_static_assets(app: Any) -> None:
    builder = getattr(app, "builder", None)
    bname = getattr(builder, "name", "") if builder else ""
    bfmt = getattr(builder, "format", "") if builder else ""

    static_dir = str((Path(__file__).resolve().parent / "static"))
    if hasattr(app.config, "html_static_path"):
        if static_dir not in app.config.html_static_path:
            app.config.html_static_path.append(static_dir)

    if bfmt == "html" or bname in ("html", "dirhtml", "singlehtml", "readthedocs", "epub", "epub3"):
        app.add_css_file("smart-table.css")

    if bname in ("html", "dirhtml", "singlehtml", "readthedocs"):
        app.add_js_file("smart-table.js")


def _reset_export_registry(app: Any) -> None:
    if getattr(app, "env", None) is not None:
        app.env._doxtr_smart_table_exports = {}


def setup(app: Any) -> Dict[str, Any]:
    """Sphinx extension entry point for ``doxtr_smart_table``."""
    try:
        app.setup_extension("doxtr_data_core")
    except Exception as exc:  # pragma: no cover
        logger.debug("[doxtr-smart-table] could not setup doxtr_data_core: %s", exc)

    add_config_value_if_missing(app, "doxtr_smart_table_interactive", True, "env")
    add_config_value_if_missing(app, "doxtr_smart_table_export", [], "env", types=(list, tuple))
    add_config_value_if_missing(app, "doxtr_smart_table_dynacsv_compat", True, "env", types=(bool,))
    add_config_value_if_missing(app, "doxtr_smart_table_functions", {}, "env", types=(dict,))
    add_config_value_if_missing(app, "doxtr_smart_table_query_fail_open", False, "env", types=(bool,))
    add_config_value_if_missing(app, "doxtr_smart_table_period_calendars", {}, "env", types=(dict,))
    add_config_value_if_missing(app, "doxtr_smart_table_period_calendars_options", {}, "env", types=(dict,))
    add_config_value_if_missing(app, "doxtr_smart_table_period_resolver_hooks", [], "env", types=(list, tuple))
    add_config_value_if_missing(app, "doxtr_smart_table_business_days", None, "env")
    add_config_value_if_missing(app, "doxtr_smart_table_autoload_theme_core", True, "env", types=(bool,))
    add_config_value_if_missing(app, "doxtr_smart_table_use_theme_core", "auto", "env")
    add_config_value_if_missing(app, "doxtr_smart_table_csv_bom", False, "env", types=(bool,))

    _autoload_theme_core(app)

    app.add_directive("smart-table", SmartTableDirective)
    app.add_directive("smart-table-csv", SmartTableCsvDirective)
    app.add_directive("smart-table-list", SmartTableListDirective)
    app.add_directive("smart-table-sheet", SmartTableSheetDirective)

    app.add_post_transform(SmartTableHtmlPostTransform)
    app.add_post_transform(SmartTableLatexPostTransform)
    app.add_post_transform(SmartTableEpubPostTransform)
    app.add_post_transform(SmartTableConfluencePostTransform)

    app.connect("config-inited", _register_dynacsv_compat, priority=910)
    app.connect("config-inited", register_latex_preamble, priority=920)
    app.connect("builder-inited", _reset_export_registry)
    app.connect("builder-inited", _register_static_assets)
    app.connect("env-updated", copy_exports_to_outdir)
    app.connect("build-finished", copy_exports_to_outdir)

    return {
        "version": __version__,
        "parallel_read_safe": True,
        "parallel_write_safe": True,
    }
