"""Load a delimited text file into row-oriented records."""

from __future__ import annotations

import unicodedata
from typing import Dict, List, Optional

import chardet
import pandas as pd
from airflow.sdk import task

from components.utils.pandas_io import to_records
from components.utils.resolve_file import resolve_input_file

# Tried in order until one decodes the file without error. The detected encoding is tried after
# the two UTF-8 variants and before the Windows/Latin-1 fallbacks, since the files this component
# reads are frequently exports with non-ASCII column names.
FALLBACK_ENCODINGS = ("ISO-8859-1", "latin1", "cp1252")


def read_csv_file(filename: str, file_separation: str = ",", user_id: Optional[str] = None) -> Dict[str, object]:
    """Read a CSV file into row-oriented records, tolerant of its character encoding.

    Separate from the component below so that other components can read a CSV without going
    through the task decorator.
    """
    file_path = resolve_input_file(filename, user_id)

    with open(file_path, "rb") as handle:
        detected = chardet.detect(handle.read())["encoding"]

    encodings_to_try: List[str] = [
        encoding
        for encoding in ("utf-8-sig", "utf-8", detected, *FALLBACK_ENCODINGS)
        if encoding
    ]

    for encoding in encodings_to_try:
        try:
            frame = pd.read_csv(
                file_path,
                na_values="null",
                sep=file_separation,
                dtype=str,
                encoding=encoding,
            )
        except UnicodeDecodeError:
            continue

        frame.columns = [unicodedata.normalize("NFKC", str(column)) for column in frame.columns]
        return {"data": to_records(frame), "filename": filename.split("/")[-1]}

    raise ValueError(f"Unable to read CSV file with any of the attempted encodings: {encodings_to_try}")


@task
def csv(filename: str, file_separation: str = ",", user_id: Optional[str] = None) -> Dict[str, object]:
    """Read a CSV file into row-oriented records, tolerant of its character encoding."""
    return read_csv_file(filename, file_separation, user_id)
