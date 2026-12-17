"""Tests of loading, release sets and the API, against a Postgres database.

Set DMS_TEST_DATABASE_URL to a database the tests may change. The tests drop
and recreate its dms schema.
"""

import json
import os

import psycopg
import pytest
from fastapi.testclient import TestClient

from rddc_dms import db
from rddc_dms.api import create_app
from rddc_dms.build import build
from rddc_dms.client import Client, DmsError

DATABASE_URL = os.environ.get("DMS_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL,
                                reason="DMS_TEST_DATABASE_URL is not set")

TOKENS = {"open-token": {"user": "reader"}}


@pytest.fixture
def conn(releases):
    with db.connect(DATABASE_URL) as conn:
        conn.execute("DROP SCHEMA IF EXISTS dms CASCADE")
        db.init_schema(conn)
        for prefix, version in [("hp", "2026-09-01"),
                                ("snomedct", "2026-09-01")]:
            snapshot = build(releases, prefix, version)["snapshot"]
            db.load(conn, releases, snapshot)
        db.create_release_set(conn, "test-1", ["hp/2026-09-01/1",
                                               "snomedct/2026-09-01/1"])
        yield conn


@pytest.fixture
def api(conn, tmp_path):
    tokens = tmp_path / "tokens.json"
    tokens.write_text(json.dumps(TOKENS))
    app = create_app(DATABASE_URL, str(tokens))
    return TestClient(app, headers={"Authorization": "Bearer open-token"})


def get(api, path, token="open-token", **params):
    return api.get(path, params={"release_set": "test-1", **params},
                   headers={"Authorization": f"Bearer {token}"})


def test_term(api):
    response = get(api, "/terms/HP:0001250")
    assert response.status_code == 200
    term = response.json()
    assert term["curie"] == "hp:0001250"
    assert term["snapshot"] == "hp/2026-09-01/1"
    assert {"text": "Fits", "scope": "related", "type": "layperson",
            "origin": "ORCID:0000-0000-0000-0000"} in term["synonyms"]
    assert term["edges"] == [{"predicate": "rdfs:subClassOf",
                              "object": "hp:0012638"}]
    assert term["subsets"] == ["hposlim_core"]
    assert len(term["mappings"]) == 3


@pytest.mark.parametrize("path, params, status, error", [
    ("/terms/nonsense", {}, 400, "invalid_curie"),
    ("/terms/MONDO:0005148", {}, 404, "prefix_not_in_release_set"),
    ("/terms/HP:0001250", {"release_set": "nope"}, 404,
     "release_set_not_found"),
])
def test_errors(api, path, params, status, error):
    response = get(api, path, **params)
    assert response.status_code == status
    assert response.json()["error"] == error


def test_search_limit_must_be_positive(api):
    assert get(api, "/search", q="seizure", limit=0).status_code == 422


def test_unknown_token(api):
    response = get(api, "/terms/HP:0001250", token="wrong")
    assert response.status_code == 401


def test_term_not_found_lists_replacements(api):
    response = get(api, "/terms/HP:0002279")
    assert response.status_code == 404
    assert response.json()["replacements"] == [
        {"relation": "merged_into", "target": "hp:0001250"}]


def test_term_of_a_second_snapshot(api):
    response = get(api, "/terms/SNOMEDCT_US:73211009")
    assert response.json()["name"] == "Diabetes mellitus"


def test_batch_terms(api):
    response = api.post("/terms", json={
        "release_set": "test-1",
        "curies": ["HP:0001250", "hp:0002279", "MONDO:1", "snomedct:100"]})
    body = response.json()
    assert [t["curie"] for t in body["terms"]] == [
        "hp:0001250", "snomedct:100"]
    assert [(e["curie"], e["error"]) for e in body["errors"]] == [
        ("MONDO:1", "prefix_not_in_release_set"),
        ("hp:0002279", "term_not_found")]


def test_ancestors_and_descendants(api):
    descendants = get(api, "/terms/hp:0000118/descendants").json()
    assert [(r["curie"], r["distance"]) for r in descendants["results"]] == [
        ("hp:0012638", 1), ("hp:0001250", 2)]
    ancestors = get(api, "/terms/hp:0001250/ancestors").json()
    assert [r["curie"] for r in ancestors["results"]] == [
        "hp:0012638", "hp:0000118"]


def test_mappings_by_object(api):
    body = get(api, "/terms/umls:C0036572/mappings").json()
    assert [r["subject_id"] for r in body["results"]] == ["hp:0001250"]
    assert body["snapshots"] == ["hp/2026-09-01/1", "snomedct/2026-09-01/1"]


@pytest.mark.parametrize("curie", ["ICDO:8000/3", "icdo:8000%2F3"])
def test_mappings_of_a_curie_with_a_slash(api, curie):
    body = get(api, f"/terms/{curie}/mappings").json()
    assert [r["subject_id"] for r in body["results"]] == ["hp:0001250"]


def test_search(api):
    results = get(api, "/search", q="seizures").json()["results"]
    assert results[0]["curie"] == "hp:0001250"
    synonym = get(api, "/search", q="epileptic seizure").json()["results"]
    assert synonym[0]["matched_field"] == "synonym"
    found = get(api, "/search", q="diabetes", prefix="SNOMEDCT").json()
    assert [r["curie"] for r in found["results"]] == ["snomedct:73211009"]
    assert found["snapshots"] == ["snomedct/2026-09-01/1"]


def test_release_set_rules(conn):
    with pytest.raises(psycopg.errors.UniqueViolation):
        db.create_release_set(conn, "test-1", ["hp/2026-09-01/1"])
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        db.create_release_set(conn, "test-2", ["hp/2026-09-01/9"])
    with pytest.raises(psycopg.errors.UniqueViolation):
        db.create_release_set(conn, "test-2", ["hp/2026-09-01/1",
                                               "hp/2026-09-01/1"])
    # A failed creation leaves no release set behind
    assert [r["name"] for r in db.list_release_sets(conn)] == ["test-1"]
    assert db.get_release_set(conn, "test-1")["members"][0] == {
        "prefix": "hp", "snapshot": "hp/2026-09-01/1"}


def test_unload(conn):
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        db.unload(conn, "hp/2026-09-01/1")
    db.delete_release_set(conn, "test-1")
    db.unload(conn, "hp/2026-09-01/1")
    term_rows = conn.execute("SELECT count(*) FROM dms.term "
                             "WHERE snapshot = 'hp/2026-09-01/1'").fetchone()
    assert term_rows == (0,)
    with pytest.raises(ValueError, match="not loaded"):
        db.unload(conn, "hp/2026-09-01/1")
    with pytest.raises(ValueError, match="No release set"):
        db.delete_release_set(conn, "test-1")


def test_load_keeps_nulls_and_values(conn):
    rows = conn.execute(
        "SELECT curie, name, definition, obsolete FROM dms.term "
        "WHERE snapshot = 'hp/2026-09-01/1' ORDER BY curie").fetchall()
    assert ("hp:0000001", "obsolete abnormality", None, True) in rows
    distance = conn.execute(
        "SELECT distance FROM dms.ancestor WHERE snapshot = "
        "'hp/2026-09-01/1' AND curie = 'hp:0001250' "
        "AND ancestor = 'hp:0000118'").fetchone()
    assert distance == (2,)


def test_loading_a_snapshot_twice_fails(conn, releases):
    with pytest.raises(psycopg.errors.UniqueViolation):
        db.load(conn, releases, "hp/2026-09-01/1")
    count = conn.execute("SELECT count(*) FROM dms.term "
                         "WHERE snapshot = 'hp/2026-09-01/1'").fetchone()
    assert count == (4,)


def test_client(api):
    client = Client("", "open-token", "test-1", http=api)
    assert client.term("HP:0001250")["name"] == "Seizure"
    assert [r["curie"] for r in client.descendants("hp:0000118")] == [
        "hp:0012638", "hp:0001250"]
    assert client.search("seizure")[0]["curie"] == "hp:0001250"
    assert len(client.mappings("ICDO:8000/3")) == 1
    with pytest.raises(DmsError, match="prefix_not_in_release_set"):
        client.term("MONDO:0005148")
