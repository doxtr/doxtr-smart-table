"""Sphinx directives for ``doxtr-smart-table``."""

from __future__ import annotations

import datetime
import glob
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from docutils import nodes
from docutils.parsers.rst import Directive, directives
from sphinx.util import logging

from doxtr_data_core import get_merged_period_config, get_merged_query_functions
from doxtr_data_core.model import TableModel
from doxtr_data_core.periods import default_calendar_loader, make_resolution_context
from doxtr_data_core.readers import (
    detect_rst_table_format,
    load_table_from_file,
    parse_delimiter,
    parse_rst_table_in_state,
    read_csv_files,
    read_csv_string,
    read_csv_url,
)

from .ast_builder import build_table_node, parse_xlink_columns_option
from .exporters import generate_exports, parse_export_formats
from .pipeline import PipelineOptions, run_pipeline

logger = logging.getLogger(__name__)


def _bool_option(argument: Optional[str]) -> bool:
    if argument is None or argument.strip() == "":
        return True
    val = argument.strip().lower()
    if val in ("true", "1", "yes", "on"):
        return True
    if val in ("false", "0", "no", "off"):
        return False
    raise ValueError(f"Expected boolean value ('true' or 'false'), got {argument!r}")


def _interactive_option(argument: Optional[str]) -> Any:
    if argument is None or argument.strip() == "":
        return True
    val = argument.strip().lower()
    if val in ("true", "1", "yes", "on"):
        return True
    if val in ("false", "0", "no", "off"):
        return False
    if val in ("sort", "filter"):
        return val
    raise ValueError(
        f":interactive: must be 'true', 'false', 'sort', or 'filter' (got {argument!r})"
    )


def _format_option(argument: Optional[str]) -> str:
    return directives.choice(
        argument,
        ("auto", "grid", "simple", "list", "csv", "tsv", "xlsx", "xlsm", "ods", "fods", "rst"),
    )


def _period_match_option(argument: Optional[str]) -> str:
    return directives.choice(argument, ("overlap", "within", "starts-in", "ends-in"))


def _unmerge_option(argument: Optional[str]) -> str:
    return directives.choice(argument, ("repeat", "empty"))


def _parse_widths_option(raw: Optional[str]) -> Tuple[Optional[str], Optional[List[int]]]:
    if not raw or not raw.strip():
        return None, None
    cleaned = raw.strip()
    lower = cleaned.lower()
    if lower in ("auto", "grid"):
        return lower, None
    tokens = [t for t in re.split(r"[\s,]+", cleaned) if t]
    widths: List[int] = []
    for tok in tokens:
        if not tok.isdigit() or int(tok) <= 0:
            raise ValueError(
                f":widths: must be 'auto', 'grid', or positive integers (got {raw!r})"
            )
        widths.append(int(tok))
    return "given", widths


def _split_paths_or_globs(raw: str) -> List[str]:
    return [t.strip() for t in re.split(r"[\s,]+", raw.strip()) if t.strip()]


def _resolve_file_specs(env: Any, raw_spec: str) -> List[Path]:
    doc_dir = Path(env.srcdir) / Path(env.docname).parent
    src_dir = Path(env.srcdir)

    specs = _split_paths_or_globs(raw_spec)
    resolved: List[Path] = []
    seen: set = set()

    for spec in specs:
        p = Path(spec)
        if p.is_absolute():
            matches = [Path(m).resolve() for m in sorted(glob.glob(str(p)))] or ([p] if p.is_file() else [])
        else:
            matches = []
            for base in (doc_dir, src_dir):
                pattern = str(base / spec)
                found = sorted(glob.glob(pattern))
                if found:
                    matches = [Path(m).resolve() for m in found]
                    break
        for m in matches:
            if m not in seen:
                seen.add(m)
                resolved.append(m)

    if not resolved:
        raise ValueError(
            f"Table file(s) not found: {raw_spec!r} "
            "(searched relative to document directory and source root)"
        )
    for path in resolved:
        env.note_dependency(str(path))
    return resolved


def _get_sphinx_app(env: Any) -> Any:
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return getattr(env, "app", None) or getattr(env, "_app", None)


class SmartTableDirective(Directive):
    """Unified ``.. smart-table::`` Sphinx directive."""

    has_content = True
    required_arguments = 0
    optional_arguments = 1
    final_argument_whitespace = True

    default_format: str = "auto"
    default_header_rows: Optional[int] = None

    option_spec = {
        # Source & format options
        "file": directives.unchanged,
        "url": directives.uri,
        "format": _format_option,
        "sheet": directives.unchanged,
        "cell-range": directives.unchanged,
        "evaluate-formulas": _bool_option,
        "header-rows": directives.nonnegative_int,
        "header": directives.unchanged,
        "stub-columns": directives.nonnegative_int,
        "delim": directives.unchanged,
        "quote": directives.unchanged,
        "escape": directives.unchanged,
        "keepspace": directives.flag,
        "encoding": directives.encoding,
        "literal-cells": directives.flag,
        "unmerge-fill": _unmerge_option,
        # Column projection & layout
        "columns": directives.unchanged,
        "widths": directives.unchanged,
        "width": directives.length_or_percentage_or_unitless,
        "align": lambda x: directives.choice(x, ("left", "center", "right")),
        "class": directives.class_option,
        "name": directives.unchanged,
        # Computation & sorting
        "compute": directives.unchanged,
        "sort-by": directives.unchanged,
        "sort-order": lambda x: directives.choice(x, ("asc", "desc")),
        # Filtering & time periods
        "filter": directives.unchanged,
        "tags": directives.unchanged,
        "tags-column": directives.unchanged,
        "query": directives.unchanged,
        "period": directives.unchanged,
        "start": directives.unchanged,
        "end": directives.unchanged,
        "start-column": directives.unchanged,
        "end-column": directives.unchanged,
        "date-column": directives.unchanged,
        "period-match": _period_match_option,
        "period-keep-undated": directives.flag,
        "resolve-period-cells": _bool_option,
        "calendar-file": directives.unchanged,
        # Totals / summary formulas
        "total-columns": directives.unchanged,
        "total-label": directives.unchanged,
        "total-label-column": directives.unchanged,
        "formulas": directives.unchanged,
        "summary-rows": directives.unchanged,
        # XLinks & theme-core tones
        "xlink-columns": directives.unchanged,
        "row-tone": directives.unchanged,
        "cell-tone": directives.unchanged,
        # HTML interactivity & export
        "interactive": _interactive_option,
        "export": directives.unchanged,
        "export-filename": directives.unchanged,
    }

    def run(self) -> List[nodes.Node]:
        env = self.state.document.settings.env
        try:
            return self._run(env)
        except Exception as exc:
            msg = f"doxtr-smart-table error: {exc}"
            err = self.state.document.reporter.error(msg, line=self.lineno)
            return [err]

    def _load_source_model(self, env: Any) -> TableModel:
        fmt = self.options.get("format", self.default_format)
        header_rows_opt = self.options.get("header-rows", self.default_header_rows)
        stub_columns = self.options.get("stub-columns", 0)
        keepspace = "keepspace" in self.options
        encoding = self.options.get("encoding", "utf-8-sig")
        quotechar = self.options.get("quote", '"')
        escapechar = self.options.get("escape")
        delim_opt = self.options.get("delim")
        header_opt = self.options.get("header")
        sheet = self.options.get("sheet")
        cell_range = self.options.get("cell-range")
        eval_formulas = self.options.get("evaluate-formulas", True)

        if "file" in self.options:
            paths = _resolve_file_specs(env, self.options["file"])
            if len(paths) > 1:
                eff_h = (0 if header_opt else 1) if header_rows_opt is None else header_rows_opt
                return read_csv_files(
                    paths,
                    encoding=encoding,
                    delimiter=delim_opt,
                    quotechar=quotechar,
                    escapechar=escapechar,
                    keepspace=keepspace,
                    header=header_opt,
                    header_rows=eff_h,
                )
            eff_h = header_rows_opt
            if eff_h is None and header_opt is not None:
                eff_h = 0
            model = load_table_from_file(
                paths[0],
                format=fmt,
                sheet=sheet,
                cell_range=cell_range,
                header_rows=eff_h,
                evaluate_formulas=eval_formulas,
                encoding=encoding,
                delimiter=delim_opt,
                quotechar=quotechar,
                escapechar=escapechar,
                keepspace=keepspace,
                header=header_opt,
                stub_columns=stub_columns,
            )
            return model

        if "url" in self.options:
            eff_h = (0 if header_opt else 1) if header_rows_opt is None else header_rows_opt
            return read_csv_url(
                self.options["url"],
                encoding=encoding,
                delimiter=parse_delimiter(delim_opt, default=","),
                quotechar=quotechar,
                escapechar=escapechar,
                keepspace=keepspace,
                header=header_opt,
                header_rows=eff_h,
            )

        lines = list(self.content)
        if not any(line.strip() for line in lines):
            raise ValueError(
                f".. {self.name}:: requires :file:, :url:, or an inline table body."
            )

        resolved_fmt = detect_rst_table_format(lines) if fmt == "auto" else fmt
        if resolved_fmt in ("grid", "simple", "list"):
            return parse_rst_table_in_state(
                lines,
                self.state,
                self.content_offset,
                format=resolved_fmt,
                header_rows=header_rows_opt,
                stub_columns=stub_columns,
                source_name=f"{env.docname}:{self.lineno}",
            )

        if resolved_fmt in ("csv", "tsv"):
            default_d = "\t" if resolved_fmt == "tsv" else ","
            delim = parse_delimiter(delim_opt, default=default_d)
            eff_h = (0 if header_opt else 1) if header_rows_opt is None else header_rows_opt
            return read_csv_string(
                "\n".join(lines),
                delimiter=delim,
                quotechar=quotechar,
                escapechar=escapechar,
                keepspace=keepspace,
                header=header_opt,
                header_rows=eff_h,
                source_format=resolved_fmt,
            )

        raise ValueError(f"Unsupported inline table format {resolved_fmt!r}")

    def _run(self, env: Any) -> List[nodes.Node]:
        config = env.config
        app = _get_sphinx_app(env)

        model = self._load_source_model(env)
        if self.arguments:
            model.title = self.arguments[0].strip()
        if "literal-cells" in self.options:
            model.literal_cells = True

        widths_mode, widths_list = _parse_widths_option(self.options.get("widths"))

        period_cfg = get_merged_period_config(config, prefix="doxtr_smart_table_")
        docdir = str(Path(env.docname).parent)

        def _note_dep(abspath: str) -> None:
            try:
                env.note_dependency(abspath)
            except Exception:
                pass

        period_ctx = make_resolution_context(
            today=datetime.date.today(),
            config=period_cfg,
            srcdir=str(env.srcdir),
            docdir=docdir,
            note_dependency=_note_dep,
            load_calendar=default_calendar_loader,
        )

        custom_funcs = get_merged_query_functions(
            config, extra_attr="doxtr_smart_table_functions"
        )
        cal_files = (
            _split_paths_or_globs(self.options["calendar-file"])
            if "calendar-file" in self.options
            else []
        )

        opts = PipelineOptions(
            unmerge_fill=self.options.get("unmerge-fill", "repeat"),
            resolve_period_cells=self.options.get("resolve-period-cells", True),
            calendar_files=cal_files,
            compute=self.options.get("compute"),
            filter_expr=self.options.get("filter"),
            tags_expr=self.options.get("tags"),
            tags_column=self.options.get("tags-column"),
            query_expr=self.options.get("query"),
            query_fail_open=bool(getattr(config, "doxtr_smart_table_query_fail_open", False)),
            period_opt=self.options.get("period"),
            start_opt=self.options.get("start"),
            end_opt=self.options.get("end"),
            start_column=self.options.get("start-column"),
            end_column=self.options.get("end-column"),
            date_column=self.options.get("date-column"),
            period_match=self.options.get("period-match", "overlap"),
            period_keep_undated="period-keep-undated" in self.options,
            sort_by=self.options.get("sort-by"),
            sort_order=self.options.get("sort-order", "asc"),
            total_columns=self.options.get("total-columns"),
            total_label=self.options.get("total-label", "Total"),
            total_label_column=self.options.get("total-label-column", "0"),
            formulas=self.options.get("formulas"),
            summary_rows=self.options.get("summary-rows"),
            columns=self.options.get("columns"),
            row_tone=self.options.get("row-tone"),
            cell_tone=self.options.get("cell-tone"),
            widths_list=widths_list,
            custom_functions=custom_funcs,
        )

        res = run_pipeline(model, opts, period_ctx)
        for warn in res.warnings:
            logger.warning(f"[doxtr-smart-table] {warn}", location=(env.docname, self.lineno))

        serial = env.new_serialno("doxtr-smart-table")
        table_id = f"{Path(env.docname).stem}-{serial}"

        default_exports = getattr(config, "doxtr_smart_table_export", []) or []
        export_formats = parse_export_formats(self.options.get("export"), default_exports)
        export_stem = self.options.get("export-filename") or (
            f"{model.title}-{serial}" if model.title else f"{env.docname.replace('/', '-')}-table-{serial}"
        )
        exports_meta = generate_exports(
            res.model,
            export_formats,
            export_stem,
            app=app,
            env=env,
        )

        xlink_cols = parse_xlink_columns_option(
            self.options.get("xlink-columns"),
            res.model.header_names,
        )

        interactive = self.options.get(
            "interactive",
            getattr(config, "doxtr_smart_table_interactive", True),
        )

        table_node = build_table_node(
            res.model,
            state=self.state,
            app=app,
            table_id=table_id,
            user_classes=self.options.get("class", []),
            align=self.options.get("align"),
            width=self.options.get("width"),
            widths_mode=widths_mode,
            xlink_col_indices=xlink_cols,
            interactive_mode=interactive,
            exports_meta=exports_meta,
            source_name=f"{env.docname}:{self.lineno}",
        )
        self.add_name(table_node)
        return [table_node]


class SmartTableCsvDirective(SmartTableDirective):
    """``.. smart-table-csv::`` directive defaulting to CSV format."""

    default_format = "csv"


class SmartTableListDirective(SmartTableDirective):
    """``.. smart-table-list::`` directive defaulting to RST list-table format."""

    default_format = "list"


class SmartTableSheetDirective(SmartTableDirective):
    """``.. smart-table-sheet::`` directive for spreadsheet files."""

    default_format = "auto"


class CSVTableWithTotalCompatDirective(SmartTableCsvDirective):
    """Backward-compatible ``.. csv-table-with-total::`` replacement for ``doxtr-dynacsv``."""

    default_format = "csv"
    default_header_rows = 0
