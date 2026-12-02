"""Formula and summary-row evaluation engine for ``doxtr-smart-table``."""

from __future__ import annotations

import fnmatch
import logging
import re
import statistics
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from doxtr_data_core.model import resolve_column_index
from doxtr_data_core.query import QueryError, evaluate_expr, parse_number, safe_match

logger = logging.getLogger(__name__)

_OP_COND_RE = re.compile(r"^(>=|<=|!=|==|>|<|=)\s*(.+)$")
_REGEX_COND_RE = re.compile(r"^/(.*)/([i]*)$")


def _num(values: Iterable[Any]) -> List[float]:
    out: List[float] = []
    for v in values:
        n = parse_number(v)
        if n is not None:
            out.append(n)
    return out


def _val(cell: Any) -> Optional[float]:
    return parse_number(cell)


def _SUM(values: Iterable[Any]) -> float:
    return sum(_num(values))


def _COUNT(values: Iterable[Any]) -> int:
    return sum(1 for v in values if str(v).strip() != "")


def _COUNTA(values: Iterable[Any]) -> int:
    return sum(1 for _ in values)


def _compile_condition(condition: Any) -> Callable[[str], bool]:
    if callable(condition):
        return lambda v: bool(condition(v))

    if isinstance(condition, bool):
        target = "true" if condition else "false"
        return lambda v: str(v).strip().lower() == target

    if isinstance(condition, (int, float)):
        num_target = float(condition)
        return lambda v: (lambda n: n is not None and n == num_target)(parse_number(v))

    cond = str(condition).strip()

    m_re = _REGEX_COND_RE.match(cond)
    if m_re:
        flags = re.IGNORECASE if "i" in m_re.group(2) else 0
        pat = re.compile(m_re.group(1), flags)
        return lambda v: bool(pat.search(str(v)))

    m_op = _OP_COND_RE.match(cond)
    if m_op:
        op, rhs_raw = m_op.group(1), m_op.group(2).strip()
        rhs_num = parse_number(rhs_raw)
        if rhs_num is not None:
            ops = {
                ">": lambda a, b: a > b,
                "<": lambda a, b: a < b,
                ">=": lambda a, b: a >= b,
                "<=": lambda a, b: a <= b,
                "!=": lambda a, b: a != b,
                "==": lambda a, b: a == b,
                "=": lambda a, b: a == b,
            }
            cmp_fn = ops[op]
            return lambda v: (lambda n: n is not None and cmp_fn(n, rhs_num))(parse_number(v))
        if op in ("!=",):
            return lambda v: str(v).strip().lower() != rhs_raw.lower()
        return lambda v: str(v).strip().lower() == rhs_raw.lower()

    if cond.startswith("!") and len(cond) > 1:
        neg = cond[1:].strip().lower()
        return lambda v: str(v).strip().lower() != neg

    if "*" in cond or "?" in cond:
        pat_l = cond.lower()
        return lambda v: fnmatch.fnmatchcase(str(v).strip().lower(), pat_l)

    if cond.lower() in ("true", "false"):
        low = cond.lower()
        return lambda v: str(v).strip().lower() == low

    return lambda v: str(v).strip() == cond


def _COUNTIF(values: Iterable[Any], condition: Any) -> int:
    pred = _compile_condition(condition)
    return sum(1 for v in values if pred(str(v)))


def _SUMIF(
    values: Sequence[Any],
    condition: Any,
    sum_values: Optional[Sequence[Any]] = None,
) -> float:
    pred = _compile_condition(condition)
    target = values if sum_values is None else sum_values
    total = 0.0
    for idx, v in enumerate(values):
        if pred(str(v)) and idx < len(target):
            n = parse_number(target[idx])
            if n is not None:
                total += n
    return total


def _AVG(values: Iterable[Any]) -> float:
    nums = _num(values)
    return (sum(nums) / len(nums)) if nums else 0.0


def _MEDIAN(values: Iterable[Any]) -> float:
    nums = _num(values)
    return float(statistics.median(nums)) if nums else 0.0


def _MIN(values: Iterable[Any]) -> float:
    nums = _num(values)
    return min(nums) if nums else 0.0


def _MAX(values: Iterable[Any]) -> float:
    nums = _num(values)
    return max(nums) if nums else 0.0


def _ROUND(value: float, digits: int = 0) -> float:
    val = round(float(value), int(digits))
    return int(val) if int(digits) == 0 else val


def _PERCENT(part: Any, whole: Any, digits: int = 1) -> str:
    p = parse_number(part) if not isinstance(part, (int, float)) else float(part)
    w = parse_number(whole) if not isinstance(whole, (int, float)) else float(whole)
    if p is None or w is None or w == 0:
        return "0%"
    pct = round((p / w) * 100.0, int(digits))
    if int(digits) == 0 or pct == int(pct):
        return f"{int(pct)}%"
    return f"{pct:.{int(digits)}f}%"


def _JOIN(values: Iterable[Any], sep: str = ", ") -> str:
    return sep.join(str(v).strip() for v in values if str(v).strip())


def build_formula_context(
    data_rows: List[List[str]],
    all_rows: List[List[str]],
    header_names: List[str],
    extra_functions: Optional[Dict[str, Callable]] = None,
) -> Dict[str, Any]:
    """Build evaluation namespace for ``:formulas:`` and ``:summary-rows:``."""

    def _get_col(rows: List[List[str]], ref: Any) -> List[str]:
        idx = resolve_column_index(ref, header_names)
        return [row[idx] if idx < len(row) else "" for row in rows]

    def col(ref: Any) -> List[str]:
        return _get_col(data_rows, ref)

    def all_col(ref: Any) -> List[str]:
        return _get_col(all_rows, ref)

    ctx: Dict[str, Any] = {
        "col": col,
        "all_col": all_col,
        "num": _num,
        "val": _val,
        # Uppercase Excel-like aliases
        "SUM": _SUM,
        "COUNT": _COUNT,
        "COUNTA": _COUNTA,
        "COUNTIF": _COUNTIF,
        "SUMIF": _SUMIF,
        "AVG": _AVG,
        "MEDIAN": _MEDIAN,
        "MIN": _MIN,
        "MAX": _MAX,
        "ROUND": _ROUND,
        "PERCENT": _PERCENT,
        "JOIN": _JOIN,
        # Lowercase Pythonic aliases
        "sum": _SUM,
        "count": _COUNT,
        "counta": _COUNTA,
        "countif": _COUNTIF,
        "sumif": _SUMIF,
        "avg": _AVG,
        "median": _MEDIAN,
        "min": _MIN,
        "max": _MAX,
        "round": _ROUND,
        "percent": _PERCENT,
        "join": _JOIN,
        # Safe helpers
        "match": safe_match,
        "len": len,
        "int": int,
        "float": float,
        "str": str,
        "abs": abs,
        "sorted": sorted,
        "any": any,
        "all": all,
        "bool": bool,
        "set": set,
        "True": True,
        "False": False,
        "None": None,
    }
    if extra_functions:
        ctx.update(extra_functions)
    return ctx


def split_top_level(s: str, delimiters: Tuple[str, ...] = (",", "\n")) -> List[str]:
    """Split *s* on *delimiters* at parenthesis/bracket depth 0 outside quotes."""
    parts: List[str] = []
    current: List[str] = []
    depth = 0
    in_str: Optional[str] = None
    i = 0
    n = len(s)

    while i < n:
        ch = s[i]
        if in_str:
            current.append(ch)
            if ch == "\\" and i + 1 < n:
                current.append(s[i + 1])
                i += 2
                continue
            if ch == in_str:
                in_str = None
        elif ch in ('"', "'"):
            current.append(ch)
            in_str = ch
        elif ch in ("(", "[", "{"):
            current.append(ch)
            depth += 1
        elif ch in (")", "]", "}"):
            current.append(ch)
            if depth > 0:
                depth -= 1
        elif depth == 0 and ch in delimiters:
            parts.append("".join(current))
            current = []
        else:
            current.append(ch)
        i += 1

    if current:
        parts.append("".join(current))
    return parts


def parse_assignments(raw: str) -> List[Tuple[str, str]]:
    """Parse ``target=expr`` assignments separated by commas or newlines."""
    if not raw or not raw.strip():
        return []
    assignments: List[Tuple[str, str]] = []
    for part in split_top_level(raw):
        cleaned = part.strip()
        if not cleaned:
            continue
        if "=" not in cleaned:
            raise ValueError(
                f"Invalid formula/compute assignment {cleaned!r}: expected 'target=expression'"
            )
        target, expr = cleaned.split("=", 1)
        target = target.strip()
        expr = expr.strip()
        if not target or not expr:
            raise ValueError(
                f"Invalid formula/compute assignment {cleaned!r}: empty target or expression"
            )
        assignments.append((target, expr))
    return assignments


def parse_summary_rows(raw: str) -> List[Tuple[str, List[Tuple[str, str]]]]:
    """Parse multi-line ``:summary-rows:`` blocks.

    Each non-empty line uses ``<Label> | <col>=<expr>, <col>=<expr>``.
    """
    if not raw or not raw.strip():
        return []
    rows_spec: List[Tuple[str, List[Tuple[str, str]]]] = []
    for line in raw.splitlines():
        cleaned = line.strip()
        if not cleaned:
            continue
        if "|" in cleaned:
            label, assign_str = cleaned.split("|", 1)
            label = label.strip()
            assignments = parse_assignments(assign_str)
        else:
            label = ""
            assignments = parse_assignments(cleaned)
        rows_spec.append((label, assignments))
    return rows_spec


def evaluate_formula(
    expr: str,
    context: Dict[str, Any],
    *,
    warn_cb: Optional[Callable[[str], None]] = None,
) -> Any:
    """Safely evaluate a formula expression via restricted AST evaluation."""
    try:
        return evaluate_expr(expr, context, allow_arithmetic=True, allow_conditional=True)
    except (QueryError, ValueError, TypeError, ZeroDivisionError) as exc:
        if warn_cb is not None:
            warn_cb(f"smart-table formula error in {expr!r}: {exc}")
        else:
            logger.warning("smart-table formula error in %r: %s", expr, exc)
        return None


def format_formula_result(value: Any) -> str:
    """Format a computed formula value cleanly without markdown wrappers."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, float):
        if value == int(value):
            return str(int(value))
        return f"{value:.2f}"
    if isinstance(value, int):
        return str(value)
    return str(value)
