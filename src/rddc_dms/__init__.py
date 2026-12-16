"""Versioned ontologies and terminologies for the RDDC Data Model Store."""

import subprocess
from datetime import datetime, timezone
from pathlib import Path

__version__ = "0.1.0"


def code_version() -> str:
    """Return the package version and, in a git checkout, the commit."""
    result = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"], cwd=Path(__file__).parent,
        capture_output=True, text=True, check=False)
    if result.returncode:
        return f"rddc-dms {__version__}"
    return f"rddc-dms {__version__} (git {result.stdout.strip()})"


def utc_now() -> str:
    """Return the current UTC time in ISO 8601 format."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
