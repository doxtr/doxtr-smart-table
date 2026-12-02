"""HTML PostTransform adding interactive sorting, filtering, and export links."""

from __future__ import annotations

import html as html_lib
import posixpath
from pathlib import Path
from typing import Any, Dict, List

from docutils import nodes
from sphinx.transforms.post_transforms import SphinxPostTransform
from sphinx.util.osutil import relative_uri

from ..exporters import EXPORT_DIR_NAME


def _compute_export_uri(app: Any, docname: str, filename: str) -> str:
    builder = getattr(app, "builder", None)
    if builder is not None and hasattr(builder, "get_target_uri"):
        target_uri = builder.get_target_uri(docname)
        return relative_uri(target_uri, f"{EXPORT_DIR_NAME}/{filename}") or f"{EXPORT_DIR_NAME}/{filename}"
    depth = len(Path(docname).parts) - 1
    prefix = "../" * max(0, depth)
    return f"{prefix}{EXPORT_DIR_NAME}/{filename}"


class SmartTableHtmlPostTransform(SphinxPostTransform):
    """Wrap ``doxtr-smart-table`` nodes in interactive/export containers for HTML."""

    default_priority = 450
    builders = ("html", "dirhtml", "singlehtml", "readthedocs")

    def run(self, **kwargs: Any) -> None:
        import warnings

        docname = getattr(self.env, "docname", "index")
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            app = getattr(self, "app", None)

        for table_node in list(self.document.findall(nodes.table)):
            if "doxtr-smart-table" not in table_node.get("classes", []):
                continue
            if table_node.get("_doxtr_smart_table_html_done"):
                continue
            table_node["_doxtr_smart_table_html_done"] = True

            meta: Dict[str, Any] = table_node.get("doxtr_smart_table_meta") or {}
            interactive = meta.get("interactive", True)
            exports: List[Dict[str, str]] = meta.get("exports") or []
            table_id = str(meta.get("table_id", "smart-table"))
            body_count = int(meta.get("body_count", 0))

            sort_enabled = interactive in (True, "true", "sort")
            filter_enabled = interactive in (True, "true", "filter")

            if not (sort_enabled or filter_enabled or exports):
                # Still wrap in scroll container so wide tables never clip layout
                scroll = nodes.container(classes=["doxtr-smart-table-scroll"])
                parent = table_node.parent
                if parent is not None:
                    idx = parent.index(table_node)
                    parent[idx] = scroll
                    scroll += table_node
                continue

            container_classes = ["doxtr-smart-table-container"]
            if sort_enabled:
                container_classes.append("doxtr-smart-table-sortable")
            if filter_enabled:
                container_classes.append("doxtr-smart-table-filterable")

            container = nodes.container(classes=container_classes, ids=[f"st-{table_id}"])

            if filter_enabled or exports:
                toolbar_parts: List[str] = ['<div class="doxtr-smart-table-toolbar">']
                if filter_enabled:
                    toolbar_parts.append(
                        '<div class="doxtr-smart-table-filter-wrap">'
                        '<label class="doxtr-smart-table-filter-label">'
                        '<span class="doxtr-smart-table-sr-only">Filter table rows</span>'
                        '<input type="search" class="doxtr-smart-table-filter-input" '
                        'placeholder="Filter rows (use !term to exclude)..." '
                        'aria-label="Filter table rows" />'
                        "</label>"
                        f'<span class="doxtr-smart-table-count" aria-live="polite">{body_count} rows</span>'
                        "</div>"
                    )
                if exports:
                    toolbar_parts.append('<div class="doxtr-smart-table-exports">')
                    toolbar_parts.append('<span class="doxtr-smart-table-export-label">Export:</span>')
                    for exp in exports:
                        fmt = str(exp.get("format", "")).upper()
                        fname = str(exp.get("filename", ""))
                        uri = _compute_export_uri(app, docname, fname)
                        esc_uri = html_lib.escape(uri, quote=True)
                        esc_fname = html_lib.escape(posixpath.basename(fname), quote=True)
                        esc_fmt = html_lib.escape(fmt)
                        toolbar_parts.append(
                            f'<a class="doxtr-smart-table-export-btn" href="{esc_uri}" '
                            f'download="{esc_fname}">{esc_fmt}</a>'
                        )
                    toolbar_parts.append("</div>")
                toolbar_parts.append("</div>")
                container += nodes.raw("", "\n".join(toolbar_parts), format="html")

            scroll = nodes.container(classes=["doxtr-smart-table-scroll"])
            parent = table_node.parent
            if parent is not None:
                idx = parent.index(table_node)
                parent[idx] = container
                scroll += table_node
                container += scroll
