"""Resolve a component's input filename to a path on the local filesystem."""

from __future__ import annotations

import logging
import os

logger = logging.getLogger(__name__)

LOCAL_DIRS = ["/opt/airflow/data/", "/shared_data/"]
DOWNLOAD_CACHE_DIR = "/tmp/coetl_downloads"
SUPABASE_BUCKET = "user-uploads"


def resolve_input_file(filename: str, user_id: str | None = None) -> str:
    """Resolve an input file path, checking local directories before per-user cloud storage.

    Args:
        filename: The filename (or relative path) to resolve.
        user_id: Owning user id, used to look up the file in per-user cloud storage.

    Returns:
        Absolute path to the resolved file on the local filesystem.

    Raises:
        FileNotFoundError: If the file cannot be found in any location.
    """
    searched = []

    for local_dir in LOCAL_DIRS:
        candidate = os.path.join(local_dir, filename)
        if os.path.isfile(candidate):
            logger.info("Resolved '%s' from local path: %s", filename, candidate)
            return candidate
        searched.append(candidate)

    if user_id:
        storage_path = f"uploads/{user_id}/{filename}"
        local_dest = os.path.join(DOWNLOAD_CACHE_DIR, user_id, filename)
        searched.append(f"supabase://{SUPABASE_BUCKET}/{storage_path}")

        try:
            from components.utils.supabase_storage import storage

            data = storage.download_from_bucket(storage_path, SUPABASE_BUCKET)
            os.makedirs(os.path.dirname(local_dest), exist_ok=True)
            with open(local_dest, "wb") as handle:
                handle.write(data)
            logger.info("Downloaded '%s' from cloud storage to %s", filename, local_dest)
            return local_dest
        except Exception as exc:
            logger.warning("Cloud storage download failed for '%s': %s", storage_path, exc)

    raise FileNotFoundError(f"Could not resolve file '{filename}'. Searched: {searched}")
