"""Load snapshots into Postgres and manage release sets."""

import csv
import gzip
from datetime import timezone
from importlib.resources import files

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb

from rddc_dms import config
from rddc_dms.model import TABLES, parse_snapshot, raw_key, sha256, tables_key
from rddc_dms.store import Store


def connect(url: str | None = None) -> psycopg.Connection:
    """Return a connection to the database, in autocommit mode.

    Changes that span several statements are made in explicit transactions.
    """
    return psycopg.connect(url or config.get("DMS_DATABASE_URL"),
                           autocommit=True)


def init_schema(conn: psycopg.Connection) -> None:
    """Create the dms schema and its tables."""
    with conn.transaction():
        conn.execute(files("rddc_dms").joinpath("schema.sql").read_text())


def load(conn: psycopg.Connection, store: Store, snapshot: str) -> None:
    """Load the tables of a snapshot from the store."""
    prefix, version, build = parse_snapshot(snapshot)
    info = store.get_json(tables_key(snapshot, "tables.json"))
    manifest = store.get_json(raw_key(prefix, version, "manifest.json"))
    with conn.transaction():
        conn.execute(
            "INSERT INTO dms.snapshot (snapshot, prefix, version, build, "
            "manifest, tables) VALUES (%s, %s, %s, %s, %s, %s)",
            (snapshot, prefix, version, build, Jsonb(manifest), Jsonb(info)))
        for table, columns in TABLES.items():
            path = store.get(tables_key(snapshot, f"{table}.tsv.gz"))
            if sha256(path) != info["tables"][table]["sha256"]:
                raise ValueError(f"{path} does not match tables.json")
            copy = sql.SQL("COPY {} (snapshot, {}) FROM STDIN").format(
                sql.Identifier("dms", table),
                sql.SQL(", ").join(map(sql.Identifier, columns)))
            with conn.cursor().copy(copy) as writer, \
                    gzip.open(path, "rt", newline="") as file:
                rows = csv.reader(file, delimiter="\t")
                next(rows)
                for row in rows:
                    # Only nullable columns can be empty
                    writer.write_row([snapshot, *(v or None for v in row)])


def unload(conn: psycopg.Connection, snapshot: str) -> None:
    """Delete a snapshot's rows, unless a release set has the snapshot."""
    deleted = conn.execute("DELETE FROM dms.snapshot WHERE snapshot = %s",
                           (snapshot,)).rowcount
    if not deleted:
        raise ValueError(f"{snapshot} is not loaded")


def create_release_set(conn: psycopg.Connection, name: str,
                       snapshots: list[str]) -> None:
    """Create a release set of loaded snapshots, at most one per prefix."""
    with conn.transaction():
        conn.execute("INSERT INTO dms.release_set (name) VALUES (%s)",
                     (name,))
        for snapshot in snapshots:
            conn.execute("INSERT INTO dms.release_member VALUES (%s, %s, %s)",
                         (name, parse_snapshot(snapshot)[0], snapshot))


def delete_release_set(conn: psycopg.Connection, name: str) -> None:
    """Delete a release set."""
    deleted = conn.execute("DELETE FROM dms.release_set WHERE name = %s",
                           (name,)).rowcount
    if not deleted:
        raise ValueError(f"No release set {name}")


def get_release_set(conn: psycopg.Connection, name: str) -> dict | None:
    """Return a release set with its members, or None if there is none."""
    row = conn.execute("SELECT created_at FROM dms.release_set "
                       "WHERE name = %s", (name,)).fetchone()
    if row is None:
        return None
    members = conn.execute(
        "SELECT prefix, snapshot FROM dms.release_member "
        "WHERE release_set = %s ORDER BY prefix", (name,)).fetchall()
    return {
        "name": name,
        "created_at": row[0].astimezone(timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"),
        "members": [{"prefix": prefix, "snapshot": snapshot}
                    for prefix, snapshot in members],
    }


def list_release_sets(conn: psycopg.Connection) -> list[dict]:
    """Return all release sets with their members."""
    names = conn.execute(
        "SELECT name FROM dms.release_set ORDER BY name").fetchall()
    return [get_release_set(conn, name) for (name,) in names]
