"""Tests of the source adapters on the synthetic releases."""

from collections import defaultdict

from rddc_dms.adapters import ADAPTERS, obo
from rddc_dms.model import raw_key


def read(store, prefix, version):
    """Return the rows of a registered release by table."""
    manifest = store.get_json(raw_key(prefix, version, "manifest.json"))
    paths = [store.get(raw_key(prefix, version, f["name"]))
             for f in manifest["files"]]
    tables = defaultdict(list)
    for table, row in ADAPTERS[prefix].read(paths, prefix):
        tables[table].append(row)
    return tables


def test_obo_hp(releases):
    tables = read(releases, "hp", "2026-09-01")
    terms = {row[0]: row for row in tables["term"]}
    assert terms["hp:0001250"] == (
        "hp:0001250", "Seizure",
        'An intermittent "abnormality" of nervous system physiology.', False)
    assert terms["hp:0000001"][3] is True
    assert ("hp:0001250", "Fits", "related", "layperson",
            "ORCID:0000-0000-0000-0000") in tables["synonym"]
    assert ("hp:0001250", "Epileptic seizure", "exact", None,
            None) in tables["synonym"]
    assert ("hp:0001250", "rdfs:subClassOf", "hp:0012638") in tables["edge"]
    assert ("hp:0001250", "oboinowl:hasDbXref", "snomedct:91175000",
            "semapv:UnspecifiedMatching") in tables["mapping"]
    assert ("hp:0001250", "oboinowl:hasDbXref", "icdo:8000/3",
            "semapv:UnspecifiedMatching") in tables["mapping"]
    assert tables["subset"] == [("hp:0001250", "hposlim_core")]
    assert sorted(tables["replacement"]) == [
        ("hp:0000001", "replaced_by", "hp:0001250"),
        ("hp:0002279", "merged_into", "hp:0001250")]


def test_obo_mondo_qualifiers_and_relations(releases):
    tables = read(releases, "mondo", "2026-11-03")
    # Terms with other prefixes, such as imported BFO terms, are skipped
    assert {row[0] for row in tables["term"]} == {"mondo:0000001",
                                                   "mondo:0005148"}
    assert sorted(tables["mapping"]) == [
        ("mondo:0005148", "oboinowl:hasDbXref", "ncit:C26747",
         "semapv:UnspecifiedMatching"),
        ("mondo:0005148", "skos:closeMatch", "omim:125853",
         "semapv:UnspecifiedMatching"),
        ("mondo:0005148", "skos:exactMatch", "doid:9352",
         "semapv:ManualMappingCuration"),
        ("mondo:0005148", "skos:narrowMatch", "icd10cm:E11",
         "semapv:ManualMappingCuration"),
    ]
    # The part_of typedef is resolved to its xref, and the relation to a
    # URL is skipped
    assert sorted(tables["edge"]) == [
        ("mondo:0005148", "bfo:0000050", "mondo:0000001"),
        ("mondo:0005148", "rdfs:subClassOf", "mondo:0000001"),
        ("mondo:0005148", "ro:0004003", "hgnc:6091"),
    ]


def test_obo_reads_mondo_xrefs_untyped(releases):
    manifest = releases.get_json(raw_key("mondo", "2026-11-03",
                                         "manifest.json"))
    paths = [releases.get(raw_key("mondo", "2026-11-03", f["name"]))
             for f in manifest["files"]]
    mappings = [row for table, row in obo.read(paths, "mondo")
                if table == "mapping"]
    assert ("mondo:0005148", "oboinowl:hasDbXref", "icd10cm:E11",
            "semapv:UnspecifiedMatching") in mappings
    assert not any(row[1] == "skos:narrowMatch" for row in mappings)


def test_rxnorm(releases):
    tables = read(releases, "rxnorm", "2026-12-07")
    assert tables["term"] == [
        ("rxnorm:161", "acetaminophen", None, False),
        ("rxnorm:198440", "acetaminophen 500 MG Oral Tablet", None, False)]
    assert tables["subset"] == [("rxnorm:161", "tty:IN"),
                                ("rxnorm:198440", "tty:SCD")]
    # The suppressed DRUGBANK atom and the concept with no RxNorm name are
    # omitted
    assert tables["synonym"] == [
        ("rxnorm:161", "Acetaminophen", "exact", "IN", "MMSL"),
        ("rxnorm:161", "acetaminophen", "exact", "RXN_IN", "ATC"),
        ("rxnorm:161", "APAP", "exact", "SY", "RXNORM"),
        ("rxnorm:161", "Paracetamol (substance)", "exact", "FN",
         "SNOMEDCT_US"),
        ("rxnorm:161", "Paracetamol", "exact", "PT", "SNOMEDCT_US"),
        ("rxnorm:198440", "Acetaminophen 500 mg tablet", "exact", "PSN",
         "RXNORM")]
    assert tables["mapping"] == [
        ("rxnorm:161", "skos:exactMatch", "atc:N02BE01",
         "semapv:UnspecifiedMatching"),
        # One mapping for the two atoms with the same SNOMED CT code
        ("rxnorm:161", "skos:exactMatch", "snomedct:387517004",
         "semapv:UnspecifiedMatching"),
        ("rxnorm:198440", "skos:narrowMatch", "ndc:00000000001",
         "semapv:UnspecifiedMatching")]
    # Atom-level relations are omitted
    assert tables["edge"] == [
        ("rxnorm:198440", "rxnorm.rela:has_ingredient", "rxnorm:161")]
    assert tables["replacement"] == [
        ("rxnorm:100", "replaced_by", "rxnorm:161"),
        ("rxnorm:101", "consider", "rxnorm:198440")]


def test_snomedct(releases):
    tables = read(releases, "snomedct", "2026-09-01")
    terms = {row[0]: row for row in tables["term"]}
    assert terms["snomedct:73211009"] == (
        "snomedct:73211009", "Diabetes mellitus", "A metabolic disease.",
        False)
    assert terms["snomedct:100"] == ("snomedct:100", None, None, True)
    # The GB-only and the inactive synonyms are omitted
    assert sorted(tables["synonym"]) == [
        ("snomedct:73211009", "DM - Diabetes mellitus", "exact",
         "acceptable", None),
        ("snomedct:73211009", "Diabetes mellitus (disorder)", "exact",
         "fsn", None)]
    assert tables["subset"] == [("snomedct:73211009", "semtag:disorder")]
    # Stated and inactive relationships are omitted
    assert sorted(tables["edge"]) == [
        ("snomedct:404684003", "rdfs:subClassOf", "snomedct:138875005"),
        ("snomedct:73211009", "rdfs:subClassOf", "snomedct:404684003"),
        ("snomedct:73211009", "snomedct:363698007", "snomedct:113331007")]
    assert tables["replacement"] == [
        ("snomedct:100", "replaced_by", "snomedct:73211009"),
        ("snomedct:100", "consider", "snomedct:404684003")]
