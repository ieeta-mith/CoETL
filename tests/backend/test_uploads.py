"""What an uploaded file may be called."""

from __future__ import annotations

import pytest

from api.utils.uploads import CONTENT_TYPES, MAX_UPLOAD_BYTES, MAX_UPLOAD_REQUEST_BYTES, UploadRejected, validate_filename


@pytest.mark.parametrize(
    "name, content_type",
    [
        ("data.csv", "text/csv"),
        ("Cohort Data 2024.CSV", "text/csv"),
        ("values.tsv", "text/tab-separated-values"),
        ("notes.txt", "text/plain"),
        ("records.json", "application/json"),
        ("a-b_c.d.csv", "text/csv"),
    ],
)
def test_a_plain_name_with_a_known_extension_is_accepted(name, content_type):
    assert validate_filename(name) == (name, content_type)


@pytest.mark.parametrize(
    "name",
    [
        None,
        "",
        "../data.csv",
        "..",
        "a/../b.csv",
        "dir/data.csv",
        "C:\\data.csv",
        "/etc/passwd.csv",
        ".hidden.csv",
        "-flag.csv",
        "data..csv",
        "data.csv\x00.png",
        "data.csv\n",
        "data;rm.csv",
        "data<script>.csv",
        "résumé.csv",
        "x" * 201 + ".csv",
    ],
)
def test_a_name_that_is_not_a_plain_file_name_is_refused_not_cleaned_up(name):
    with pytest.raises(UploadRejected):
        validate_filename(name)


@pytest.mark.parametrize("name", ["program.exe", "page.html", "archive.zip", "noextension", "data.csv.exe", "script.py", "image.svg"])
def test_a_type_nothing_reads_is_refused(name):
    with pytest.raises(UploadRejected, match="File type"):
        validate_filename(name)


def test_the_stored_type_is_derived_from_the_name_alone():
    assert set(CONTENT_TYPES) == {".csv", ".tsv", ".txt", ".json"}


def test_the_request_limit_allows_for_multipart_framing():
    assert MAX_UPLOAD_BYTES < MAX_UPLOAD_REQUEST_BYTES
