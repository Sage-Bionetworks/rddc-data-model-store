"""Read an OBO release into the rows of a snapshot's tables."""

import re
from collections.abc import Iterator
from pathlib import Path

import obonet

from rddc_dms.model import SUBCLASS_OF, normalize_curie

SYNONYM = re.compile(
    r'^"((?:[^"\\]|\\.)*)"\s+(EXACT|BROAD|NARROW|RELATED)'
    r'(?:\s+([^\s\[]+))?\s*\[(.*)\]')
QUOTED = re.compile(r'^"((?:[^"\\]|\\.)*)"')
SOURCE = re.compile(r'source="([^"]+)"')
# MONDO qualifies cross-references with the kind of match. "MONDO is
# narrower than the source" means the source term is broader.
MONDO_QUALIFIERS = {
    "MONDO:equivalentTo": "skos:exactMatch",
    "MONDO:mondoIsNarrowerThanSource": "skos:broadMatch",
    "MONDO:mondoIsBroaderThanSource": "skos:narrowMatch",
}
SKOS_MATCHES = {"skos:exactMatch", "skos:broadMatch", "skos:narrowMatch",
                "skos:closeMatch", "skos:relatedMatch"}


def read(paths: list[Path], prefix: str) -> Iterator[tuple[str, tuple]]:
    """Yield (table, row) pairs for the terms of an OBO file with a prefix."""
    (path,) = [p for p in paths if p.suffix == ".obo"]
    graph = obonet.read_obo(path, ignore_obsolete=False,
                            include_clauses=True)
    typedefs = {t["id"]: t for t in graph.graph.get("typedefs", [])}
    for node, data in graph.nodes(data=True):
        curie = normalize_curie(node)
        # Nodes only referenced by other terms have no clauses
        if curie and curie.startswith(f"{prefix}:") and "_clauses" in data:
            yield from _term_rows(curie, data["_clauses"], typedefs)


def _term_rows(curie: str, clauses: dict, typedefs: dict
               ) -> Iterator[tuple[str, tuple]]:
    def values(tag):
        return [clause["value"] for clause in clauses.get(tag, [])]

    name = next(iter(values("name")), None)
    definition = next((_unquote(v) for v in values("def")), None)
    obsolete = values("is_obsolete") == ["true"]
    yield "term", (curie, name, definition, obsolete)

    for value in values("synonym"):
        if (match := SYNONYM.match(value)) and match.group(1):
            text, scope, type_, xrefs = match.groups()
            yield "synonym", (curie, _unescape(text), scope.lower(), type_,
                              xrefs.strip() or None)
    for value in values("subset"):
        yield "subset", (curie, value)
    for value in values("is_a"):
        if parent := normalize_curie(value):
            yield "edge", (curie, SUBCLASS_OF, parent)
    for value in values("relationship"):
        relation, _, target = value.partition(" ")
        predicate = _relation_curie(relation, typedefs)
        target = normalize_curie(target.strip())
        if predicate and target:
            yield "edge", (curie, predicate, target)

    mapped = set()
    for clause in clauses.get("xref", []):
        target = normalize_curie(clause["value"].split()[0])
        if not target:
            continue
        qualifiers = SOURCE.findall(clause["trailing_modifier"] or "")
        predicates = {MONDO_QUALIFIERS[q] for q in qualifiers
                      if q in MONDO_QUALIFIERS}
        # A cross-reference with conflicting qualifiers stays untyped
        if len(predicates) == 1:
            mapping = (predicates.pop(), target,
                       "semapv:ManualMappingCuration")
        else:
            mapping = ("oboinowl:hasDbXref", target,
                       "semapv:UnspecifiedMatching")
        if mapping[:2] not in mapped:
            mapped.add(mapping[:2])
            yield "mapping", (curie, *mapping)
    for value in values("property_value"):
        predicate, _, rest = value.partition(" ")
        if predicate in SKOS_MATCHES:
            target = normalize_curie(rest.strip())
            if target and (predicate, target) not in mapped:
                mapped.add((predicate, target))
                yield "mapping", (curie, predicate, target,
                                  "semapv:UnspecifiedMatching")

    for relation in ("replaced_by", "consider"):
        for value in values(relation):
            if target := normalize_curie(value):
                yield "replacement", (curie, relation, target)
    for value in values("alt_id"):
        if alt := normalize_curie(value):
            yield "replacement", (alt, "merged_into", curie)


def _relation_curie(relation: str, typedefs: dict) -> str | None:
    """Return the CURIE of a relation given by CURIE or by typedef name."""
    if ":" in relation:
        return normalize_curie(relation)
    for xref in typedefs.get(relation, {}).get("xref", []):
        if curie := normalize_curie(xref.split()[0]):
            return curie
    return None


def _unquote(value: str) -> str | None:
    match = QUOTED.match(value)
    return _unescape(match.group(1)) if match else None


def _unescape(text: str) -> str:
    return re.sub(r"\\(.)", r"\1", text)
