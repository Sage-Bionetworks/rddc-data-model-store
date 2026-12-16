"""Python client of the Data Model Store API, bound to one release set."""

from urllib.parse import quote

import httpx


class DmsError(Exception):
    """An error returned by the API."""

    def __init__(self, status: int, body: dict):
        super().__init__(f"{status} {body.get('error')}: "
                         f"{body.get('message')}")
        self.status = status
        self.body = body


class Client:
    """Look up concepts in one release set.

    Example::

        client = Client(url, token, release_set)
        client.term(curie)["name"]
        client.search(text, prefix=[prefix])
    """

    def __init__(self, url: str, token: str, release_set: str,
                 http: httpx.Client | None = None):
        """Connect to the API at a URL, optionally through a given client."""
        self.http = http or httpx.Client(base_url=url, timeout=60)
        self.http.headers["Authorization"] = f"Bearer {token}"
        self.release_set = release_set

    def term(self, curie: str) -> dict:
        """Return the record of a concept."""
        return self._get(f"/terms/{_path(curie)}")

    def terms(self, curies: list[str]) -> dict:
        """Return records of concepts, and errors for CURIEs without one."""
        return self._check(self.http.post("/terms", json={
            "release_set": self.release_set, "curies": curies}))

    def ancestors(self, curie: str) -> list[dict]:
        """Return the ancestors of a concept, nearest first."""
        return self._get(f"/terms/{_path(curie)}/ancestors")["results"]

    def descendants(self, curie: str) -> list[dict]:
        """Return the descendants of a concept, nearest first."""
        return self._get(f"/terms/{_path(curie)}/descendants")["results"]

    def mappings(self, curie: str) -> list[dict]:
        """Return the mappings of a concept."""
        return self._get(f"/terms/{_path(curie)}/mappings")["results"]

    def search(self, q: str, prefix: list[str] | None = None,
               limit: int = 20) -> list[dict]:
        """Return concepts whose name or a synonym is similar to a text."""
        return self._get("/search", q=q, prefix=prefix or [],
                         limit=limit)["results"]

    def _get(self, path: str, **params) -> dict:
        return self._check(self.http.get(
            path, params={"release_set": self.release_set, **params}))

    @staticmethod
    def _check(response: httpx.Response) -> dict:
        if response.is_error:
            raise DmsError(response.status_code, response.json())
        return response.json()


def _path(curie: str) -> str:
    """Return a CURIE quoted for use in a URL path."""
    return quote(curie, safe=":/")
