"""Tests of fetching releases, with the network replaced by a fake fetcher."""

import shutil
import subprocess

import pytest
import requests
from conftest import HP_OBO, entry

from rddc_dms import __version__, code_version, fetch
from rddc_dms.fetch import Release
from rddc_dms.model import raw_key


@pytest.fixture
def fake_fetcher(monkeypatch):
    """Replace the GitHub fetcher with one that writes HP_OBO."""
    def find(entry, version):
        return Release(version or "2026-09-01", "https://example.org/hp.obo",
                       "hp.obo")

    def download(release, path):
        path.write_text(HP_OBO)

    monkeypatch.setitem(fetch.FETCHERS, "GITHUB_RELEASES", (find, download))
    return {**entry("hp"), "versionSelectionMethod": "GITHUB_RELEASES"}


def test_fetch_writes_release_once(store, fake_fetcher):
    manifest = fetch.fetch(store, fake_fetcher)
    assert manifest["version"] == "2026-09-01"
    assert manifest["files"][0]["name"] == "hp.obo"
    assert store.get_json(raw_key("hp", "2026-09-01",
                                  "manifest.json")) == manifest
    assert fetch.fetch(store, fake_fetcher) is None


def test_fetch_needs_a_fetcher(store):
    with pytest.raises(ValueError, match="No fetcher for RELEASE_PORTAL"):
        fetch.fetch(store, {**entry("drugbank"),
                            "versionSelectionMethod": "RELEASE_PORTAL"})


def test_uts_release_query_keeps_the_release_type(monkeypatch):
    requested = []

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return [{"releaseVersion": "2026-12-07", "fileName": "f.zip",
                     "downloadUrl": "https://example.org/f.zip",
                     "current": True}]

    def get(url, params, timeout):
        prepared = requests.Request("GET", url, params=params).prepare()
        requested.append(prepared.url)
        return Response()

    monkeypatch.setattr(requests, "get", get)
    url = "https://uts-ws.nlm.nih.gov/releases?releaseType=rxnorm-full"
    release = fetch.find_uts_release({"releaseApiUrls": [url]}, None)
    assert release.version == "2026-12-07"
    assert requested == [url + "&current=true"]


def test_interrupted_upload_can_be_retried(store, tmp_path):
    present = tmp_path / "hp.obo"
    present.write_text(HP_OBO)
    with pytest.raises(FileNotFoundError):
        fetch.upload(store, entry("hp"), "2026-09-01",
                     [present, tmp_path / "missing.obo"], "MANUAL", [])
    manifest = fetch.upload(store, entry("hp"), "2026-09-01", [present],
                            "MANUAL", [])
    assert [f["name"] for f in manifest["files"]] == ["hp.obo"]


def test_upload_refuses_different_content(store, tmp_path):
    path = tmp_path / "hp.obo"
    path.write_text("first")
    store.put("raw/hp/2026-09-01/hp.obo", path)
    path.write_text("second")
    with pytest.raises(FileExistsError, match="different content"):
        fetch.upload(store, entry("hp"), "2026-09-01", [path], "MANUAL", [])


def test_store_never_overwrites(store, tmp_path):
    path = tmp_path / "file.txt"
    path.write_text("a")
    store.put("x.txt", path)
    with pytest.raises(FileExistsError):
        store.put("x.txt", path)


def test_write_interrupted_within_a_file_can_be_retried(store, tmp_path,
                                                        monkeypatch):
    path = tmp_path / "hp.obo"
    path.write_text(HP_OBO)

    def interrupted(source, out):
        out.write(b"half")
        raise OSError("interrupted")

    with monkeypatch.context() as patch:
        patch.setattr(shutil, "copyfileobj", interrupted)
        with pytest.raises(OSError, match="interrupted"):
            fetch.upload(store, entry("hp"), "2026-09-01", [path], "MANUAL",
                         [])
    assert store.keys("") == []
    fetch.upload(store, entry("hp"), "2026-09-01", [path], "MANUAL", [])
    assert store.get(raw_key("hp", "2026-09-01", "hp.obo")).read_text() == (
        HP_OBO)


def test_code_version_without_git(monkeypatch):
    def no_git(*args, **kwargs):
        raise FileNotFoundError("git")

    monkeypatch.setattr(subprocess, "run", no_git)
    assert code_version() == f"rddc-dms {__version__}"
