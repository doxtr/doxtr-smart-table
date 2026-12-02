"""9-stage table transformation pipeline for ``doxtr-smart-table``."""

from __future__ import annotations

import datetime
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from doxtr_data_core.model import (
    VALID_TONES,
    Cell,
    Row,
    TableModel,
    resolve_column_index,
    slugify_header,
    unmerge_table,
)
from doxtr_data_core.periods import (
    PeriodExprError,
    ResolutionContext,
    RowWindowError,
    build_period_name_index,
    needs_computation,
    resolve_filter_window,
    resolve_row_window,
    window_matches,
)
from doxtr_data_core.query import QueryError, evaluate_expr, parse_number, safe_match
from doxtr_data_core.tags import (
    FilterExprError,
    matches_boolean_filter,
    parse_boolean_filter,
    parse_row_tags,
)

from .formulas import (
    build_formula_context,
    evaluate_formula,
    format_formula_result,
    parse_assignments,
    parse_summary_rows,
    split_top_level,
)

_START_ALIASES = ("start", "start_date", "start date", "from", "begin")
_END_ALIASES = ("end", "end_date", "end date", "to", "until")
_DATE_ALIASES = ("date", "due", "due_date", "due date")
_NAME_ALIASES = ("name", "period", "task", "deliverable", "title", "id")
_TAG_ALIASES = ("tags", "tag", "labels", "label")

_TONE_IF_RE = re.compile(r"^(?P<left>.+?)\s+if\s+(?P<cond>.+)$", re.IGNORECASE)


@dataclass
class PipelineOptions:
    """Normalized options controlling the smart-table transformation pipeline."""

    unmerge_fill: str = "repeat"
    resolve_period_cells: bool = True
    calendar_files: List[str] = field(default_factory=list)
    compute: Optional[str] = None
    filter_expr: Optional[str] = None
    tags_expr: Optional[str] = None
    tags_column: Optional[str] = None
    query_expr: Optional[str] = None
    query_fail_open: bool = False
    period_opt: Optional[str] = None
    start_opt: Optional[str] = None
    end_opt: Optional[str] = None
    start_column: Optional[str] = None
    end_column: Optional[str] = None
    date_column: Optional[str] = None
    period_match: str = "overlap"
    period_keep_undated: bool = False
    sort_by: Optional[str] = None
    sort_order: str = "asc"
    total_columns: Optional[str] = None
    total_label: str = "Total"
    total_label_column: str = "0"
    formulas: Optional[str] = None
    summary_rows: Optional[str] = None
    columns: Optional[str] = None
    row_tone: Optional[str] = None
    cell_tone: Optional[str] = None
    widths_list: Optional[List[int]] = None
    custom_functions: Dict[str, Callable] = field(default_factory=dict)


@dataclass
class PipelineResult:
    """Result returned by :func:`run_pipeline`."""

    model: TableModel
    warnings: List[str] = field(default_factory=list)
    total_body_count: int = 0
    filtered_out_count: int = 0
    had_merges_unmerged: bool = False


def _find_optional_column(
    header_names: List[str],
    explicit: Optional[str],
    aliases: Sequence[str],
    *,
    required_label: Optional[str] = None,
) -> Optional[int]:
    if explicit is not None and str(explicit).strip() != "":
        return resolve_column_index(explicit, header_names)
    lower_map = {h.strip().lower(): i for i, h in enumerate(header_names)}
    for alias in aliases:
        if alias in lower_map:
            return lower_map[alias]
    if required_label:
        raise ValueError(
            f"Could not find {required_label} column (tried {list(aliases)}); "
            f"available columns: {header_names}"
        )
    return None


def _parse_iso_date(cell: Cell) -> Optional[datetime.date]:
    if isinstance(cell.value, datetime.datetime):
        return cell.value.date()
    if isinstance(cell.value, datetime.date):
        return cell.value
    raw = (cell.raw or "").strip()
    if not raw:
        return None
    try:
        return datetime.date.fromisoformat(raw[:10] if len(raw) > 10 and "T" in raw else raw)
    except ValueError:
        return None


def _safe_concat(*args: Any) -> str:
    return "".join("" if a is None else str(a) for a in args)


def _safe_fmt_num(val: Any, decimals: int = 2, prefix: str = "", suffix: str = "") -> str:
    n = parse_number(val) if not isinstance(val, (int, float)) else float(val)
    if n is None:
        return ""
    if int(decimals) == 0:
        return f"{prefix}{int(round(n))}{suffix}"
    return f"{prefix}{n:.{int(decimals)}f}{suffix}"


def _build_row_namespace(
    row: Row,
    row_index: int,
    header_names: List[str],
    extra_functions: Dict[str, Callable],
) -> Dict[str, Any]:
    cells = row.cells

    def _idx(ref: Any) -> int:
        return resolve_column_index(ref, header_names)

    def cell_fn(ref: Any) -> str:
        i = _idx(ref)
        return cells[i].raw if i < len(cells) else ""

    def val_fn(ref: Any) -> Optional[float]:
        i = _idx(ref)
        return parse_number(cells[i].raw) if i < len(cells) else None

    def num_val_fn(ref: Any) -> float:
        res = val_fn(ref)
        return 0.0 if res is None else res

    def tags_fn(ref: Any = None) -> set:
        if ref is None:
            idx = _find_optional_column(header_names, None, _TAG_ALIASES)
            if idx is None:
                return set()
        else:
            idx = _idx(ref)
        raw = cells[idx].raw if idx < len(cells) else ""
        return set(parse_row_tags(raw))

    def date_fn(ref: Any) -> Optional[datetime.date]:
        if isinstance(ref, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", ref.strip()):
            return datetime.date.fromisoformat(ref.strip())
        i = _idx(ref)
        return _parse_iso_date(cells[i]) if i < len(cells) else None

    ns: Dict[str, Any] = {
        "row_index": row_index,
        "cell": cell_fn,
        "val": val_fn,
        "num_val": num_val_fn,
        "tags": tags_fn,
        "date": date_fn,
        "match": safe_match,
        "lower": lambda s: ("" if s is None else str(s)).lower(),
        "upper": lambda s: ("" if s is None else str(s)).upper(),
        "strip": lambda s: ("" if s is None else str(s)).strip(),
        "replace": lambda s, old, new: ("" if s is None else str(s)).replace(str(old), str(new)),
        "concat": _safe_concat,
        "fmt_num": _safe_fmt_num,
        "round": round,
        "abs": abs,
        "min": min,
        "max": max,
        "len": len,
        "int": int,
        "float": float,
        "str": str,
        "bool": bool,
        "any": any,
        "all": all,
        "set": set,
        "True": True,
        "False": False,
        "None": None,
    }

    # Bind slugified column names (and raw names if valid identifiers) to raw strings
    seen_slugs: set = set()
    for i, hdr in enumerate(header_names):
        raw_str = cells[i].raw if i < len(cells) else ""
        slug = slugify_header(hdr)
        if slug not in ns and slug not in seen_slugs:
            ns[slug] = raw_str
            seen_slugs.add(slug)
        if hdr.isidentifier() and hdr not in ns:
            ns[hdr] = raw_str

    if extra_functions:
        ns.update(extra_functions)
    return ns


def _parse_filter_predicates(raw: str) -> List[Tuple[str, bool, str]]:
    """Parse ``Col=expr`` or ``Col!=expr`` predicates separated by commas/newlines."""
    predicates: List[Tuple[str, bool, str]] = []
    for part in split_top_level(raw):
        cleaned = part.strip()
        if not cleaned:
            continue
        if "!=" in cleaned:
            col_ref, expr = cleaned.split("!=", 1)
            negate = True
        elif "=" in cleaned:
            col_ref, expr = cleaned.split("=", 1)
            negate = False
        else:
            raise ValueError(
                f"Invalid :filter: predicate {cleaned!r}; expected 'Column=expression' or 'Column!=expression'"
            )
        col_ref = col_ref.strip()
        expr = expr.strip()
        if not col_ref or not expr:
            raise ValueError(f"Invalid :filter: predicate {cleaned!r}")
        predicates.append((col_ref, negate, expr))
    return predicates


def _parse_column_specs(raw: str, header_names: List[str]) -> Tuple[List[int], Dict[int, str]]:
    """Parse ``:columns:`` projection, exclusion (``!Col``), and ``as`` rename rules."""
    tokens = [t.strip() for t in split_top_level(raw, delimiters=(",",)) if t.strip()]
    if not tokens:
        return list(range(len(header_names))), {}

    is_exclude = [t.startswith("!") for t in tokens]
    if any(is_exclude) and not all(is_exclude):
        raise ValueError(
            "Cannot mix '!Column' exclusions with positive column selections in :columns:"
        )

    if all(is_exclude):
        excluded = {
            resolve_column_index(t[1:].strip(), header_names)
            for t in tokens
        }
        return [i for i in range(len(header_names)) if i not in excluded], {}

    indices: List[int] = []
    renames: Dict[int, str] = {}
    for tok in tokens:
        m = re.match(r"^(?P<src>.+?)\s+as\s+(?P<dst>.+)$", tok, re.IGNORECASE)
        if m:
            src_ref = m.group("src").strip()
            dst_name = m.group("dst").strip()
        else:
            src_ref = tok
            dst_name = None
        idx = resolve_column_index(src_ref, header_names)
        indices.append(idx)
        if dst_name is not None:
            renames[len(indices) - 1] = dst_name
    return indices, renames


def _sort_key_for_value(cell: Cell) -> Tuple[int, Any]:
    raw = (cell.raw or "").strip()
    if not raw:
        return (9, "")
    d = _parse_iso_date(cell)
    if d is not None:
        return (0, d.toordinal())
    n = parse_number(raw)
    if n is not None:
        return (1, n)
    return (2, raw.lower())


def _parse_row_tone_rules(raw: str) -> List[Tuple[str, str]]:
    rules: List[Tuple[str, str]] = []
    for part in split_top_level(raw):
        cleaned = part.strip()
        if not cleaned:
            continue
        m = _TONE_IF_RE.match(cleaned)
        if not m:
            raise ValueError(
                f"Invalid :row-tone: rule {cleaned!r}; expected '<tone> if <expression>'"
            )
        tone = m.group("left").strip().lower()
        cond = m.group("cond").strip()
        if tone not in VALID_TONES:
            raise ValueError(
                f"Unknown tone {tone!r}; expected one of {sorted(VALID_TONES)}"
            )
        rules.append((tone, cond))
    return rules


def _parse_cell_tone_rules(raw: str, header_names: List[str]) -> List[Tuple[int, str, str]]:
    rules: List[Tuple[int, str, str]] = []
    for part in split_top_level(raw):
        cleaned = part.strip()
        if not cleaned:
            continue
        m = _TONE_IF_RE.match(cleaned)
        if not m:
            raise ValueError(
                f"Invalid :cell-tone: rule {cleaned!r}; expected '<Column>:<tone> if <expression>'"
            )
        left = m.group("left").strip()
        cond = m.group("cond").strip()
        if ":" not in left:
            raise ValueError(
                f"Invalid :cell-tone: target {left!r}; expected '<Column>:<tone>'"
            )
        col_ref, tone = left.rsplit(":", 1)
        tone = tone.strip().lower()
        if tone not in VALID_TONES:
            raise ValueError(
                f"Unknown tone {tone!r}; expected one of {sorted(VALID_TONES)}"
            )
        col_idx = resolve_column_index(col_ref.strip(), header_names)
        rules.append((col_idx, tone, cond))
    return rules


def run_pipeline(
    input_model: TableModel,
    opts: PipelineOptions,
    period_ctx: ResolutionContext,
) -> PipelineResult:
    """Execute the full 9-stage smart-table pipeline on *input_model*."""
    warnings: List[str] = []
    model = input_model
    model.ensure_rectangular()

    # 1. Structural / filter / sort guard for merged cells
    needs_unmerge = bool(
        opts.filter_expr
        or opts.tags_expr
        or opts.query_expr
        or opts.period_opt
        or opts.start_opt
        or opts.end_opt
        or opts.sort_by
        or opts.columns
        or opts.compute
    )
    had_merges_unmerged = False
    if model.has_merges and needs_unmerge:
        model = unmerge_table(model, opts.unmerge_fill)
        had_merges_unmerged = True

    total_body_count = len(model.rows)
    header_names = model.header_names

    # 2. Resolve date / @<period> cells
    start_idx = _find_optional_column(model.header_names, opts.start_column, _START_ALIASES)
    end_idx = _find_optional_column(model.header_names, opts.end_column, _END_ALIASES)
    date_idx = _find_optional_column(model.header_names, opts.date_column, _DATE_ALIASES)
    name_idx = _find_optional_column(model.header_names, None, _NAME_ALIASES)

    def _collect_inline_period_rows() -> List[Tuple[str, datetime.date, datetime.date]]:
        extra: List[Tuple[str, datetime.date, datetime.date]] = []
        if name_idx is None:
            return extra
        for row in model.rows:
            r_name = row.cells[name_idx].raw.strip() if name_idx < len(row.cells) else ""
            if not r_name:
                continue
            s_d = _parse_iso_date(row.cells[start_idx]) if start_idx is not None else None
            e_d = _parse_iso_date(row.cells[end_idx]) if end_idx is not None else None
            if s_d is None and e_d is None and date_idx is not None:
                s_d = e_d = _parse_iso_date(row.cells[date_idx])
            if s_d is not None and e_d is not None:
                extra.append((r_name, s_d, e_d))
        return extra

    period_name_index: Optional[Dict[str, Tuple[datetime.date, datetime.date]]] = None

    def _get_name_index() -> Dict[str, Tuple[datetime.date, datetime.date]]:
        nonlocal period_name_index
        if period_name_index is None:
            period_name_index = build_period_name_index(
                period_ctx,
                extra_rows=_collect_inline_period_rows(),
                extra_files=opts.calendar_files,
                warn=warnings.append,
            )
        return period_name_index

    if opts.resolve_period_cells and (start_idx is not None or end_idx is not None or date_idx is not None):
        n_idx_map: Optional[Dict[str, Tuple[datetime.date, datetime.date]]] = None

        def _name_lookup(tok: str):
            nonlocal n_idx_map
            if n_idx_map is None:
                n_idx_map = _get_name_index()
            return n_idx_map.get(tok.strip().lower())

        for row in model.rows:
            if start_idx is not None and end_idx is not None:
                sc = row.cells[start_idx].raw
                ec = row.cells[end_idx].raw
                if needs_computation(sc) or needs_computation(ec):
                    try:
                        ns, ne = resolve_row_window(
                            sc, ec, period_ctx, name_lookup=_name_lookup, warn=warnings.append
                        )
                    except (PeriodExprError, RowWindowError, ValueError) as exc:
                        raise ValueError(f"Period reference error in row {row.source_index + 1}: {exc}") from exc
                    if ns != sc:
                        row.cells[start_idx] = Cell(raw=ns, value=datetime.date.fromisoformat(ns))
                    if ne != ec:
                        row.cells[end_idx] = Cell(raw=ne, value=datetime.date.fromisoformat(ne))
            elif start_idx is not None:
                sc = row.cells[start_idx].raw
                if needs_computation(sc):
                    ns, _ = resolve_row_window(sc, "", period_ctx, name_lookup=_name_lookup, warn=warnings.append)
                    row.cells[start_idx] = Cell(raw=ns, value=datetime.date.fromisoformat(ns))
            elif end_idx is not None:
                ec = row.cells[end_idx].raw
                if needs_computation(ec):
                    _, ne = resolve_row_window("", ec, period_ctx, name_lookup=_name_lookup, warn=warnings.append)
                    row.cells[end_idx] = Cell(raw=ne, value=datetime.date.fromisoformat(ne))
            elif date_idx is not None:
                dc = row.cells[date_idx].raw
                if needs_computation(dc):
                    nd, _ = resolve_row_window(dc, "", period_ctx, name_lookup=_name_lookup, warn=warnings.append)
                    row.cells[date_idx] = Cell(raw=nd, value=datetime.date.fromisoformat(nd))

    # 3. Computed / transformed columns (:compute:)
    if opts.compute:
        compute_specs = parse_assignments(opts.compute)
        for target_col, expr in compute_specs:
            # Determine if replacing existing column or appending new column
            try:
                target_idx = resolve_column_index(target_col, model.header_names)
                is_new = False
            except ValueError:
                target_idx = model.num_cols
                is_new = True
                if not model.headers:
                    # Synthesize header row from col_0..col_N-1 + new col
                    hdr_cells = [Cell(raw=h, value=h, is_header=True) for h in model.header_names]
                    model.headers.append(Row(cells=hdr_cells, is_header=True, source_index=-1))
                for h_idx, hrow in enumerate(model.headers):
                    label = target_col if h_idx == len(model.headers) - 1 else ""
                    hrow.cells.append(Cell(raw=label, value=label, is_header=True))

            cur_headers = model.header_names
            for r_i, row in enumerate(model.rows):
                ns = _build_row_namespace(row, r_i, cur_headers, opts.custom_functions)
                try:
                    computed_val = evaluate_expr(expr, ns, allow_arithmetic=True, allow_conditional=True)
                    computed_str = format_formula_result(computed_val)
                except (QueryError, ValueError, TypeError, ZeroDivisionError) as exc:
                    raise ValueError(
                        f":compute: expression {expr!r} failed on row {r_i + 1}: {exc}"
                    ) from exc

                if is_new:
                    row.cells.append(Cell(raw=computed_str, value=computed_val))
                else:
                    row.cells[target_idx] = Cell(raw=computed_str, value=computed_val)
            model.ensure_rectangular()

    # Keep pre-filtered body snapshot for all_col()
    all_rows_snapshot = list(model.rows)

    # 4. Row filtering (:filter: AND :tags: AND :query: AND :period:/:start:/:end:)
    cur_headers = model.header_names

    compiled_filters: List[Tuple[int, bool, Any]] = []
    if opts.filter_expr:
        for col_ref, negate, expr in _parse_filter_predicates(opts.filter_expr):
            cidx = resolve_column_index(col_ref, cur_headers)
            try:
                tree = parse_boolean_filter(expr)
            except FilterExprError as exc:
                raise ValueError(f":filter: error in {expr!r}: {exc}") from exc
            compiled_filters.append((cidx, negate, tree))

    compiled_tags_filter = None
    tags_col_idx: Optional[int] = None
    if opts.tags_expr:
        tags_col_idx = _find_optional_column(
            cur_headers, opts.tags_column, _TAG_ALIASES, required_label="tags"
        )
        try:
            compiled_tags_filter = parse_boolean_filter(opts.tags_expr)
        except FilterExprError as exc:
            raise ValueError(f":tags: error in {opts.tags_expr!r}: {exc}") from exc

    target_win: Optional[Tuple[Optional[datetime.date], Optional[datetime.date]]] = None
    if opts.period_opt or opts.start_opt or opts.end_opt:
        # Refresh header lookup in case :compute: added/renamed date columns
        start_idx = _find_optional_column(cur_headers, opts.start_column, _START_ALIASES)
        end_idx = _find_optional_column(cur_headers, opts.end_column, _END_ALIASES)
        date_idx = _find_optional_column(cur_headers, opts.date_column, _DATE_ALIASES)
        if start_idx is None and end_idx is None and date_idx is None:
            raise ValueError(
                "Period filtering requires a date column (:start-column:, :end-column:, "
                ":date-column:, or headers named 'start'/'end'/'date'); "
                f"available columns: {cur_headers}"
            )
        n_idx = _get_name_index()
        try:
            target_win = resolve_filter_window(
                opts.period_opt,
                opts.start_opt,
                opts.end_opt,
                period_ctx,
                name_lookup=lambda tok: n_idx.get(tok.strip().lower()),
                warn=warnings.append,
            )
        except PeriodExprError as exc:
            raise ValueError(f"Period filter error: {exc}") from exc

    kept_rows: List[Row] = []
    warned_query: set = set()
    for r_i, row in enumerate(model.rows):
        keep = True

        for cidx, negate, tree in compiled_filters:
            matched = matches_boolean_filter(tree, row.cells[cidx].raw, mode="value")
            if negate:
                matched = not matched
            if not matched:
                keep = False
                break
        if not keep:
            continue

        if compiled_tags_filter is not None and tags_col_idx is not None:
            if not matches_boolean_filter(
                compiled_tags_filter, row.cells[tags_col_idx].raw, mode="tags"
            ):
                continue

        if opts.query_expr:
            ns = _build_row_namespace(row, r_i, cur_headers, opts.custom_functions)
            try:
                if not bool(evaluate_expr(opts.query_expr, ns, allow_arithmetic=True, allow_conditional=False)):
                    continue
            except QueryError as exc:
                # Syntax / disallowed AST errors always fail loudly
                if not opts.query_fail_open:
                    raise ValueError(f":query: error in {opts.query_expr!r}: {exc}") from exc
                if opts.query_expr not in warned_query:
                    warned_query.add(opts.query_expr)
                    warnings.append(f":query: evaluation error: {exc}")
            except Exception as exc:
                if not opts.query_fail_open:
                    raise ValueError(f":query: evaluation failed on row {r_i + 1}: {exc}") from exc
                if opts.query_expr not in warned_query:
                    warned_query.add(opts.query_expr)
                    warnings.append(f":query: evaluation failed: {exc}")

        if target_win is not None:
            t_start, t_end = target_win
            rs = _parse_iso_date(row.cells[start_idx]) if start_idx is not None else None
            re_ = _parse_iso_date(row.cells[end_idx]) if end_idx is not None else None
            if rs is None and re_ is None and date_idx is not None:
                rs = re_ = _parse_iso_date(row.cells[date_idx])
            if rs is None and re_ is None:
                if not opts.period_keep_undated:
                    continue
            else:
                if not window_matches(rs, re_, t_start, t_end, mode=opts.period_match):
                    continue

        kept_rows.append(row)

    model.rows = kept_rows

    # 5. Sorting (:sort-by: / :sort-order:)
    if opts.sort_by:
        default_desc = (opts.sort_order or "asc").strip().lower() == "desc"
        sort_keys: List[Tuple[int, bool]] = []
        for raw_spec in split_top_level(opts.sort_by, delimiters=(",",)):
            tok = raw_spec.strip()
            if not tok:
                continue
            desc = default_desc
            if ":" in tok:
                col_part, dir_part = tok.rsplit(":", 1)
                dir_l = dir_part.strip().lower()
                if dir_l in ("asc", "desc"):
                    tok = col_part.strip()
                    desc = dir_l == "desc"
            s_idx = resolve_column_index(tok, cur_headers)
            sort_keys.append((s_idx, desc))

        # Apply multi-column stable sort from least significant to most significant
        for s_idx, desc in reversed(sort_keys):
            non_empty = [r for r in model.rows if (r.cells[s_idx].raw or "").strip() != ""]
            empty = [r for r in model.rows if (r.cells[s_idx].raw or "").strip() == ""]
            non_empty.sort(key=lambda r: _sort_key_for_value(r.cells[s_idx]), reverse=desc)
            model.rows = non_empty + empty

    # 6. Summary rows (:total-columns:, :formulas:, :summary-rows:)
    filtered_str_rows = [[c.raw for c in r.cells] for r in model.rows]
    all_str_rows = [[c.raw for c in r.cells] for r in all_rows_snapshot]
    has_single_summary = bool(opts.total_columns or opts.formulas)

    if has_single_summary or opts.summary_rows:
        f_ctx = build_formula_context(
            filtered_str_rows,
            all_str_rows,
            cur_headers,
            extra_functions=opts.custom_functions,
        )
        ncols = model.num_cols

        if has_single_summary:
            sum_cells = [Cell(raw="", is_summary=True) for _ in range(ncols)]
            lbl_idx = resolve_column_index(opts.total_label_column, cur_headers)
            if opts.total_label:
                sum_cells[lbl_idx] = Cell(raw=opts.total_label, value=opts.total_label, is_summary=True)

            if opts.total_columns:
                for col_ref in split_top_level(opts.total_columns, delimiters=(",",)):
                    ref = col_ref.strip()
                    if not ref:
                        continue
                    cidx = resolve_column_index(ref, cur_headers)
                    total_val = sum(
                        n
                        for n in (parse_number(r.cells[cidx].raw) for r in model.rows)
                        if n is not None
                    )
                    sum_cells[cidx] = Cell(
                        raw=format_formula_result(total_val),
                        value=total_val,
                        is_summary=True,
                    )

            if opts.formulas:
                for target_ref, expr in parse_assignments(opts.formulas):
                    cidx = resolve_column_index(target_ref, cur_headers)
                    res_val = evaluate_formula(expr, f_ctx, warn_cb=warnings.append)
                    sum_cells[cidx] = Cell(
                        raw=format_formula_result(res_val),
                        value=res_val,
                        is_summary=True,
                    )

            model.summary_rows.append(
                Row(cells=sum_cells, is_summary=True, source_index=len(model.rows))
            )

        if opts.summary_rows:
            lbl_idx = resolve_column_index(opts.total_label_column, cur_headers)
            for label, assignments in parse_summary_rows(opts.summary_rows):
                sum_cells = [Cell(raw="", is_summary=True) for _ in range(ncols)]
                if label:
                    sum_cells[lbl_idx] = Cell(raw=label, value=label, is_summary=True)
                for target_ref, expr in assignments:
                    cidx = resolve_column_index(target_ref, cur_headers)
                    res_val = evaluate_formula(expr, f_ctx, warn_cb=warnings.append)
                    sum_cells[cidx] = Cell(
                        raw=format_formula_result(res_val),
                        value=res_val,
                        is_summary=True,
                    )
                model.summary_rows.append(
                    Row(cells=sum_cells, is_summary=True, source_index=len(model.rows) + len(model.summary_rows))
                )

    # 7. Conditional tones (:row-tone:, :cell-tone:) BEFORE column projection so rules
    #    can still reference hidden/filtered columns!
    if opts.row_tone:
        row_rules = _parse_row_tone_rules(opts.row_tone)
        for r_i, row in enumerate(model.rows):
            ns = _build_row_namespace(row, r_i, cur_headers, opts.custom_functions)
            for tone, cond in row_rules:
                try:
                    if bool(evaluate_expr(cond, ns, allow_arithmetic=True, allow_conditional=False)):
                        row.tone = tone
                        break
                except QueryError as exc:
                    raise ValueError(f":row-tone: error in {cond!r}: {exc}") from exc

    if opts.cell_tone:
        cell_rules = _parse_cell_tone_rules(opts.cell_tone, cur_headers)
        for r_i, row in enumerate(model.rows):
            ns = _build_row_namespace(row, r_i, cur_headers, opts.custom_functions)
            for cidx, tone, cond in cell_rules:
                try:
                    if bool(evaluate_expr(cond, ns, allow_arithmetic=True, allow_conditional=False)):
                        row.cells[cidx].tone = tone
                except QueryError as exc:
                    raise ValueError(f":cell-tone: error in {cond!r}: {exc}") from exc

    # 8. Column projection, exclusion, reordering & renaming (:columns:)
    if opts.columns:
        proj_indices, renames = _parse_column_specs(opts.columns, cur_headers)

        def _project_row(r: Row, is_last_hdr: bool = False) -> Row:
            new_cells: List[Cell] = []
            for out_pos, src_i in enumerate(proj_indices):
                cell = r.cells[src_i]
                if is_last_hdr and out_pos in renames:
                    new_name = renames[out_pos]
                    new_cells.append(
                        Cell(raw=new_name, value=new_name, is_header=True, align=cell.align, tone=cell.tone)
                    )
                else:
                    new_cells.append(cell)
            return Row(
                cells=new_cells,
                is_header=r.is_header,
                is_summary=r.is_summary,
                tone=r.tone,
                classes=list(r.classes),
                source_index=r.source_index,
            )

        model.headers = [
            _project_row(hr, is_last_hdr=(idx == len(model.headers) - 1))
            for idx, hr in enumerate(model.headers)
        ]
        model.rows = [_project_row(r) for r in model.rows]
        model.summary_rows = [_project_row(r) for r in model.summary_rows]
        if model.col_alignments:
            model.col_alignments = [
                model.col_alignments[i] if i < len(model.col_alignments) else None
                for i in proj_indices
            ]
        if opts.widths_list is not None:
            if len(opts.widths_list) == len(proj_indices):
                model.col_widths = list(opts.widths_list)
            elif len(opts.widths_list) == len(cur_headers):
                model.col_widths = [opts.widths_list[i] for i in proj_indices]
            else:
                raise ValueError(
                    f":widths: has {len(opts.widths_list)} value(s), expected "
                    f"{len(proj_indices)} (projected) or {len(cur_headers)} (source)"
                )
        elif model.col_widths is not None:
            model.col_widths = [
                model.col_widths[i] if i < len(model.col_widths) else 10
                for i in proj_indices
            ]
    elif opts.widths_list is not None:
        if len(opts.widths_list) != model.num_cols:
            raise ValueError(
                f":widths: has {len(opts.widths_list)} value(s), table has {model.num_cols} column(s)"
            )
        model.col_widths = list(opts.widths_list)

    # 9. Empty body diagnostic
    filtered_out = max(0, total_body_count - len(model.rows))
    if total_body_count > 0 and not model.rows:
        warnings.append(
            "smart-table filter matched zero rows; rendering empty table body."
        )

    return PipelineResult(
        model=model,
        warnings=warnings,
        total_body_count=total_body_count,
        filtered_out_count=filtered_out,
        had_merges_unmerged=had_merges_unmerged,
    )
