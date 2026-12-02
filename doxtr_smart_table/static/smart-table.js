(function (root) {
  "use strict";

  var ISO_DATE_RE = /^\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?)?$/;

  function parseNumeric(text) {
    if (text === null || text === undefined) return null;
    var s = String(text).trim();
    if (!s || s === "-" || s === "–" || s === "—") return null;
    if (ISO_DATE_RE.test(s)) return null;
    var cleaned = s.replace(/[$€£¥%,'\s]/g, "");
    if (!/^[-+]?\d+(?:\.\d+)?$/.test(cleaned)) return null;
    var n = Number(cleaned);
    return Number.isFinite(n) ? n : null;
  }

  function compareValues(aText, bText, direction) {
    var a = String(aText || "").trim();
    var b = String(bText || "").trim();
    if (!a && !b) return 0;
    if (!a) return 1; // empty values always sort last
    if (!b) return -1;

    var mult = direction === "desc" ? -1 : 1;

    if (ISO_DATE_RE.test(a) && ISO_DATE_RE.test(b)) {
      return a.localeCompare(b) * mult;
    }

    var aNum = parseNumeric(a);
    var bNum = parseNumeric(b);
    if (aNum !== null && bNum !== null) {
      if (aNum < bNum) return -1 * mult;
      if (aNum > bNum) return 1 * mult;
      return 0;
    }

    return a.localeCompare(b, undefined, { numeric: true, sensitivity: "base" }) * mult;
  }

  function tokenizeFilterQuery(query) {
    var tokens = [];
    var s = String(query || "").trim();
    var i = 0;
    while (i < s.length) {
      while (i < s.length && /\s/.test(s[i])) i++;
      if (i >= s.length) break;
      var neg = false;
      if (s[i] === "!") {
        neg = true;
        i++;
      }
      if (i >= s.length) break;
      var term = "";
      if (s[i] === '"' || s[i] === "'") {
        var q = s[i++];
        while (i < s.length && s[i] !== q) {
          term += s[i++];
        }
        if (i < s.length && s[i] === q) i++;
      } else {
        while (i < s.length && !/\s/.test(s[i])) {
          term += s[i++];
        }
      }
      if (term) {
        tokens.push({ negate: neg, term: term.toLowerCase() });
      }
    }
    return tokens;
  }

  function matchesFilterQuery(rowText, query) {
    var tokens = tokenizeFilterQuery(query);
    if (!tokens.length) return true;
    var hay = String(rowText || "").toLowerCase();
    for (var i = 0; i < tokens.length; i++) {
      var tok = tokens[i];
      var found = hay.indexOf(tok.term) !== -1;
      if (tok.negate && found) return false;
      if (!tok.negate && !found) return false;
    }
    return true;
  }

  function sortRowRecords(records, colIndex, direction) {
    if (direction === "none") {
      return records.slice().sort(function (a, b) {
        return a.origIndex - b.origIndex;
      });
    }
    return records.slice().sort(function (a, b) {
      var cmp = compareValues(a.cells[colIndex], b.cells[colIndex], direction);
      return cmp !== 0 ? cmp : a.origIndex - b.origIndex;
    });
  }

  function initSmartTableContainer(container) {
    var table = container.querySelector("table.doxtr-smart-table");
    if (!table || table.dataset.stInitialized === "1") return;
    table.dataset.stInitialized = "1";

    var tbody = table.querySelector("tbody");
    if (!tbody) return;

    var allBodyTrs = Array.prototype.slice.call(tbody.querySelectorAll("tr"));
    var dataTrs = [];
    var summaryTrs = [];

    allBodyTrs.forEach(function (tr, idx) {
      if (
        tr.classList.contains("doxtr-smart-table-summary") ||
        tr.classList.contains("doxtr-smart-table-empty")
      ) {
        summaryTrs.push(tr);
      } else {
        tr.dataset.stOrigIndex = String(idx);
        dataTrs.push(tr);
      }
    });

    // 1. Live text filter
    var filterInput = container.querySelector(".doxtr-smart-table-filter-input");
    var countBadge = container.querySelector(".doxtr-smart-table-count");

    function applyFilter() {
      var q = filterInput ? filterInput.value : "";
      var visible = 0;
      dataTrs.forEach(function (tr) {
        var text = tr.textContent || "";
        var ok = matchesFilterQuery(text, q);
        tr.classList.toggle("doxtr-smart-table-hidden", !ok);
        if (ok) visible++;
      });
      if (countBadge) {
        countBadge.textContent = visible + " of " + dataTrs.length + " rows";
      }
    }

    if (filterInput) {
      filterInput.addEventListener("input", applyFilter);
    }

    // 2. Column sorting (summary rows remain pinned at bottom)
    if (container.classList.contains("doxtr-smart-table-sortable")) {
      var headerRows = table.querySelectorAll("thead tr");
      var sortHeaderRow = headerRows.length ? headerRows[headerRows.length - 1] : null;
      if (sortHeaderRow) {
        var ths = Array.prototype.slice.call(sortHeaderRow.querySelectorAll("th, td"));
        ths.forEach(function (th, colIdx) {
          th.setAttribute("tabindex", "0");
          th.setAttribute("role", "button");
          th.setAttribute("aria-sort", "none");

          var indicator = document.createElement("span");
          indicator.className = "doxtr-smart-table-sort-indicator";
          indicator.setAttribute("aria-hidden", "true");
          indicator.textContent = "⇅";
          th.appendChild(indicator);

          function triggerSort() {
            var cur = th.getAttribute("aria-sort") || "none";
            var next = cur === "none" ? "ascending" : cur === "ascending" ? "descending" : "none";

            ths.forEach(function (other) {
              if (other !== th) {
                other.setAttribute("aria-sort", "none");
                var ind = other.querySelector(".doxtr-smart-table-sort-indicator");
                if (ind) ind.textContent = "⇅";
              }
            });

            th.setAttribute("aria-sort", next);
            indicator.textContent = next === "ascending" ? "▲" : next === "descending" ? "▼" : "⇅";

            var dir = next === "ascending" ? "asc" : next === "descending" ? "desc" : "none";
            var records = dataTrs.map(function (tr) {
              var cells = Array.prototype.slice.call(tr.children).map(function (c) {
                return c.textContent || "";
              });
              return {
                tr: tr,
                origIndex: Number(tr.dataset.stOrigIndex || 0),
                cells: cells,
              };
            });

            var sorted = sortRowRecords(records, colIdx, dir);
            sorted.forEach(function (rec) {
              tbody.appendChild(rec.tr);
            });
            summaryTrs.forEach(function (str) {
              tbody.appendChild(str);
            });
          }

          th.addEventListener("click", triggerSort);
          th.addEventListener("keydown", function (ev) {
            if (ev.key === "Enter" || ev.key === " ") {
              ev.preventDefault();
              triggerSort();
            }
          });
        });
      }
    }
  }

  function initAllSmartTables() {
    if (typeof document === "undefined") return;
    var containers = document.querySelectorAll(".doxtr-smart-table-container");
    for (var i = 0; i < containers.length; i++) {
      initSmartTableContainer(containers[i]);
    }
  }

  if (typeof document !== "undefined") {
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", initAllSmartTables);
    } else {
      initAllSmartTables();
    }
  }

  var api = {
    parseNumeric: parseNumeric,
    compareValues: compareValues,
    tokenizeFilterQuery: tokenizeFilterQuery,
    matchesFilterQuery: matchesFilterQuery,
    sortRowRecords: sortRowRecords,
    initAllSmartTables: initAllSmartTables,
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
  root.__doxtrSmartTable = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
