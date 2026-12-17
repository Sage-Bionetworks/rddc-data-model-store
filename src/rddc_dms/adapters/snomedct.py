"""Read a SNOMED CT RF2 release (Snapshot files) into table rows."""

import io
import re
import zipfile
from collections.abc import Iterator
from pathlib import Path

from rddc_dms.model import SUBCLASS_OF

IS_A = "116680003"
INFERRED = "900000000000011006"
FULLY_SPECIFIED_NAME = "900000000000003001"
SYNONYM = "900000000000013009"
PREFERRED = "900000000000548007"
ACCEPTABLE = "900000000000549004"
US_ENGLISH = "900000000000509007"
REPLACEMENTS = {
    "900000000000526001": "replaced_by",  # REPLACED BY
    "900000000000527005": "replaced_by",  # SAME AS
    "900000000000523009": "consider",  # POSSIBLY EQUIVALENT TO
    "1186921001": "consider",  # POSSIBLY REPLACED BY
    "1186924009": "consider",  # PARTIALLY EQUIVALENT TO
}
# The semantic tag is the text in the final parentheses of the FSN
SEMANTIC_TAG = re.compile(r"\(([^()]+)\)$")

CONCEPTS = r"sct2_Concept_Snapshot_"
DESCRIPTIONS = r"sct2_Description_Snapshot-en_"
DEFINITIONS = r"sct2_TextDefinition_Snapshot-en_"
RELATIONSHIPS = r"sct2_Relationship_Snapshot_"
LANGUAGE = r"der2_cRefset_LanguageSnapshot-en_"
ASSOCIATIONS = r"der2_cRefset_Association\w*Snapshot_"


def read(paths: list[Path], prefix: str) -> Iterator[tuple[str, tuple]]:
    """Yield (table, row) pairs for the concepts of a SNOMED CT release."""
    (path,) = [p for p in paths if p.suffix == ".zip"]
    with zipfile.ZipFile(path) as archive:
        # Acceptability of each description in US English
        acceptability = {
            row["referencedComponentId"]: row["acceptabilityId"]
            for row in _active(archive, LANGUAGE)
            if row["refsetId"] == US_ENGLISH}

        names = {}
        for row in _active(archive, DESCRIPTIONS):
            accepted = acceptability.get(row["id"])
            curie = f"snomedct:{row['conceptId']}"
            if accepted is None:
                continue
            if row["typeId"] == FULLY_SPECIFIED_NAME:
                yield "synonym", (curie, row["term"], "exact", "fsn", None)
                if match := SEMANTIC_TAG.search(row["term"]):
                    yield "subset", (curie, f"semtag:{match.group(1)}")
            elif accepted == PREFERRED:
                names[row["conceptId"]] = row["term"]
            elif accepted == ACCEPTABLE:
                yield "synonym", (curie, row["term"], "exact", "acceptable",
                                  None)

        definitions = {
            row["conceptId"]: row["term"]
            for row in _active(archive, DEFINITIONS)
            if acceptability.get(row["id"]) == PREFERRED}

        for row in _rf2(archive, CONCEPTS):
            yield "term", (f"snomedct:{row['id']}", names.get(row["id"]),
                           definitions.get(row["id"]), row["active"] != "1")

        for row in _active(archive, RELATIONSHIPS):
            if row["characteristicTypeId"] == INFERRED:
                predicate = (SUBCLASS_OF if row["typeId"] == IS_A
                             else f"snomedct:{row['typeId']}")
                yield "edge", (f"snomedct:{row['sourceId']}", predicate,
                               f"snomedct:{row['destinationId']}")

        for row in _active(archive, ASSOCIATIONS):
            if relation := REPLACEMENTS.get(row["refsetId"]):
                yield "replacement", (
                    f"snomedct:{row['referencedComponentId']}", relation,
                    f"snomedct:{row['targetComponentId']}")


def _active(archive: zipfile.ZipFile, pattern: str) -> Iterator[dict]:
    """Yield the active rows of a Snapshot file."""
    return (row for row in _rf2(archive, pattern) if row["active"] == "1")


def _rf2(archive: zipfile.ZipFile, pattern: str) -> Iterator[dict]:
    """Yield the rows of the Snapshot file whose name matches a pattern."""
    members = [m for m in archive.namelist() if "/Snapshot/" in m
               and re.match(pattern, m.rsplit("/", 1)[-1])]
    if len(members) != 1:
        raise ValueError(f"Expected one Snapshot file matching {pattern}, "
                         f"found {members}")
    with archive.open(members[0]) as file:
        lines = io.TextIOWrapper(file, encoding="utf-8")
        header = next(lines).rstrip("\r\n").split("\t")
        for line in lines:
            yield dict(zip(header, line.rstrip("\r\n").split("\t")))
