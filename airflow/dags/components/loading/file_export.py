"""Export data to a local file in various formats, with optional compression."""

from __future__ import annotations

import bz2
import gzip
import os
from typing import Dict

import pandas as pd
from airflow.sdk import task

from components.utils.paths import resolve_within

EXPORT_DIR = "/tmp/airflow_exports/"


def _export_to_format(frame: pd.DataFrame, output_path: str, file_format: str, include_header: bool) -> str:
    """Write a frame to ``output_path`` in ``file_format``, returning the path actually written."""
    base_path = os.path.splitext(output_path)[0]
    file_format = file_format.lower()

    if file_format == "json":
        file_path = f"{base_path}.json"
        frame.to_json(file_path, orient="records", indent=2)
    elif file_format == "parquet":
        file_path = f"{base_path}.parquet"
        frame.to_parquet(file_path, index=False)
    elif file_format == "xlsx":
        file_path = f"{base_path}.xlsx"
        frame.to_excel(file_path, index=False, header=include_header)
    elif file_format == "xml":
        file_path = f"{base_path}.xml"
        frame.to_xml(file_path, index=False)
    else:
        file_path = f"{base_path}.csv"
        frame.to_csv(file_path, index=False, header=include_header)

    os.chmod(file_path, 0o644)
    return file_path


def _apply_compression(file_path: str, compression: str) -> str:
    """Compress the exported file in place, returning the resulting path."""
    compression = compression.lower()

    if compression == "gzip":
        compressed_path = f"{file_path}.gz"
        with open(file_path, "rb") as f_in, gzip.open(compressed_path, "wb") as f_out:
            f_out.writelines(f_in)
        os.remove(file_path)
        return compressed_path

    if compression == "bzip2":
        compressed_path = f"{file_path}.bz2"
        with open(file_path, "rb") as f_in, bz2.open(compressed_path, "wb") as f_out:
            f_out.writelines(f_in)
        os.remove(file_path)
        return compressed_path

    if compression == "snappy":
        import snappy

        compressed_path = f"{file_path}.snappy"
        with open(file_path, "rb") as f_in:
            compressed_data = snappy.compress(f_in.read())
        with open(compressed_path, "wb") as f_out:
            f_out.write(compressed_data)
        os.remove(file_path)
        return compressed_path

    return file_path


@task
def file_export(
    data: Dict[str, object], file_path: str, file_format: str = "csv", compression: str = "none", include_header: bool = True
) -> Dict[str, object]:
    """Export data to a file, stored locally regardless of the path the caller provides.

    Args:
        data: Input data from a transformation task.
        file_path: Filename or path requested by the caller; only its basename is used, and
            the file is always written under ``/tmp/airflow_exports/``.
        file_format: Export file format (csv, json, parquet, xlsx, xml).
        compression: File compression (none, gzip, bzip2, snappy).
        include_header: Whether to include column headers (csv/xlsx only).

    Returns:
        Dictionary containing export results and metadata.
    """
    input_data = data.get("data", [])
    if not input_data:
        raise ValueError("No data provided for file export")

    frame = pd.DataFrame(input_data)

    # An absolute path is reduced to its file name, and anything relative is held to the export
    # directory: a workflow chooses what a file is called, not where it goes.
    user_specified_path = os.path.basename(file_path) if file_path.startswith("/") else file_path
    output_path = resolve_within(EXPORT_DIR, user_specified_path)
    os.makedirs(os.path.dirname(output_path), exist_ok=True, mode=0o755)

    exported_file = _export_to_format(frame, output_path, file_format, include_header)
    final_file = _apply_compression(exported_file, compression)

    return {
        "data": [{"message": f"Successfully exported {len(frame)} rows to {os.path.basename(final_file)}"}],
        "filename": f"export_{os.path.basename(final_file)}",
        "export_path": final_file,
        "user_specified_path": user_specified_path,
        "rows_exported": len(frame),
        "columns_exported": len(frame.columns),
        "file_format": file_format,
        "compression": compression,
        "file_size": os.path.getsize(final_file),
        "include_header": include_header,
    }
