"""LaTeX/PDF PostTransform and theme-core preamble integration for ``doxtr-smart-table``."""

from __future__ import annotations

from typing import Any, Dict

from docutils import nodes
from sphinx.transforms.post_transforms import SphinxPostTransform

from ..theme_adapter import hex_to_latex_rgb, resolve_palette_context

_LATEX_PREAMBLE_MARKER = "%% DOXTR_SMART_TABLE_COLORS_V1"


def build_latex_preamble_snippet(config: Any) -> str:
    """Return LaTeX ``\\definecolor`` definitions + safe ``\\cellcolor`` macro."""
    ctx = resolve_palette_context(config)
    tones = ctx["tones"]
    summary_bg = ctx["summary_bg"]

    lines = [
        _LATEX_PREAMBLE_MARKER,
        r"\makeatletter",
        rf"\definecolor{{ddSmartTableSummaryBg}}{{rgb}}{{{hex_to_latex_rgb(summary_bg)}}}",
    ]
    for tone_name, hex_val in sorted(tones.items()):
        macro_name = f"ddSmartTableTone{tone_name.capitalize()}"
        lines.append(rf"\definecolor{{{macro_name}}}{{rgb}}{{{hex_to_latex_rgb(hex_val)}}}")

    # Guard \cellcolor during tabulary trial measurement passes (\ifx\equation$)
    lines.extend([
        r"\providecommand{\doxtrSmartTableCellColor}[1]{%",
        r"  \ifx\equation$%$%",
        r"  \else",
        r"    \@ifundefined{cellcolor}{}{\cellcolor{#1}}%",
        r"  \fi",
        r"}",
        r"\makeatother",
    ])
    return "\n".join(lines)


def register_latex_preamble(app: Any, config: Any) -> None:
    """Inject smart-table colors/macros into ``latex_elements['preamble']`` cleanly."""
    if not hasattr(config, "latex_elements") or not isinstance(config.latex_elements, dict):
        config.latex_elements = {}
    existing = config.latex_elements.get("preamble", "") or ""
    if _LATEX_PREAMBLE_MARKER in existing:
        return
    snippet = build_latex_preamble_snippet(config)
    config.latex_elements["preamble"] = (existing + "\n" + snippet).lstrip("\n")


def _extract_tone_color_name(classes: list[str]) -> str | None:
    for cls in classes:
        if cls.startswith("doxtr-tone-"):
            tone = cls[len("doxtr-tone-"):].strip().lower()
            return f"ddSmartTableTone{tone.capitalize()}"
    for cls in classes:
        if cls.startswith("doxtr-row-tone-"):
            tone = cls[len("doxtr-row-tone-"):].strip().lower()
            return f"ddSmartTableTone{tone.capitalize()}"
    return None


class SmartTableLatexPostTransform(SphinxPostTransform):
    """Apply summary-row and semantic-tone cell shading on unwrapped LaTeX tables.

    Tables remain bare ``nodes.table`` elements so ``doxtr-pdf-layout-core``'s
    table processor, auto-landscape, and ``longtable`` machinery operate untouched.
    """

    default_priority = 450
    builders = ("latex",)

    def run(self, **kwargs: Any) -> None:
        # Ensure preamble snippet matches the final resolved theme/dark-mode config
        register_latex_preamble(None, self.config)

        for table_node in list(self.document.findall(nodes.table)):
            if "doxtr-smart-table" not in table_node.get("classes", []):
                continue
            if table_node.get("_doxtr_smart_table_latex_done"):
                continue
            table_node["_doxtr_smart_table_latex_done"] = True

            for entry in table_node.findall(nodes.entry):
                # Sphinx's sphinxlatextables.sty forbids \cellcolor inside merged cells
                if entry.get("morecols", 0) or entry.get("morerows", 0):
                    continue
                eclasses = entry.get("classes", [])
                color_name = _extract_tone_color_name(eclasses)
                if not color_name and "doxtr-smart-table-summary-cell" in eclasses:
                    color_name = "ddSmartTableSummaryBg"
                if color_name:
                    raw_node = nodes.raw(
                        "",
                        rf"\doxtrSmartTableCellColor{{{color_name}}}",
                        format="latex",
                    )
                    entry.insert(0, raw_node)
