-- Schema of the Data Model Store's ontology and terminology tables.
-- Rows of the content tables belong to a loaded snapshot.

CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE SCHEMA dms;
SET search_path = dms, public;

CREATE TABLE snapshot (
    snapshot  text PRIMARY KEY,
    prefix    text NOT NULL,
    version   text NOT NULL,
    build     int  NOT NULL,
    manifest  jsonb NOT NULL,
    tables    jsonb NOT NULL,
    loaded_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE release_set (
    name       text PRIMARY KEY,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE release_member (
    release_set text NOT NULL REFERENCES release_set ON DELETE CASCADE,
    prefix      text NOT NULL,
    snapshot    text NOT NULL REFERENCES snapshot,
    PRIMARY KEY (release_set, prefix)
);

CREATE TABLE term (
    snapshot text NOT NULL REFERENCES snapshot ON DELETE CASCADE,
    curie text NOT NULL, name text, definition text,
    obsolete boolean NOT NULL,
    PRIMARY KEY (snapshot, curie)
);
CREATE INDEX ON term USING gin (lower(name) gin_trgm_ops);

CREATE TABLE synonym (
    snapshot text NOT NULL REFERENCES snapshot ON DELETE CASCADE,
    curie text NOT NULL, text text NOT NULL, scope text NOT NULL,
    type text, origin text
);
CREATE INDEX ON synonym (snapshot, curie);
CREATE INDEX ON synonym USING gin (lower(text) gin_trgm_ops);

CREATE TABLE subset (
    snapshot text NOT NULL REFERENCES snapshot ON DELETE CASCADE,
    curie text NOT NULL, subset text NOT NULL
);
CREATE INDEX ON subset (snapshot, curie);

CREATE TABLE edge (
    snapshot text NOT NULL REFERENCES snapshot ON DELETE CASCADE,
    subject text NOT NULL, predicate text NOT NULL, object text NOT NULL
);
CREATE INDEX ON edge (snapshot, subject);

CREATE TABLE mapping (
    snapshot text NOT NULL REFERENCES snapshot ON DELETE CASCADE,
    subject_id text NOT NULL, predicate_id text NOT NULL,
    object_id text NOT NULL, mapping_justification text NOT NULL
);
CREATE INDEX ON mapping (snapshot, subject_id);
CREATE INDEX ON mapping (object_id);

CREATE TABLE replacement (
    snapshot text NOT NULL REFERENCES snapshot ON DELETE CASCADE,
    curie text NOT NULL, relation text NOT NULL, target text NOT NULL
);
CREATE INDEX ON replacement (snapshot, curie);

CREATE TABLE ancestor (
    snapshot text NOT NULL REFERENCES snapshot ON DELETE CASCADE,
    curie text NOT NULL, ancestor text NOT NULL, distance int NOT NULL
);
CREATE INDEX ON ancestor (snapshot, curie);
CREATE INDEX ON ancestor (snapshot, ancestor);
