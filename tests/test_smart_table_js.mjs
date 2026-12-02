import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const st = require("../doxtr_smart_table/static/smart-table.js");

test("tokenizeFilterQuery and matchesFilterQuery support ! negation and quotes", () => {
  assert.equal(st.matchesFilterQuery("Platform Auth Done", "platform"), true);
  assert.equal(st.matchesFilterQuery("Platform Auth Deprecated", "platform !deprecated"), false);
  assert.equal(st.matchesFilterQuery("Platform Auth Active", "platform !deprecated"), true);
  assert.equal(st.matchesFilterQuery("In Progress Team A", '"in progress"'), true);
  assert.equal(st.matchesFilterQuery("Done Team A", '!"in progress"'), true);
});

test("compareValues sorts ISO dates, currencies/numbers, strings, and keeps empties last", () => {
  assert.ok(st.compareValues("2026-01-05", "2026-02-01", "asc") < 0);
  assert.ok(st.compareValues("2026-01-05", "2026-02-01", "desc") > 0);
  assert.ok(st.compareValues("$200", "$1,000", "asc") < 0);
  assert.ok(st.compareValues("$200", "$1,000", "desc") > 0);
  assert.ok(st.compareValues("", "Alpha", "asc") > 0);
  assert.ok(st.compareValues("", "Alpha", "desc") > 0);
});

test("sortRowRecords sorts deterministically and restores original order", () => {
  const rows = [
    { origIndex: 0, cells: ["Beta", "20"] },
    { origIndex: 1, cells: ["Alpha", "5"] },
    { origIndex: 2, cells: ["Gamma", "100"] },
  ];
  const asc = st.sortRowRecords(rows, 1, "asc");
  assert.deepEqual(asc.map((r) => r.cells[0]), ["Alpha", "Beta", "Gamma"]);

  const desc = st.sortRowRecords(rows, 1, "desc");
  assert.deepEqual(desc.map((r) => r.cells[0]), ["Gamma", "Beta", "Alpha"]);

  const reset = st.sortRowRecords(desc, 1, "none");
  assert.deepEqual(reset.map((r) => r.cells[0]), ["Beta", "Alpha", "Gamma"]);
});
