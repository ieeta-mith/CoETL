"""Uploading input files to Supabase Storage, as the user who sent them.

Each upload is made with that user's own token, so what the database allows is decided by the
policies on the bucket, not by this code: a user can write under their own folder and nowhere else,
whatever path is built here. This service holds no key of its own, and never the service-role key.
"""

from __future__ import annotations

import logging

import httpx
from storage3 import AsyncStorageClient
from storage3.exceptions import StorageApiError

from api.utils.auth import CurrentUser

logger = logging.getLogger(__name__)

BUCKET = "user-uploads"
DEFAULT_TIMEOUT = 60


class StorageError(RuntimeError):
    """Storage could not be reached, or refused the upload."""


class UploadStorage:
    def __init__(
        self,
        base_url: str,
        anon_key: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        self._url = f"{base_url.rstrip('/')}/storage/v1/"
        self._anon_key = anon_key
        # One pool for the process; the credentials are set per request, never on the pool.
        self._http = httpx.AsyncClient(transport=transport, timeout=timeout)

    async def aclose(self) -> None:
        await self._http.aclose()

    @staticmethod
    def path_for(user: CurrentUser, filename: str, organization_id: str | None = None) -> str:
        return f"uploads/{organization_id or user.id}/{filename}"

    async def upload(
        self, user: CurrentUser, filename: str, content: bytes, content_type: str, organization_id: str | None = None
    ) -> str:
        """Store `content` under the user's folder, or an organization's, replacing a file of the same name."""
        path = self.path_for(user, filename, organization_id)
        client = AsyncStorageClient(
            self._url,
            {"apikey": self._anon_key, "Authorization": f"Bearer {user.token}"},
            http_client=self._http,
        )
        try:
            await client.from_(BUCKET).upload(
                path, content, {"content-type": content_type, "upsert": "true"}
            )
        except StorageApiError as exc:
            logger.warning("Storage refused an upload for user %s: %s", user.id, getattr(exc, "status", None))
            raise StorageError("Storage refused the upload") from exc
        except httpx.HTTPError as exc:
            logger.error("Storage unreachable for user %s: %s", user.id, type(exc).__name__)
            raise StorageError("Storage is unreachable") from exc
        return path
