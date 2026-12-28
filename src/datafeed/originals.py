"""Where a Data Feed import's file is kept on the new database (decision 7, 9 Dec 2026).

The file is always kept on this computer first (``.datafeed/originals``, as before). When
storage is configured it is also put in the new project's Supabase Storage, so Import
History can still offer it after the server restarts (a hosted server's disk does not
last). Its place there is the import's source (``source.file_path``).

    DATAFEED_STORAGE_URL      https://<project>.supabase.co  (the NEW database's project)
    DATAFEED_STORAGE_KEY      its service_role key (server only)
    DATAFEED_STORAGE_BUCKET   default "datafeed-originals" (a private bucket)

Not configured, or not reachable: the local copy is the only one, and nothing fails.
"""
from __future__ import annotations

import logging
import os
from pathlib import Path
from urllib.parse import quote

import httpx

logger = logging.getLogger(__name__)
TIMEOUT = 30.0


def _settings() -> tuple[str, str, str] | None:
    url = (os.environ.get("DATAFEED_STORAGE_URL") or "").strip().rstrip("/")
    key = (os.environ.get("DATAFEED_STORAGE_KEY") or "").strip()
    bucket = (os.environ.get("DATAFEED_STORAGE_BUCKET") or "datafeed-originals").strip()
    if not (url.startswith("https://") and key and bucket):
        return None
    return url, key, bucket


def configured() -> bool:
    return _settings() is not None


def _address(url: str, bucket: str, key: str) -> str:
    return f"{url}/storage/v1/object/{quote(bucket)}/{quote(key)}"


def _headers(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}", "apikey": key}


def upload(path: Path, key: str, *, transport: httpx.BaseTransport | None = None) -> bool:
    """Put the file in storage under ``key``. False when it is kept only here."""
    settings = _settings()
    if settings is None or not path.is_file():
        return False
    url, secret, bucket = settings
    try:
        with httpx.Client(timeout=TIMEOUT, transport=transport) as client:
            answer = client.post(_address(url, bucket, key), content=path.read_bytes(),
                                 headers={**_headers(secret), "Content-Type": "application/octet-stream",
                                          "x-upsert": "true"})
        if answer.status_code >= 300:
            logger.warning("Data Feed file not put in storage (%s): kept here only", answer.status_code)
            return False
        return True
    except httpx.HTTPError:
        logger.warning("Data Feed file not put in storage: kept here only", exc_info=True)
        return False


def download(key: str, into: Path, *, transport: httpx.BaseTransport | None = None) -> Path | None:
    """The file kept under ``key``: the local copy, else fetched from storage."""
    name = Path(str(key)).name
    if not name or name in (".", ".."):
        return None
    local = into / name
    if local.is_file():
        return local
    settings = _settings()
    if settings is None:
        return None
    url, secret, bucket = settings
    try:
        with httpx.Client(timeout=TIMEOUT, transport=transport) as client:
            answer = client.get(_address(url, bucket, key), headers=_headers(secret))
        if answer.status_code != 200:
            return None
        into.mkdir(parents=True, exist_ok=True)
        local.write_bytes(answer.content)
        return local
    except httpx.HTTPError:
        logger.warning("Data Feed file could not be read from storage", exc_info=True)
        return None
