"""Tests of building snapshots and validating adapter rows."""

import csv
import gzip

import pytest

from rddc_dms.build import ValidationError, ancestor_rows, build, write_tables
from rddc_dms.model import raw_key, tables_key


def read_table(store, snapshot, table):
    path = store.get(tables_key(snapshot, f"{table}.tsv.gz"))
    with gzip.open(path, "rt", newline="") as file:
        return list(csv.reader(file, delimiter="\t"))


def test_build_writes_tables_and_info(releases):
    info = build(releases, "hp", "2026-09-01")
    assert info["snapshot"] == "hp/2026-09-01/1"
    assert info["adapter"] == "rddc_dms.adapters.obo"
    assert info["tables"]["term"]["rows"] == 4
    assert releases.get_json(
        tables_key("hp/2026-09-01/1", "tables.json")) == info
    term = read_table(releases, "hp/2026-09-01/1", "term")
    assert term[0] == ["curie", "name", "definition", "obsolete"]
    assert ["hp:0000001", "obsolete abnormality", "", "true"] in term
    ancestors = read_table(releases, "hp/2026-09-01/1", "ancestor")
    assert ["hp:0001250", "hp:0000118", "2"] in ancestors
    assert ["hp:0001250", "hp:0001250", "0"] in ancestors


def test_rebuild_is_a_new_identical_snapshot(releases):
    first = build(releases, "hp", "2026-09-01")
    second = build(releases, "hp", "2026-09-01")
    assert second["snapshot"] == "hp/2026-09-01/2"
    assert first["tables"] == second["tables"]


def test_build_rejects_a_changed_raw_file(releases):
    path = releases.get(raw_key("hp", "2026-09-01", "hp.obo"))
    path.write_text(path.read_text() + "\n")
    with pytest.raises(ValueError, match="does not match its manifest"):
        build(releases, "hp", "2026-09-01")


def test_build_needs_an_adapter_and_a_release(releases):
    with pytest.raises(ValueError, match="No adapter"):
        build(releases, "loinc", "2.83")
    with pytest.raises(FileNotFoundError):
        build(releases, "hp", "1999-01-01")


@pytest.mark.parametrize("rows, problem", [
    ([("term", ("HP:1", "x", None, False))], "not a normalized CURIE"),
    ([("term", ("mondo:0000001", "x", None, False))], "prefix is not hp"),
    ([("term", ("hp:0000001", "x", None, False))] * 2, "duplicate term"),
    ([("term", ("hp:0000001", None, None, False))], "no name"),
    ([("synonym", ("hp:0000001", "x", "EXACT", None, None))], "scope"),
    ([("mapping", ("hp:0000001", "skos:sameAs", "doid:1",
                   "semapv:UnspecifiedMatching"))], "mapping predicate"),
    ([("subset", ("hp:0000001", "x"))], "not in term"),
    ([("term", ("hp:0000001", "x", None, False)),
      ("synonym", ("hp:0000001", "", "exact", None, None))], "text is empty"),
    ([("edge", ("hp:0000001", "rdfs:subClassOf"))], "number of columns"),
])
def test_validation_errors(tmp_path, rows, problem):
    with pytest.raises(ValidationError, match=problem):
        write_tables(rows, "hp", tmp_path)


def test_ancestor_rows_use_shortest_distance():
    parents = {"a": {"b", "c"}, "b": {"c"}, "c": {"d"}}
    rows = set(ancestor_rows(parents, {"a", "e"}))
    assert ("a", "c", 1) in rows
    assert ("a", "d", 2) in rows
    assert ("e", "e", 0) in rows
    assert len([r for r in rows if r[0] == "a"]) == 4
