"""Build a snapshot's tables from a release in the store."""

import csv
import gzip
import io
import logging
import tempfile
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from importlib.metadata import version as package_version
from pathlib import Path

from rddc_dms import code_version, utc_now
from rddc_dms.adapters import ADAPTERS
from rddc_dms.model import (
    MAPPING_PREDICATES,
    NULLABLE,
    RELATIONS,
    SCOPES,
    SUBCLASS_OF,
    TABLES,
    normalize_curie,
    raw_key,
    sha256,
    snapshot_id,
    tables_key,
)
from rddc_dms.store import Store

logger = logging.getLogger(__name__)


class ValidationError(ValueError):
    """A table row that does not conform to the data model."""


def build(store: Store, prefix: str, version: str) -> dict:
    """Build a snapshot of a release and return its tables.json."""
    if prefix not in ADAPTERS:
        raise ValueError(f"No adapter for {prefix}")
    adapter = ADAPTERS[prefix]
    manifest_key = raw_key(prefix, version, "manifest.json")
    manifest = store.get_json(manifest_key)
    paths = []
    for file in manifest["files"]:
        path = store.get(raw_key(prefix, version, file["name"]))
        if sha256(path) != file["sha256"]:
            raise ValueError(f"{file['name']} does not match its manifest")
        paths.append(path)

    snapshot = snapshot_id(prefix, version,
                           _next_build(store, prefix, version))
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp)
        counts = write_tables(adapter.read(paths, prefix), prefix, out)
        info = {
            "snapshot": snapshot,
            "adapter": adapter.__name__,
            "code_version": code_version(),
            "bioregistry_version": package_version("bioregistry"),
            "created_at": utc_now(),
            "tables": {name: {"rows": counts[name],
                              "sha256": sha256(out / f"{name}.tsv.gz")}
                       for name in TABLES},
        }
        for name in TABLES:
            store.put(tables_key(snapshot, f"{name}.tsv.gz"),
                      out / f"{name}.tsv.gz")
        # Written last, so a snapshot without tables.json is incomplete
        store.put_json(tables_key(snapshot, "tables.json"), info)
    logger.info("Built %s: %s", snapshot,
                ", ".join(f"{counts[name]} {name}" for name in TABLES))
    return info


def write_tables(rows: Iterable[tuple[str, tuple]], prefix: str,
                 out: Path) -> Counter:
    """Validate adapter rows, write them as TSV files and return row counts."""
    terms = set()
    referenced = set()
    parents = defaultdict(set)
    counts = Counter()
    files = {name: _TableFile(out / f"{name}.tsv.gz", TABLES[name])
             for name in TABLES}
    try:
        for table, row in rows:
            _validate(table, row, prefix, terms)
            if table == "term":
                terms.add(row[0])
            elif table in ("synonym", "subset", "mapping"):
                referenced.add(row[0])
            elif table == "edge" and row[1] == SUBCLASS_OF:
                parents[row[0]].add(row[2])
            files[table].write(row)
            counts[table] += 1
        if missing := referenced - terms:
            raise ValidationError(f"{len(missing)} CURIEs are used in other "
                                  f"tables but not in term, for example "
                                  f"{sorted(missing)[:5]}")
        for row in ancestor_rows(parents, terms):
            files["ancestor"].write(row)
            counts["ancestor"] += 1
    finally:
        for file in files.values():
            file.close()
    return counts


def ancestor_rows(parents: dict[str, set[str]], terms: set[str]
                  ) -> Iterator[tuple[str, str, int]]:
    """Yield (curie, ancestor, distance) rows of the subclass closure.

    Each concept is its own ancestor at distance 0, and the distance is the
    length of the shortest path.
    """
    nodes = terms | set(parents) | {p for ps in parents.values() for p in ps}
    for node in sorted(nodes):
        distances = {node: 0}
        frontier = [node]
        while frontier:
            next_frontier = []
            for child in frontier:
                for parent in sorted(parents.get(child, ())):
                    if parent not in distances:
                        distances[parent] = distances[child] + 1
                        next_frontier.append(parent)
            frontier = next_frontier
        for ancestor, distance in distances.items():
            yield node, ancestor, distance


def _validate(table: str, row: tuple, prefix: str, terms: set) -> None:
    """Raise ValidationError if a row does not conform to the data model."""
    def require(condition, problem):
        if not condition:
            raise ValidationError(f"{table} row {row}: {problem}")

    require(table in TABLES and table != "ancestor", "unknown table")
    require(len(row) == len(TABLES[table]), "wrong number of columns")
    for column, value in zip(TABLES[table], row):
        require((table, column) in NULLABLE or value not in (None, ""),
                f"{column} is empty")
    curie_columns = {
        "term": [0], "synonym": [0], "subset": [0], "edge": [0, 1, 2],
        "mapping": [0, 2], "replacement": [0, 2],
    }[table]
    for i in curie_columns:
        require(row[i] and normalize_curie(row[i]) == row[i],
                f"{row[i]} is not a normalized CURIE")
    if table == "term":
        curie, name, _, obsolete = row
        require(curie.startswith(f"{prefix}:"), f"prefix is not {prefix}")
        require(curie not in terms, "duplicate term")
        require(name or obsolete, "no name for a non-obsolete term")
    elif table == "synonym":
        require(row[2] in SCOPES, f"scope is not one of {sorted(SCOPES)}")
    elif table == "mapping":
        require(row[1] in MAPPING_PREDICATES, "unknown mapping predicate")
        require(row[3].startswith("semapv:"), "justification is not semapv")
    elif table == "replacement":
        require(row[1] in RELATIONS, f"relation is not one of {RELATIONS}")


def _next_build(store: Store, prefix: str, version: str) -> int:
    builds = [int(key.split("/")[3]) for key in
              store.keys(f"tables/{prefix}/{version}/")]
    return max(builds, default=0) + 1


class _TableFile:
    """A gzipped TSV file whose bytes depend only on its rows."""

    def __init__(self, path: Path, columns: tuple):
        self._gzip = gzip.GzipFile(path, "wb", mtime=0)
        self._text = io.TextIOWrapper(self._gzip, encoding="utf-8",
                                      newline="")
        self._writer = csv.writer(self._text, delimiter="\t",
                                  lineterminator="\n")
        self._writer.writerow(columns)

    def write(self, row: tuple) -> None:
        self._writer.writerow(
            ["true" if v is True else "false" if v is False else v
             for v in row])

    def close(self) -> None:
        self._text.close()
