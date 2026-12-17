"""Read a MONDO release, an OBO file whose cross-references give match types.

MONDO qualifies a cross-reference with the kind of match, for example
xref: DOID:9352 {source="MONDO:equivalentTo"}.
"""

import re
from collections.abc import Iterator
from pathlib import Path

from rddc_dms.adapters import obo

SOURCE = re.compile(r'source="([^"]+)"')
# "MONDO is narrower than the source" means the source term is broader
QUALIFIERS = {
    "MONDO:equivalentTo": "skos:exactMatch",
    "MONDO:mondoIsNarrowerThanSource": "skos:broadMatch",
    "MONDO:mondoIsBroaderThanSource": "skos:narrowMatch",
}


def read(paths: list[Path], prefix: str) -> Iterator[tuple[str, tuple]]:
    """Yield (table, row) pairs, with match types from xref qualifiers."""
    return obo.read(paths, prefix, xref_mapping)


def xref_mapping(modifier: str | None) -> tuple[str, str]:
    """Return the predicate and justification of a cross-reference mapping.

    A cross-reference without a qualifier, or with conflicting ones, is
    untyped.
    """
    predicates = {QUALIFIERS[q] for q in SOURCE.findall(modifier or "")
                  if q in QUALIFIERS}
    if len(predicates) == 1:
        return predicates.pop(), "semapv:ManualMappingCuration"
    return obo.xref_mapping(modifier)
