"""Docutils ``nodes.table`` AST builder for ``doxtr-smart-table``."""

from __future__ import annotations

import copy
import logging
from typing import Any, Dict, List, Optional, Sequence, Set

from docutils import nodes
from docutils.statemachine import ViewList

from doxtr_data_core.links import XLinkResolver
from doxtr_data_core.model import Cell, Row, TableModel, resolve_column_index

logger = logging.getLogger(__name__)


def _resolve_xlink_node_class():
    try:
        from doxtr_xlink import xlink_reference
        return xlink_reference
    except ImportError:
        return None


def _parse_rst_into_entry(
    state: Any,
    text: str,
    entry: nodes.entry,
    source_name: str,
) -> None:
    if not text:
        return
    vl = ViewList()
    for idx, line in enumerate(text.splitlines()):
        vl.append(line, source_name, idx)
    state.nested_parse(vl, 0, entry)


def _wrap_summary_strong(entry: nodes.entry) -> None:
    """Ensure summary-row entry text renders bold across all Sphinx builders."""
    for child in entry.children:
        if isinstance(child, nodes.paragraph):
            already_strong = (
                len(child.children) == 1 and isinstance(child.children[0], nodes.strong)
            )
            if not already_strong and child.children:
                strong = nodes.strong()
                for gchild in list(child.children):
                    strong += gchild
                del child[:]
                child += strong


def _render_xlink_column_cell(
    raw: str,
    entry: nodes.entry,
    resolver: Optional[XLinkResolver],
    app: Any,
    state: Any,
    source_name: str,
    *,
    is_summary: bool,
) -> None:
    text = (raw or "").strip()
    if not text:
        return

    # If author already wrote explicit :xlink:`...` or RST markup, parse as RST
    if ":xlink:`" in text or "xlink:`" in text:
        _parse_rst_into_entry(state, text, entry, source_name)
        return

    if resolver is not None:
        resolved = resolver.resolve_id(text)
        if resolved is not None:
            url, title = resolved
            label = title or url
            config = getattr(getattr(app, "env", None), "config", None)
            builder_name = getattr(getattr(app, "builder", None), "name", "")
            show_icon = bool(getattr(config, "xlink_render_link_icon", True))
            latex_style = getattr(config, "xlink_latex_show_urls", "no")

            p = nodes.paragraph()
            if show_icon and builder_name == "html":
                icon = nodes.inline(
                    classes=["xlink-icon", "fa-solid", "fa-arrow-up-right-from-square"]
                )
                icon += nodes.Text(" ")
                p += icon

            xlink_cls = _resolve_xlink_node_class()
            if xlink_cls is not None:
                ref_node = xlink_cls("", label, refuri=url, classes=["xlink-link"], target="_blank")
                ref_node["xlink_latex_style"] = latex_style
            else:
                ref_node = nodes.reference("", label, refuri=url, classes=["xlink-link"], target="_blank")

            if is_summary:
                strong = nodes.strong()
                strong += ref_node
                p += strong
            else:
                p += ref_node
            entry += p
            return

    _parse_rst_into_entry(state, text, entry, source_name)


def parse_xlink_columns_option(
    raw: Optional[str],
    header_names: List[str],
) -> Set[int]:
    """Resolve ``:xlink-columns:`` (comma-separated indices or names) into column indices."""
    if not raw or not raw.strip():
        return set()
    indices: Set[int] = set()
    for part in raw.split(","):
        tok = part.strip()
        if not tok:
            continue
        indices.add(resolve_column_index(tok, header_names))
    return indices


def build_table_node(
    model: TableModel,
    *,
    state: Any,
    app: Any,
    table_id: str,
    user_classes: Sequence[str] = (),
    align: Optional[str] = None,
    width: Optional[str] = None,
    widths_mode: Optional[str] = None,
    xlink_col_indices: Set[int] = frozenset(),
    interactive_mode: Any = True,
    exports_meta: Sequence[Dict[str, str]] = (),
    source_name: str = "<smart-table>",
) -> nodes.table:
    """Build a clean, unwrapped docutils ``nodes.table`` from *model*."""
    model.ensure_rectangular()
    ncols = model.num_cols

    table = nodes.table()
    classes = list(table.get("classes", []))
    classes.append("doxtr-smart-table")
    for cls in user_classes:
        if cls not in classes:
            classes.append(cls)

    if widths_mode == "auto":
        if "colwidths-auto" not in classes:
            classes.append("colwidths-auto")
    elif model.col_widths is not None:
        if "colwidths-given" not in classes:
            classes.append("colwidths-given")
    else:
        if "colwidths-auto" not in classes:
            classes.append("colwidths-auto")
    table["classes"] = classes

    if align:
        table["align"] = align
    if width:
        table["width"] = width

    if model.title:
        table += nodes.title("", model.title)

    # Store strictly pickle-safe metadata on the table node for PostTransforms
    table["doxtr_smart_table_meta"] = {
        "table_id": str(table_id),
        "interactive": interactive_mode,
        "exports": [dict(e) for e in exports_meta],
        "summary_count": len(model.summary_rows),
        "body_count": len(model.rows),
    }

    if ncols == 0:
        tgroup = nodes.tgroup(cols=1)
        tgroup += nodes.colspec(colwidth=100)
        tbody = nodes.tbody()
        empty_row = nodes.row()
        empty_row += nodes.entry()
        tbody += empty_row
        tgroup += tbody
        table += tgroup
        return table

    tgroup = nodes.tgroup(cols=ncols)
    table += tgroup

    equal_width = max(1, round(100 / ncols))
    for idx in range(ncols):
        colspec = nodes.colspec()
        if model.col_widths is not None and idx < len(model.col_widths):
            colspec["colwidth"] = model.col_widths[idx]
        else:
            colspec["colwidth"] = equal_width
        if idx < model.stub_columns:
            colspec["stub"] = 1
        tgroup += colspec

    resolver = XLinkResolver(app, warned_env_key="_doxtr_smart_table_warned") if xlink_col_indices and app is not None else None

    def _build_row_node(row: Row, *, is_header: bool) -> nodes.row:
        rnode = nodes.row()
        rclasses = list(rnode.get("classes", []))
        for cls in row.classes:
            if cls not in rclasses:
                rclasses.append(cls)
        if row.is_summary and "doxtr-smart-table-summary" not in rclasses:
            rclasses.append("doxtr-smart-table-summary")
        if row.tone:
            tcls = f"doxtr-tone-{row.tone}"
            if tcls not in rclasses:
                rclasses.append(tcls)
        if rclasses:
            rnode["classes"] = rclasses

        for col_idx, cell in enumerate(row.cells):
            if cell.is_covered:
                continue
            entry = nodes.entry()
            if cell.colspan > 1:
                entry["morecols"] = cell.colspan - 1
            if cell.rowspan > 1:
                entry["morerows"] = cell.rowspan - 1
            if cell.align:
                entry["align"] = cell.align
            eclasses = list(entry.get("classes", []))
            if cell.tone:
                eclasses.append(f"doxtr-tone-{cell.tone}")
            elif row.tone and not is_header:
                # Propagate row tone marker for simpler cell styling across backends
                eclasses.append(f"doxtr-row-tone-{row.tone}")
            if row.is_summary:
                eclasses.append("doxtr-smart-table-summary-cell")
            if eclasses:
                entry["classes"] = eclasses

            if not is_header and col_idx in xlink_col_indices:
                _render_xlink_column_cell(
                    cell.raw,
                    entry,
                    resolver,
                    app,
                    state,
                    source_name,
                    is_summary=row.is_summary,
                )
            elif cell.nodes is not None:
                for preserved in cell.nodes:
                    entry += (preserved.deepcopy() if hasattr(preserved, "deepcopy") else copy.deepcopy(preserved))
            elif model.literal_cells:
                if cell.raw:
                    entry += nodes.paragraph("", cell.raw)
            else:
                _parse_rst_into_entry(state, cell.raw, entry, source_name)

            if row.is_summary:
                _wrap_summary_strong(entry)

            rnode += entry
        return rnode

    if model.headers:
        thead = nodes.thead()
        for hrow in model.headers:
            thead += _build_row_node(hrow, is_header=True)
        tgroup += thead

    tbody = nodes.tbody()
    for brow in model.rows:
        tbody += _build_row_node(brow, is_header=False)
    for srow in model.summary_rows:
        tbody += _build_row_node(srow, is_header=False)

    # Ensure tbody always has at least one row so LaTeX/Confluence writers stay valid
    if not model.rows and not model.summary_rows:
        empty_row = nodes.row(classes=["doxtr-smart-table-empty"])
        first_entry = nodes.entry(morecols=ncols - 1) if ncols > 1 else nodes.entry()
        first_entry += nodes.paragraph("", "No matching rows.")
        empty_row += first_entry
        tbody += empty_row

    tgroup += tbody
    return table
