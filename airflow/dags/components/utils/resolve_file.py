"""Resolve a component's input filename to a path on the local filesystem."""

from __future__ import annotations

import logging
import os
import re

from components.utils.paths import resolve_within

logger = logging.getLogger(__name__)

LOCAL_DIRS = ["/opt/airflow/data/", "/shared_data/"]
DOWNLOAD_CACHE_DIR = "/tmp/coetl_downloads"
SUPABASE_BUCKET = "user-uploads"

# A user id is a UUID, and is used to build a path, so nothing else is accepted.
USER_ID = re.compile(r"^[A-Za-z0-9_-]+$")


def resolve_input_file(filename: str, user_id: str | None = None) -> str:
    """Resolve an input file path, checking local directories before per-user cloud storage.

    The name is only ever read from the directories above and from the user's own uploads: a path
    that points anywhere else is not a file this function will find.

    Args:
        filename: The filename (or relative path) to resolve.
        user_id: Owning user id, used to look up the file in per-user cloud storage.

    Returns:
        Absolute path to the resolved file on the local filesystem.

    Raises:
        FileNotFoundError: If the file cannot be found in any location.
    """
    for local_dir in LOCAL_DIRS:
        try:
            candidate = resolve_within(local_dir, filename)
        except ValueError:
            continue
        if os.path.isfile(candidate):
            logger.info("Resolved '%s' from a local directory", filename)
            return candidate

    if user_id and USER_ID.fullmatch(user_id):
        try:
            local_dest = resolve_within(os.path.join(DOWNLOAD_CACHE_DIR, user_id), filename)
        except ValueError:
            local_dest = None

        # An absolute name was only ever valid inside a local directory; in storage a name is
        # relative to the user's own folder, and has no `..` to climb out of it.
        if local_dest is not None and not os.path.isabs(filename):
            try:
                from components.utils.supabase_storage import download_from_bucket

                data = download_from_bucket(f"uploads/{user_id}/{filename}", SUPABASE_BUCKET)
                os.makedirs(os.path.dirname(local_dest), exist_ok=True)
                with open(local_dest, "wb") as handle:
                    handle.write(data)
                logger.info("Downloaded '%s' from storage for user %s", filename, user_id)
                return local_dest
            except Exception as exc:
                # The type, not the message: the message can carry the address or a key.
                logger.warning(
                    "Storage download failed for '%s' (user %s): %s", filename, user_id, type(exc).__name__
                )

    raise FileNotFoundError(f"Could not resolve file '{filename}'")
