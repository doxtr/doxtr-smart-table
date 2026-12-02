"""Confluence PostTransform keeping Storage XHTML clean and attaching exports."""

from __future__ import annotations

import posixpath
from pathlib import Path
from typing import Any, Dict, List

from docutils import nodes
from sphinx.addnodes import download_reference
from sphinx.transforms.post_transforms import SphinxPostTransform

from ..exporters import EXPORT_DIR_NAME


def _downgrade_xlink_nodes_in_table(table_node: nodes.table) -> None:
    """Replace any ``xlink_reference`` nodes and strip HTML-only FA icon spans."""
    for inline in list(table_node.findall(nodes.inline)):
        if "xlink-icon" in inline.get("classes", []):
            inline.parent.remove(inline)

    try:
        from doxtr_xlink import xlink_reference
    except ImportError:
        return

    for xnode in list(table_node.findall(xlink_reference)):
        ref = nodes.reference(**xnode.attributes)
        ref.extend(xnode.children)
        xnode.replace_self(ref)


class SmartTableConfluencePostTransform(SphinxPostTransform):
    """Keep smart tables valid for ``sphinxcontrib-confluencebuilder``."""

    default_priority = 450
    builders = ("confluence", "singleconfluence")

    def run(self, **kwargs: Any) -> None:
        docname = getattr(self.env, "docname", "index")
        docdir = Path(docname).parent.as_posix()
        start_dir = "." if docdir in ("", ".") else docdir

        for table_node in list(self.document.findall(nodes.table)):
            if "doxtr-smart-table" not in table_node.get("classes", []):
                continue
            if table_node.get("_doxtr_smart_table_conf_done"):
                continue
            table_node["_doxtr_smart_table_conf_done"] = True

            _downgrade_xlink_nodes_in_table(table_node)

            meta: Dict[str, Any] = table_node.get("doxtr_smart_table_meta") or {}
            exports: List[Dict[str, str]] = meta.get("exports") or []
            if exports and table_node.parent is not None:
                p = nodes.paragraph(classes=["doxtr-smart-table-confluence-exports"])
                p += nodes.strong("", "Exports: ")
                for idx, exp in enumerate(exports):
                    if idx > 0:
                        p += nodes.Text(" | ")
                    fmt = str(exp.get("format", "")).upper()
                    fname = str(exp.get("filename", ""))
                    rel_target = posixpath.relpath(f"{EXPORT_DIR_NAME}/{fname}", start=start_dir)
                    dl = download_reference(
                        "",
                        f"{fmt} ({fname})",
                        reftarget=rel_target,
                        refdoc=docname,
                        refexplicit=True,
                    )
                    p += dl
                parent = table_node.parent
                t_idx = parent.index(table_node)
                parent.insert(t_idx + 1, p)
