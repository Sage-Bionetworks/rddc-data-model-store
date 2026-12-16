"""Download releases into the store, with a manifest of their provenance.

There is one fetcher per versionSelectionMethod of the standards registry.
A fetcher finds a release and downloads it.
"""

import logging
import tempfile
from dataclasses import dataclass
from pathlib import Path

import httpx

from rddc_dms import code_version, config, utc_now
from rddc_dms.model import raw_key, sha256
from rddc_dms.store import Store

logger = logging.getLogger(__name__)

UTS_RELEASES = "https://uts-ws.nlm.nih.gov/releases"
UTS_DOWNLOAD = "https://uts-ws.nlm.nih.gov/download"


@dataclass
class Release:
    """A release found upstream, before download."""

    version: str
    url: str
    file_name: str


def find_github_release(entry: dict, version: str | None) -> Release:
    """Return the latest or a given release of an OBO ontology on GitHub."""
    prefix = entry["bioregistryPrefix"]
    if version is None:
        repo = entry["releaseApiUrls"][0].split("/releases")[0]
        response = httpx.get(f"{repo}/releases/latest")
        response.raise_for_status()
        version = response.json()["tag_name"].removeprefix("v")
    url = (f"https://purl.obolibrary.org/obo/{prefix}/releases/{version}/"
           f"{prefix}.obo")
    return Release(version, url, f"{prefix}.obo")


def download_url(release: Release, path: Path) -> None:
    """Download a release from its URL."""
    _stream(release.url, {}, path)


def find_uts_release(entry: dict, version: str | None) -> Release:
    """Return the current or a given release from the UTS release API."""
    url = entry["releaseApiUrls"][0]
    if not url.startswith(UTS_RELEASES):
        raise ValueError(f"Not a UTS release API URL: {url}")
    params = {"current": "true"} if version is None else {}
    # Merged with the query of the registry URL, which names the release type
    response = httpx.get(httpx.URL(url).copy_merge_params(params))
    response.raise_for_status()
    for record in response.json():
        if version in (None, record["releaseVersion"]):
            return Release(record["releaseVersion"], record["downloadUrl"],
                           record["fileName"])
    raise ValueError(f"No release {version} at {url}")


def download_uts(release: Release, path: Path) -> None:
    """Download a release through the UTS download API."""
    key = config.get("UMLS_API_KEY")
    if not key:
        raise ValueError("Set UMLS_API_KEY to download from UTS")
    try:
        _stream(UTS_DOWNLOAD, {"url": release.url, "apiKey": key}, path)
    except httpx.HTTPStatusError as error:
        # Raised without the original error, whose URL contains the key
        status = error.response.status_code
        raise RuntimeError(f"UTS download of {release.url} failed with "
                           f"status {status}") from None


FETCHERS = {
    "GITHUB_RELEASES": (find_github_release, download_url),
    "RELEASE_API": (find_uts_release, download_uts),
}


def fetch(store: Store, entry: dict, version: str | None = None
          ) -> dict | None:
    """Download a release to the store and return its manifest.

    Download the latest release if no version is given. Return None if the
    release is already in the store.
    """
    prefix = entry["bioregistryPrefix"]
    method = entry["versionSelectionMethod"]
    if method not in FETCHERS:
        raise ValueError(f"No fetcher for {method}, the method of {prefix}")
    find, download = FETCHERS[method]
    release = find(entry, version)
    if store.exists(raw_key(prefix, release.version, "manifest.json")):
        logger.info("%s %s is already in the store", prefix, release.version)
        return None
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / release.file_name
        logger.info("Downloading %s %s", prefix, release.version)
        download(release, path)
        return upload(store, entry, release.version, [path], method,
                      [release.url])


def upload(store: Store, entry: dict, version: str, paths: list[Path],
           method: str, source_urls: list[str]) -> dict:
    """Upload the files of a release and its manifest, and return the manifest.

    Use this directly for files obtained by hand, with method MANUAL. Files
    left by an interrupted upload are kept if their content is the same.
    """
    prefix = entry["bioregistryPrefix"]
    manifest_key = raw_key(prefix, version, "manifest.json")
    if store.exists(manifest_key):
        raise FileExistsError(f"{prefix} {version} is already in the store")
    files = []
    for path in paths:
        key = raw_key(prefix, version, path.name)
        digest = sha256(path)
        if not store.exists(key):
            store.put(key, path)
        elif sha256(store.get(key)) != digest:
            raise FileExistsError(f"{key} exists with different content")
        files.append({"name": path.name, "sha256": digest,
                      "bytes": path.stat().st_size})
    manifest = {
        "prefix": prefix,
        "version": version,
        "registry_id": entry["id"],
        "registry": config.get("DMS_REGISTRY"),
        "license": entry.get("license") or entry.get("accessRequirements"),
        "method": method,
        "source_urls": source_urls,
        "retrieved_at": utc_now(),
        "files": files,
        "code_version": code_version(),
    }
    # Written last, so a release without a manifest is incomplete
    store.put_json(manifest_key, manifest)
    return manifest


def _stream(url: str, params: dict, path: Path) -> None:
    with httpx.stream("GET", url, params=params, follow_redirects=True,
                      timeout=60) as response:
        response.raise_for_status()
        with open(path, "wb") as file:
            for chunk in response.iter_bytes(1 << 20):
                file.write(chunk)
