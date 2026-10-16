"""Read uploaded files out of Supabase Storage, as the workers' read-only role.

The workers do not hold the service-role key. They hold a token for a database role that can read
the uploads bucket and nothing else - it cannot write or delete an object and has no access to any
table - so a task that goes wrong, or is made to, can read uploads and do no more than that.
"""

from __future__ import annotations

import logging
import os

import httpx
from storage3 import SyncStorageClient

logger = logging.getLogger(__name__)

TIMEOUT = 30


class StorageNotConfigured(RuntimeError):
    """The worker has no address, public key or token for Storage."""


def _client(http_client: httpx.Client | None = None) -> SyncStorageClient:
    url = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
    anon_key = os.getenv("SUPABASE_ANON_KEY", "").strip()
    token = os.getenv("STORAGE_WORKER_TOKEN", "").strip()
    missing = [
        name
        for name, value in (
            ("SUPABASE_URL", url),
            ("SUPABASE_ANON_KEY", anon_key),
            ("STORAGE_WORKER_TOKEN", token),
        )
        if not value
    ]
    if missing:
        raise StorageNotConfigured(f"Storage is not configured: {', '.join(missing)} not set")

    # The gateway wants the public key on every request; the token is what authorises the read.
    return SyncStorageClient(
        f"{url}/storage/v1/",
        {"apikey": anon_key, "Authorization": f"Bearer {token}"},
        timeout=TIMEOUT,
        http_client=http_client,
    )


def download_from_bucket(path: str, bucket: str, *, http_client: httpx.Client | None = None) -> bytes:
    """Return the bytes of the object at `path` in `bucket`."""
    client = _client(http_client)
    try:
        return client.from_(bucket).download(path)
    finally:
        client.session.close()
