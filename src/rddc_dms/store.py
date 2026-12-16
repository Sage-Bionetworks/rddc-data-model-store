"""Files in a local directory or an S3 bucket, written once, never replaced."""

import json
import os
import shutil
import tempfile
from pathlib import Path

from rddc_dms import config


def open_store(url: str | None = None) -> "Store":
    """Return the store at a local path or an s3://bucket/prefix URL."""
    url = url or config.get("DMS_STORE")
    if url.startswith("s3://"):
        bucket, _, prefix = url.removeprefix("s3://").partition("/")
        return S3Store(bucket, prefix.strip("/"))
    return LocalStore(Path(url).expanduser())


class Store:
    """Methods shared by local and S3 stores."""

    def put_json(self, key: str, data: dict) -> None:
        """Write a JSON object to a key that does not exist yet."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "data.json"
            path.write_text(json.dumps(data, indent=2) + "\n")
            self.put(key, path)

    def get_json(self, key: str) -> dict:
        """Return the JSON object at a key."""
        return json.loads(self.get(key).read_text())


class LocalStore(Store):
    """A store in a local directory, with the same key layout as S3."""

    def __init__(self, root: Path):
        self.root = root

    def exists(self, key: str) -> bool:
        """Return whether a key exists."""
        return (self.root / key).exists()

    def put(self, key: str, path: Path) -> None:
        """Copy a file to a key, raising FileExistsError if the key exists.

        The file is copied next to the key and then linked to it, so an
        interrupted copy leaves nothing at the key.
        """
        target = self.root / key
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = target.with_name(target.name + ".partial")
        try:
            with open(path, "rb") as source, open(partial, "wb") as out:
                shutil.copyfileobj(source, out)
            os.link(partial, target)
        finally:
            partial.unlink(missing_ok=True)

    def get(self, key: str) -> Path:
        """Return a local path of the file at a key."""
        path = self.root / key
        if not path.is_file():
            raise FileNotFoundError(f"No {key} in {self.root}")
        return path

    def keys(self, prefix: str) -> list[str]:
        """Return the keys that start with a prefix."""
        base = self.root / prefix
        if not base.exists():
            return []
        return sorted(str(p.relative_to(self.root))
                      for p in base.rglob("*") if p.is_file())


class S3Store(Store):
    """A store in an S3 bucket, with downloaded files cached locally."""

    def __init__(self, bucket: str, prefix: str = ""):
        import boto3

        self.client = boto3.client("s3")
        self.bucket = bucket
        self.prefix = prefix
        self.cache = config.DATA_DIR / "cache" / bucket / prefix

    def _key(self, key: str) -> str:
        return f"{self.prefix}/{key}" if self.prefix else key

    def exists(self, key: str) -> bool:
        """Return whether a key exists."""
        from botocore.exceptions import ClientError

        try:
            self.client.head_object(Bucket=self.bucket, Key=self._key(key))
        except ClientError as error:
            if error.response["Error"]["Code"] in ("404", "NoSuchKey"):
                return False
            raise
        return True

    def put(self, key: str, path: Path) -> None:
        """Upload a file to a key, raising FileExistsError if it exists."""
        from botocore.exceptions import ClientError

        with open(path, "rb") as body:
            try:
                # The conditional write fails if the key exists
                self.client.put_object(Bucket=self.bucket, Key=self._key(key),
                                       Body=body, IfNoneMatch="*")
            except ClientError as error:
                if error.response["Error"]["Code"] == "PreconditionFailed":
                    raise FileExistsError(key) from error
                raise

    def get(self, key: str) -> Path:
        """Return a local path of the file at a key, downloading it once."""
        path = self.cache / key
        if not path.is_file():
            if not self.exists(key):
                raise FileNotFoundError(f"No {key} in s3://{self.bucket}")
            path.parent.mkdir(parents=True, exist_ok=True)
            partial = path.with_name(path.name + ".partial")
            self.client.download_file(self.bucket, self._key(key),
                                      str(partial))
            partial.rename(path)
        return path

    def keys(self, prefix: str) -> list[str]:
        """Return the keys that start with a prefix."""
        pages = self.client.get_paginator("list_objects_v2").paginate(
            Bucket=self.bucket, Prefix=self._key(prefix))
        start = len(self._key(""))
        return sorted(item["Key"][start:] for page in pages
                      for item in page.get("Contents", []))
