"""Read the standards registry, the list of resources and their sources."""

import hashlib
from pathlib import Path

import requests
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
        path = config.home() / "registry" / f"{key}.yaml"
        if not path.is_file():
            response = requests.get(url, timeout=60)
            response.raise_for_status()
            path.parent.mkdir(parents=True, exist_ok=True)
            partial = path.with_name(path.name + ".partial")
            partial.write_bytes(response.content)
            partial.rename(path)
    else:
        path = Path(url)
    standards = yaml.safe_load(path.read_text())["standards"]
    return {entry["bioregistryPrefix"]: entry for entry in standards
            if entry.get("bioregistryPrefix")}
