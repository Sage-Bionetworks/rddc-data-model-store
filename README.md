# rddc-data-model-store

Versioned storage of ontologies and terminologies for the RDDC Data Model
Store, with an API for looking up concepts in a fixed set of versions.

## Concepts

- **Resource**: an ontology or terminology, identified by its Bioregistry
  prefix. The resources and where to obtain them are read from the RDDC
  standards registry (`standards_registry.yaml` in rddc-model).
- **Release**: one version of a resource as its source distributes it. Its
  files are stored as downloaded and never changed, with a manifest of their
  source, retrieval time, license and checksums.
- **Snapshot**: the tables built from one release by its source adapter:
  terms, synonyms, subsets, edges, mappings, replacements and the subclass
  closure. A snapshot is identified as `PREFIX/VERSION/BUILD`, and
  rebuilding a release creates a new snapshot rather than changing one.
- **Release set**: a named set of loaded snapshots, at most one per resource,
  fixed when it is created. Consumers pin a release set, so their results can
  be reproduced, and a new release is adopted by creating a new release set.

Terms are identified by CURIEs in Bioregistry's standard form.

## Installation

The package has optional dependency groups, so that each deployment installs
only what it uses:

| Group | For |
|---|---|
| `api` | serving the HTTP API |
| `pipeline` | the `rddc-dms` command: fetching, building and loading |
| `s3` | a store in S3 |
| `client` | the Python client |
| `tests` | all of the above, and pytest |

For example, `pip install "rddc-dms[api]"` for an API server, or
`pip install -e ".[tests]"` for development. The API reads only from Postgres,
and runs with `uvicorn --factory rddc_dms.api:create_app`.

## Configuration

`DMS_HOME` contains the default store and token file, the downloaded
registry, and the local copies of files read from an S3 store.

| Variable | Content |
|---|---|
| `DMS_HOME` | directory of local files, by default `~/.data/rddc_dms` |
| `DMS_STORE` | local directory or `s3://bucket/prefix` for releases and snapshots, by default `$DMS_HOME/store` |
| `DMS_DATABASE_URL` | Postgres database |
| `DMS_REGISTRY` | URL or path of the standards registry, by default at a fixed rddc-model commit |
| `DMS_TOKENS` | JSON file of API tokens, `{"TOKEN": {"user": "NAME"}}`, by default `$DMS_HOME/tokens.json` |
| `UMLS_API_KEY` | UTS API key, for resources distributed by the NLM |

## Usage

```
rddc-dms fetch PREFIX...                  # download the latest releases
rddc-dms list                             # releases in the store and builds
rddc-dms build PREFIX VERSION             # build a snapshot of a release
rddc-dms init-db                          # once, create the database schema
rddc-dms load SNAPSHOT...                 # load snapshots into Postgres
rddc-dms release create NAME SNAPSHOT...  # create a release set
rddc-dms serve                            # run the API locally
```

A release obtained by hand is added with
`rddc-dms register PREFIX VERSION FILE... --source-url URL`. Each command has
`--help`.

## API and client

The OpenAPI documentation is served at `/docs`. Every concept endpoint takes a
`release_set` parameter and a bearer token.

```python
from rddc_dms.client import Client

client = Client(URL, TOKEN, RELEASE_SET)
client.term(CURIE)            # name, definition, synonyms, edges, mappings
client.descendants(CURIE)
client.mappings(CURIE)
client.search(TEXT, prefix=[PREFIX])
```

## Adding a resource

A resource needs an entry in the standards registry, a fetcher for the
entry's `versionSelectionMethod` in `fetch.py`, and an adapter for its source
format in `adapters/`. An adapter is a module with a function
`read(paths, prefix)` that yields `(table, row)` pairs, which are validated
against the data model in `model.py` when the snapshot is built.

## Tests

```
pytest
```

The tests use small synthetic releases in each source format. The database and
API tests also need `DMS_TEST_DATABASE_URL`, a Postgres database whose `dms`
schema the tests drop and recreate.
