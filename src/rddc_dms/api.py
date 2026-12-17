"""HTTP API for looking up concepts in a release set."""

import json
from pathlib import Path

import bioregistry
from fastapi import Depends, FastAPI, Header, Query, Request
from fastapi.responses import JSONResponse
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, Field

from rddc_dms import __version__, config, db
from rddc_dms.model import normalize_curie

MAX_LIMIT = 1000


class ApiError(Exception):
    """An error returned to the caller as {"error": code, "message": ...}."""

    def __init__(self, status: int, code: str, message: str, **details):
        self.status = status
        self.code = code
        self.message = message
        self.details = details

    def body(self) -> dict:
        """Return the JSON body of the error."""
        return {"error": self.code, "message": self.message, **self.details}


class TermsRequest(BaseModel):
    """Body of a batch term lookup."""

    release_set: str
    curies: list[str] = Field(max_length=MAX_LIMIT)


def create_app(database_url: str | None = None,
               tokens_path: str | None = None) -> FastAPI:
    """Return the API application."""
    pool = ConnectionPool(database_url or config.get("DMS_DATABASE_URL"),
                          kwargs={"autocommit": True}, open=True)
    tokens_file = Path(tokens_path or config.get("DMS_TOKENS"))
    tokens = json.loads(tokens_file.read_text())

    def authorize(authorization: str = Header("")) -> None:
        token = authorization.removeprefix("Bearer ").strip()
        if token not in tokens:
            raise ApiError(401, "unauthorized",
                           "Missing or unknown bearer token")

    app = FastAPI(title="RDDC Data Model Store: ontologies and terminologies",
                  version=__version__, dependencies=[Depends(authorize)])

    @app.exception_handler(ApiError)
    def handle_api_error(request: Request, error: ApiError):
        return JSONResponse(error.body(), status_code=error.status)

    def connection():
        with pool.connection() as conn:
            yield conn

    @app.get("/release-sets")
    def list_release_sets(conn=Depends(connection)):
        """List release sets and their members."""
        return db.list_release_sets(conn)

    @app.post("/terms")
    def get_terms(body: TermsRequest, conn=Depends(connection)):
        """Return the records of up to 1000 concepts, and errors for others."""
        members = _members(conn, body.release_set)
        by_snapshot, errors = {}, []
        for raw in body.curies:
            try:
                curie = _normalize(raw)
                snapshot = _snapshot(members, _prefix(curie))
            except ApiError as error:
                errors.append({"curie": raw, **error.body()})
                continue
            by_snapshot.setdefault(snapshot, []).append(curie)
        terms = []
        for snapshot, curies in by_snapshot.items():
            records, replacements = _term_records(conn, snapshot, curies)
            for curie in curies:
                if curie in records:
                    terms.append(records[curie])
                else:
                    error = _term_not_found(curie, snapshot, replacements)
                    errors.append({"curie": curie, **error.body()})
        return {"release_set": body.release_set, "terms": terms,
                "errors": errors}

    @app.get("/terms/{curie:path}/ancestors")
    def ancestors(curie: str, release_set: str, conn=Depends(connection)):
        """List the ancestors of a concept, nearest first."""
        return _relatives(conn, curie, release_set, "ancestor")

    @app.get("/terms/{curie:path}/descendants")
    def descendants(curie: str, release_set: str, conn=Depends(connection)):
        """List the descendants of a concept, nearest first."""
        return _relatives(conn, curie, release_set, "descendant")

    @app.get("/terms/{curie:path}/mappings")
    def mappings(curie: str, release_set: str, conn=Depends(connection)):
        """List mappings of a concept in all snapshots of a release set."""
        curie = _normalize(curie)
        snapshots = list(_members(conn, release_set).values())
        rows = conn.execute(
            "SELECT snapshot, subject_id, predicate_id, object_id, "
            "mapping_justification FROM dms.mapping "
            "WHERE snapshot = ANY(%(snapshots)s) "
            "AND (subject_id = %(curie)s OR object_id = %(curie)s) "
            "ORDER BY snapshot, subject_id, object_id, predicate_id",
            {"snapshots": snapshots, "curie": curie})
        columns = ("snapshot", "subject_id", "predicate_id", "object_id",
                   "mapping_justification")
        return {"snapshots": snapshots,
                "results": [dict(zip(columns, row)) for row in rows]}

    @app.get("/terms/{curie:path}")
    def get_term(curie: str, release_set: str, conn=Depends(connection)):
        """Return a concept with its synonyms, subsets, edges and mappings."""
        curie = _normalize(curie)
        snapshot = _snapshot(_members(conn, release_set), _prefix(curie))
        records, replacements = _term_records(conn, snapshot, [curie])
        if curie not in records:
            raise _term_not_found(curie, snapshot, replacements)
        return records[curie]

    @app.get("/search")
    def search(q: str, release_set: str,
               prefix: list[str] = Query(default=[]),
               limit: int = Query(20, ge=1, le=MAX_LIMIT),
               conn=Depends(connection)):
        """Find non-obsolete concepts whose name or a synonym matches q.

        The score is pg_trgm word similarity of the lowercased texts: how
        well q matches the most similar part of a name or synonym. Concepts
        are listed once, with their best matching text, and ties are broken
        by the similarity of the whole text.
        """
        members = _members(conn, release_set)
        if prefix:
            snapshots = [_snapshot(members, _normalize_prefix(p))
                         for p in prefix]
        else:
            snapshots = list(members.values())
        query = """
            WITH matches AS (
                SELECT snapshot, curie, name AS text, 'name' AS field
                FROM dms.term WHERE snapshot = ANY(%(snapshots)s)
                AND lower(%(q)s) <%% lower(name)
                UNION ALL
                SELECT snapshot, curie, text, 'synonym'
                FROM dms.synonym WHERE snapshot = ANY(%(snapshots)s)
                AND lower(%(q)s) <%% lower(text)
            ), best AS (
                SELECT DISTINCT ON (snapshot, curie) snapshot, curie, text,
                    field, word_similarity(lower(%(q)s), lower(text)) AS score,
                    similarity(lower(%(q)s), lower(text)) AS whole
                FROM matches ORDER BY snapshot, curie, score DESC, whole DESC
            )
            SELECT b.curie, t.name, b.text, b.field, b.score, b.snapshot
            FROM best b JOIN dms.term t USING (snapshot, curie)
            WHERE NOT t.obsolete
            ORDER BY b.score DESC, b.whole DESC, b.curie
            LIMIT %(limit)s
        """
        rows = conn.execute(query, {"snapshots": snapshots, "q": q,
                                    "limit": limit})
        columns = ("curie", "name", "matched_text", "matched_field",
                   "score", "snapshot")
        return {"snapshots": snapshots,
                "results": [dict(zip(columns, row)) for row in rows]}

    return app


def _members(conn, name: str) -> dict[str, str]:
    """Return the snapshots of a release set by prefix."""
    release_set = db.get_release_set(conn, name)
    if release_set is None:
        raise ApiError(404, "release_set_not_found",
                       f"No release set {name}")
    return {m["prefix"]: m["snapshot"] for m in release_set["members"]}


def _snapshot(members: dict, prefix: str) -> str:
    """Return the snapshot of a release set for a prefix."""
    if prefix not in members:
        raise ApiError(404, "prefix_not_in_release_set",
                       f"The release set has no snapshot for {prefix}")
    return members[prefix]


def _prefix(curie: str) -> str:
    return curie.split(":", 1)[0]


def _normalize_prefix(prefix: str) -> str:
    return bioregistry.normalize_prefix(prefix) or prefix


def _normalize(curie: str) -> str:
    normalized = normalize_curie(curie)
    if normalized is None:
        raise ApiError(400, "invalid_curie",
                       f"{curie} is not a CURIE that Bioregistry normalizes")
    return normalized


def _term_not_found(curie: str, snapshot: str, replacements: dict
                    ) -> ApiError:
    return ApiError(404, "term_not_found", f"No {curie} in {snapshot}",
                    snapshot=snapshot,
                    replacements=replacements.get(curie, []))


# Lists in a term record: query, and the columns of each item
_RECORD_LISTS = {
    "synonyms": (
        "SELECT curie, text, scope, type, origin FROM dms.synonym "
        "WHERE snapshot = %s AND curie = ANY(%s)",
        ("text", "scope", "type", "origin")),
    "subsets": (
        "SELECT curie, subset FROM dms.subset "
        "WHERE snapshot = %s AND curie = ANY(%s) ORDER BY subset",
        None),
    "edges": (
        "SELECT subject, predicate, object FROM dms.edge "
        "WHERE snapshot = %s AND subject = ANY(%s) "
        "ORDER BY predicate, object",
        ("predicate", "object")),
    "mappings": (
        "SELECT subject_id, predicate_id, object_id, "
        "mapping_justification FROM dms.mapping "
        "WHERE snapshot = %s AND subject_id = ANY(%s) ORDER BY object_id",
        ("predicate_id", "object_id", "mapping_justification")),
}


def _term_records(conn, snapshot: str, curies: list[str]
                  ) -> tuple[dict, dict]:
    """Return concept records, and replacements of all CURIEs by CURIE."""
    records = {}
    for curie, name, definition, obsolete in conn.execute(
            "SELECT curie, name, definition, obsolete FROM dms.term "
            "WHERE snapshot = %s AND curie = ANY(%s)", (snapshot, curies)):
        records[curie] = {
            "curie": curie, "snapshot": snapshot, "name": name,
            "definition": definition, "obsolete": obsolete,
            **{key: [] for key in _RECORD_LISTS}, "replacements": []}
    for key, (query, columns) in _RECORD_LISTS.items():
        for curie, *values in conn.execute(query, (snapshot,
                                                   list(records))):
            item = values[0] if columns is None else dict(zip(columns,
                                                              values))
            records[curie][key].append(item)
    replacements = {}
    for curie, relation, target in conn.execute(
            "SELECT curie, relation, target FROM dms.replacement "
            "WHERE snapshot = %s AND curie = ANY(%s) ORDER BY relation, "
            "target", (snapshot, curies)):
        replacements.setdefault(curie, []).append(
            {"relation": relation, "target": target})
    for curie, record in records.items():
        record["replacements"] = replacements.get(curie, [])
    return records, replacements


def _relatives(conn, curie: str, release_set: str, kind: str) -> dict:
    """Return the ancestors or descendants of a concept."""
    curie = _normalize(curie)
    snapshot = _snapshot(_members(conn, release_set), _prefix(curie))
    records, replacements = _term_records(conn, snapshot, [curie])
    if curie not in records:
        raise _term_not_found(curie, snapshot, replacements)
    start, other = (("curie", "ancestor") if kind == "ancestor"
                    else ("ancestor", "curie"))
    rows = conn.execute(
        f"SELECT a.{other}, t.name, a.distance FROM dms.ancestor a "
        f"LEFT JOIN dms.term t ON t.snapshot = a.snapshot "
        f"AND t.curie = a.{other} "
        f"WHERE a.snapshot = %s AND a.{start} = %s AND a.distance > 0 "
        f"ORDER BY a.distance, a.{other}", (snapshot, curie))
    results = [{"curie": c, "name": n, "distance": d} for c, n, d in rows]
    return {"snapshot": snapshot, "results": results}
