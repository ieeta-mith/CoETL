"""What an uploaded input file may be called, and how large it may be.

An uploaded file's name becomes part of a storage path and, later, of a path on a worker, so it is
held to a plain file name rather than cleaned up: a name that is not acceptable as sent is
refused, not quietly rewritten into one that is.
"""

from __future__ import annotations

import re

# Tasks hand data to each other as JSON in Airflow's metadata database, and a CSV is well over twice
# its size once it is JSON, so what a workflow can carry is bounded by that, not by the disk.
MAX_UPLOAD_BYTES = 25 * 1024 * 1024

# What a request carrying an upload may weigh: the file, plus the framing a multipart body adds.
MAX_UPLOAD_REQUEST_BYTES = MAX_UPLOAD_BYTES + 1024 * 1024

# The formats the components that read an input file understand, and the type each is stored as.
# The type a browser reports is not used: it is whatever the sender chose to say.
CONTENT_TYPES = {
    ".csv": "text/csv",
    ".tsv": "text/tab-separated-values",
    ".txt": "text/plain",
    ".json": "application/json",
}

_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._ -]{0,199}$")


class UploadRejected(ValueError):
    """The upload is not acceptable, and why, in words for the person who sent it."""


def validate_filename(name: str | None) -> tuple[str, str]:
    """Return the name and the content type it is stored as, or raise."""
    if not name or not _NAME.fullmatch(name) or ".." in name:
        raise UploadRejected("File name may only use letters, digits, spaces, dots, dashes and underscores")
    extension = "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if extension not in CONTENT_TYPES:
        raise UploadRejected(f"File type must be one of: {', '.join(sorted(CONTENT_TYPES))}")
    return name, CONTENT_TYPES[extension]
