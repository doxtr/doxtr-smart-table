# doxtr-smart-table

Unified Sphinx smart-table extension superseding `doxtr-dynacsv` (with backward-compatible `.. csv-table-with-total::` alias).

## Features

- **Unified & dedicated directives**: `.. smart-table::`, `.. smart-table-csv::`, `.. smart-table-list::`, `.. smart-table-sheet::`, and compatible `.. csv-table-with-total::`.
- **All table formats**: RST grid tables, simple tables, list tables, inline/external/glob/URL CSV & TSV, Excel (`.xlsx`, `.xlsm`) with `:sheet:` and `:cell-range:`, and OpenDocument (`.ods`, `.fods`).
- **Columns & sorting**: projection, exclusion (`!Col`), reordering, header renaming (`Old as New`), multi-column type-aware sorting.
- **Computed columns & summary formulas**: `:compute:` per-row expressions, `:total-columns:`, `:formulas:`, and `:summary-rows:` with `SUM`, `AVG`, `MEDIAN`, `MIN`, `MAX`, `COUNT`, `COUNTA`, `COUNTIF`, `SUMIF`, `ROUND`, `PERCENT`, `JOIN`, `col()`, `all_col()`, and custom `conf.py` functions.
- **Rich filtering & time periods**: `:filter:` with `!` / `not` negation, boolean expressions, globs & regex; `:tags:`; `:query:`; `:period:`/`:start:`/`:end:` via `doxtr-data-core`.
- **XLinks & theme-core integration**: inline `:xlink:` and `:xlink-columns:` auto-resolution, conditional `:row-tone:` / `:cell-tone:`, light/dark support across HTML, LaTeX/PDF (`doxtr-pdf-layout-core`), EPUB, Confluence, and ODT.
- **Interactive HTML & exports**: zero-dependency client-side sorting/filtering and downloadable `.csv`, `.xlsx`, and `.ods` exports.
