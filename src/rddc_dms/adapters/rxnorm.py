"""Read an RxNorm full release (RRF files) into the rows of a snapshot."""

import io
import zipfile
from collections.abc import Iterator
from pathlib import Path

# Columns of the RRF files, from the RxNorm technical documentation
CONSO = ("RXCUI LAT TS LUI STT SUI ISPREF RXAUI SAUI SCUI SDUI SAB TTY CODE "
         "STR SRL SUPPRESS CVF").split()
REL = ("RXCUI1 RXAUI1 STYPE1 REL RXCUI2 RXAUI2 STYPE2 RELA RUI SRUI SAB SL "
       "DIR RG SUPPRESS CVF").split()
SAT = ("RXCUI LUI SUI RXAUI STYPE CODE ATUI SATUI ATN SAB ATV SUPPRESS "
       "CVF").split()
CUI = "CUI1 VER_START VER_END CARDINALITY CUI2".split()

# Term types of RxNorm atoms that are not the normalized name
NOT_NAMES = {"SY", "TMSY", "PSN", "ET"}
# Source vocabularies whose codes are written as mappings
MAPPED_SOURCES = {"ATC": "atc", "DRUGBANK": "drugbank",
                  "SNOMEDCT_US": "snomedct"}
UNSPECIFIED = "semapv:UnspecifiedMatching"


def read(paths: list[Path], prefix: str) -> Iterator[tuple[str, tuple]]:
    """Yield (table, row) pairs for the concepts of an RxNorm release."""
    (path,) = [p for p in paths if p.suffix == ".zip"]
    with zipfile.ZipFile(path) as archive:
        names = {}
        for atom in _atoms(archive):
            if atom["SAB"] == "RXNORM" and atom["TTY"] not in NOT_NAMES:
                curie = f"rxnorm:{atom['RXCUI']}"
                names[atom["RXCUI"]] = atom["RXAUI"]
                yield "term", (curie, atom["STR"], None, False)
                yield "subset", (curie, f"tty:{atom['TTY']}")

        mapped = set()
        for atom in _atoms(archive):
            # Skip the normalized names, and concepts without one
            if names.get(atom["RXCUI"]) in (None, atom["RXAUI"]):
                continue
            curie = f"rxnorm:{atom['RXCUI']}"
            yield "synonym", (curie, atom["STR"], "exact", atom["TTY"],
                              atom["SAB"])
            target = MAPPED_SOURCES.get(atom["SAB"])
            # A source can have several atoms with the same code
            if target and (curie, target, atom["CODE"]) not in mapped:
                mapped.add((curie, target, atom["CODE"]))
                yield "mapping", (curie, "skos:exactMatch",
                                  f"{target}:{atom['CODE']}", UNSPECIFIED)

        for row in _rrf(archive, "RXNSAT.RRF", SAT):
            if (row["SAB"] == "RXNORM" and row["ATN"] == "NDC"
                    and row["SUPPRESS"] == "N" and row["RXCUI"] in names):
                yield "mapping", (f"rxnorm:{row['RXCUI']}",
                                  "skos:narrowMatch", f"ndc:{row['ATV']}",
                                  UNSPECIFIED)

        for row in _rrf(archive, "RXNREL.RRF", REL):
            if (row["SAB"] == "RXNORM" and row["RXCUI1"] and row["RXCUI2"]
                    and row["RELA"]):
                # RELA is the relation of the second concept to the first
                yield "edge", (f"rxnorm:{row['RXCUI2']}",
                               f"rxnorm.rela:{row['RELA']}",
                               f"rxnorm:{row['RXCUI1']}")

        for row in _rrf(archive, "RXNCUI.RRF", CUI):
            if row["CUI1"] != row["CUI2"]:
                relation = ("replaced_by" if row["CARDINALITY"] == "1"
                            else "consider")
                yield "replacement", (f"rxnorm:{row['CUI1']}", relation,
                                      f"rxnorm:{row['CUI2']}")


def _atoms(archive: zipfile.ZipFile) -> Iterator[dict]:
    """Yield the English, unsuppressed rows of RXNCONSO."""
    for atom in _rrf(archive, "RXNCONSO.RRF", CONSO):
        if atom["SUPPRESS"] == "N" and atom["LAT"] == "ENG":
            yield atom


def _rrf(archive: zipfile.ZipFile, name: str, columns: list[str]
         ) -> Iterator[dict]:
    """Yield the rows of an RRF file in the archive as dicts."""
    (member,) = [m for m in archive.namelist()
                 if m.rsplit("/", 1)[-1] == name]
    with archive.open(member) as file:
        for line in io.TextIOWrapper(file, encoding="utf-8"):
            yield dict(zip(columns, line.rstrip("\r\n").split("|")))
