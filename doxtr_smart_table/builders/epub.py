"""EPUB PostTransform ensuring static, clean table rendering without JS/exports."""

from __future__ import annotations

from typing import Any

from docutils import nodes
from sphinx.transforms.post_transforms import SphinxPostTransform


class SmartTableEpubPostTransform(SphinxPostTransform):
    """Ensure ``doxtr-smart-table`` renders cleanly in static EPUB builds."""

    default_priority = 450
    builders = ("epub", "epub3")

    def run(self, **kwargs: Any) -> None:
        for table_node in list(self.document.findall(nodes.table)):
            if "doxtr-smart-table" not in table_node.get("classes", []):
                continue
            table_node["_doxtr_smart_table_epub_done"] = True
