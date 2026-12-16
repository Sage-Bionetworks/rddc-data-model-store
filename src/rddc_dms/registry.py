"""Read the standards registry, the list of resources and their sources."""

import hashlib
from pathlib import Path

import pystow
import yaml

from rddc_dms import config


def load_registry(url: str | None = None) -> dict[str, dict]:
    """Return the registry entries by Bioregistry prefix.

    A registry URL is downloaded once and cached under a name derived from
    the URL, so a URL pinned to a commit is never downloaded again.
    """
    url = url or config.get("DMS_REGISTRY")
    if url.startswith(("http://", "https://")):
        key = hashlib.sha256(url.encode()).hexdigest()[:12]
        path = pystow.ensure("rddc_dms", "registry", key, url=url)
    else:
        path = Path(url)
    standards = yaml.safe_load(path.read_text())["standards"]
    return {entry["bioregistryPrefix"]: entry for entry in standards
            if entry.get("bioregistryPrefix")}

