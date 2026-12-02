"""Export file generators (CSV, XLSX, ODS) for ``doxtr-smart-table``."""

from __future__ import annotations

import csv
import datetime
import os
import re
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from doxtr_data_core.model import Cell, TableModel
from doxtr_data_core.query import parse_number

from .theme_adapter import resolve_palette_context

EXPORT_DIR_NAME = "_smart_table_exports"
SUPPORTED_EXPORT_FORMATS = ("csv", "xlsx", "ods")
_SAFE_STEM_RE = re.compile(r"[^a-zA-Z0-9._-]+")


def sanitize_export_stem(stem: str) -> str:
    cleaned = _SAFE_STEM_RE.sub("-", (stem or "smart-table").strip()).strip("-.")
    return cleaned or "smart-table"


def parse_export_formats(raw: Optional[str], default: Sequence[str] = ()) -> List[str]:
    """Parse ``:export:`` option or global default into a deduplicated list of formats."""
    if raw is None:
        items = list(default)
    else:
        txt = raw.strip()
        if not txt or txt.lower() in ("none", "off", "false", "0"):
            return []
        if txt.lower() == "all":
            return list(SUPPORTED_EXPORT_FORMATS)
        items = [t.strip().lower() for t in txt.split(",") if t.strip()]

    out: List[str] = []
    for item in items:
        if item == "all":
            for fmt in SUPPORTED_EXPORT_FORMATS:
                if fmt not in out:
                    out.append(fmt)
            continue
        if item in ("none", "off", "false", "0"):
            return []
        if item not in SUPPORTED_EXPORT_FORMATS:
            raise ValueError(
                f"Unsupported :export: format {item!r}; expected one of "
                f"{SUPPORTED_EXPORT_FORMATS}, 'all', or 'none'"
            )
        if item not in out:
            out.append(item)
    return out


def _visible_cells(cells: Sequence[Cell]) -> List[Cell]:
    return list(cells)


def write_csv_export(model: TableModel, path: Path, *, bom: bool = False) -> Path:
    """Write *model* (headers + body + summary rows) to a UTF-8 CSV file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    encoding = "utf-8-sig" if bom else "utf-8"
    with open(path, "w", newline="", encoding=encoding) as fh:
        writer = csv.writer(fh)
        for row in (*model.headers, *model.rows, *model.summary_rows):
            writer.writerow([c.raw for c in _visible_cells(row.cells)])
    return path


def _excel_cell_value(cell: Cell) -> Any:
    if isinstance(cell.value, (datetime.date, datetime.datetime, bool, int, float)):
        return cell.value
    if cell.is_summary:
        n = parse_number(cell.raw)
        if n is not None and not str(cell.raw).strip().endswith("%"):
            return int(n) if n.is_integer() else n
    return cell.raw


def write_xlsx_export(
    model: TableModel,
    path: Path,
    *,
    palette_ctx: Optional[Dict[str, Any]] = None,
) -> Path:
    """Write *model* to a styled ``.xlsx`` workbook using ``openpyxl``."""
    import openpyxl
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    path.parent.mkdir(parents=True, exist_ok=True)
    palette = (palette_ctx or {}).get("palette") or {}
    primary_hex = palette.get("primary", "#183060").lstrip("#")
    summary_hex = (palette_ctx or {}).get("summary_bg", "#EEF2F7").lstrip("#")

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Table"

    header_fill = PatternFill(start_color=primary_hex, end_color=primary_hex, fill_type="solid")
    header_font = Font(bold=True, color="FFFFFF")
    summary_fill = PatternFill(start_color=summary_hex, end_color=summary_hex, fill_type="solid")
    summary_font = Font(bold=True)
    summary_border = Border(top=Side(style="thin", color=primary_hex))

    row_cursor = 1

    # Headers
    for hrow in model.headers:
        for col_idx, cell in enumerate(hrow.cells, start=1):
            if cell.is_covered:
                continue
            xl_cell = ws.cell(row=row_cursor, column=col_idx, value=cell.raw)
            xl_cell.fill = header_fill
            xl_cell.font = header_font
            xl_cell.alignment = Alignment(vertical="center")
            if cell.colspan > 1 or cell.rowspan > 1:
                ws.merge_cells(
                    start_row=row_cursor,
                    start_column=col_idx,
                    end_row=row_cursor + cell.rowspan - 1,
                    end_column=col_idx + cell.colspan - 1,
                )
        row_cursor += 1

    # Body rows
    body_start_row = row_cursor
    for brow in model.rows:
        for col_idx, cell in enumerate(brow.cells, start=1):
            if cell.is_covered:
                continue
            val = _excel_cell_value(cell)
            xl_cell = ws.cell(row=row_cursor, column=col_idx, value=val)
            xl_cell.alignment = Alignment(vertical="top")
            if cell.colspan > 1 or cell.rowspan > 1:
                ws.merge_cells(
                    start_row=row_cursor,
                    start_column=col_idx,
                    end_row=row_cursor + cell.rowspan - 1,
                    end_column=col_idx + cell.colspan - 1,
                )
        row_cursor += 1

    # Summary rows
    for srow in model.summary_rows:
        for col_idx, cell in enumerate(srow.cells, start=1):
            val = _excel_cell_value(cell)
            xl_cell = ws.cell(row=row_cursor, column=col_idx, value=val)
            xl_cell.fill = summary_fill
            xl_cell.font = summary_font
            xl_cell.border = summary_border
        row_cursor += 1

    # Auto-fit column widths reasonably
    ncols = model.num_cols
    for col_idx in range(1, ncols + 1):
        max_len = 8
        for r in range(1, row_cursor):
            v = ws.cell(row=r, column=col_idx).value
            if v is not None:
                max_len = max(max_len, len(str(v)))
        ws.column_dimensions[get_column_letter(col_idx)].width = min(max_len + 4, 48)

    if model.headers and body_start_row > 1:
        ws.freeze_panes = ws.cell(row=body_start_row, column=1)

    wb.save(path)
    wb.close()
    return path


def write_ods_export(model: TableModel, path: Path) -> Path:
    """Write *model* to an ``.ods`` OpenDocument Spreadsheet via ``odfpy``."""
    from odf.opendocument import OpenDocumentSpreadsheet
    from odf.table import CoveredTableCell, Table, TableCell, TableRow
    from odf.text import P

    path.parent.mkdir(parents=True, exist_ok=True)
    doc = OpenDocumentSpreadsheet()
    table = Table(name="Table")

    for row in (*model.headers, *model.rows, *model.summary_rows):
        tr = TableRow()
        for cell in row.cells:
            if cell.is_covered:
                tr.addElement(CoveredTableCell())
                continue
            span_attrs: Dict[str, str] = {}
            if cell.colspan > 1:
                span_attrs["numbercolumnsspanned"] = str(cell.colspan)
            if cell.rowspan > 1:
                span_attrs["numberrowsspanned"] = str(cell.rowspan)

            num_val = None
            if not cell.is_header:
                if isinstance(cell.value, (int, float)) and not isinstance(cell.value, bool):
                    num_val = float(cell.value)
                elif cell.is_summary:
                    n = parse_number(cell.raw)
                    if n is not None and not str(cell.raw).strip().endswith("%"):
                        num_val = n

            if num_val is not None:
                tc = TableCell(valuetype="float", value=str(num_val), **span_attrs)
                tc.addElement(P(text=cell.raw))
            else:
                tc = TableCell(valuetype="string", **span_attrs)
                tc.addElement(P(text=cell.raw))
            tr.addElement(tc)
        table.addElement(tr)

    doc.spreadsheet.addElement(table)
    doc.save(str(path))
    return path


def generate_exports(
    model: TableModel,
    formats: Sequence[str],
    stem: str,
    *,
    app: Any,
    env: Any,
) -> List[Dict[str, str]]:
    """Generate requested export files inside ``doctreedir`` and track on *env*."""
    if not formats:
        return []

    doctreedir = Path(getattr(app, "doctreedir", getattr(env, "doctreedir", ".")))
    cache_dir = doctreedir / "_doxtr_smart_table_exports"
    cache_dir.mkdir(parents=True, exist_ok=True)

    if not hasattr(env, "_doxtr_smart_table_exports"):
        env._doxtr_smart_table_exports = {}

    safe_stem = sanitize_export_stem(stem)
    palette_ctx = resolve_palette_context(env.config)
    csv_bom = bool(getattr(env.config, "doxtr_smart_table_csv_bom", False))

    generated: List[Dict[str, str]] = []
    for fmt in formats:
        filename = f"{safe_stem}.{fmt}"
        out_path = cache_dir / filename
        if fmt == "csv":
            write_csv_export(model, out_path, bom=csv_bom)
        elif fmt == "xlsx":
            write_xlsx_export(model, out_path, palette_ctx=palette_ctx)
        elif fmt == "ods":
            write_ods_export(model, out_path)
        env._doxtr_smart_table_exports[filename] = str(out_path)
        generated.append({"format": fmt, "filename": filename})

    return generated


def copy_exports_to_outdir(app: Any, *args: Any) -> None:
    """Copy cached export files into ``app.outdir / _smart_table_exports``."""
    builder = getattr(app, "builder", None)
    if builder is None:
        return
    bname = getattr(builder, "name", "")
    if bname not in (
        "html",
        "dirhtml",
        "singlehtml",
        "readthedocs",
        "confluence",
        "singleconfluence",
    ):
        return

    env = getattr(app, "env", None)
    if env is None:
        return
    exports_map: Dict[str, str] = getattr(env, "_doxtr_smart_table_exports", {}) or {}
    if not exports_map:
        return

    dest_dir = Path(app.outdir) / EXPORT_DIR_NAME
    dest_dir.mkdir(parents=True, exist_ok=True)
    for filename, src_str in exports_map.items():
        src = Path(src_str)
        if src.is_file():
            shutil.copy2(src, dest_dir / filename)
