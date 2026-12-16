"""Settings, read from environment variables."""

import os
from pathlib import Path

DATA_DIR = Path.home() / ".data" / "rddc_dms"

# The RDDC standards registry at a fixed rddc-model commit
REGISTRY_URL = (
    "https://raw.githubusercontent.com/Sage-Bionetworks/rddc-model/"
    "846c636871dfa91140a854298fdb46a3805cedbb/"
    "src/data/standards_registry.yaml"
)

DEFAULTS = {
    # A local directory or an s3://bucket/prefix URL
    "DMS_STORE": str(DATA_DIR / "store"),
    "DMS_DATABASE_URL": "postgresql:///rddc_dms",
    # A URL or local path of the standards registry
    "DMS_REGISTRY": REGISTRY_URL,
    # JSON file mapping API tokens to {"user": ...}
    "DMS_TOKENS": str(DATA_DIR / "tokens.json"),
    "UMLS_API_KEY": None,
}


def get(name: str) -> str | None:
    """Return a setting from the environment, or its default."""
    return os.environ.get(name, DEFAULTS[name])
