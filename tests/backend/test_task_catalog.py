"""Which components a workflow may name."""

from __future__ import annotations

import pytest

from api.utils.task_catalog import COMPONENTS, is_known, normalise


@pytest.mark.parametrize(
    "task_type, subtype, label",
    [
        ("Extraction", None, "CSV"),
        ("Extraction", "", "csv"),
        ("Transformation", "Cohorts", "To key value"),
        ("Transformation", "Cohorts", "Harmonize"),
        ("Transformation", "Cohorts", "Migrate"),
        ("Loading", "Postgres", "Create connection"),
        ("Loading", "Postgres", "Create table"),
        ("loading", "postgres", "write_to_db"),
    ],
)
def test_the_editors_own_wording_is_recognised(task_type, subtype, label):
    assert is_known(task_type, subtype, label)


@pytest.mark.parametrize(
    "task_type, subtype, label",
    [
        # Components that exist in the tree but are not part of what the platform offers.
        ("Extraction", None, "JSON"),
        ("Extraction", None, "Database Query"),
        ("Extraction", None, "REST API"),
        ("Extraction", None, "Web Scraping"),
        ("Transformation", None, "Data Cleaning"),
        ("Transformation", None, "Data Filtering"),
        ("Transformation", None, "Data Aggregation"),
        ("Transformation", None, "Data Join"),
        ("Transformation", None, "Data Pivot"),
        ("Transformation", None, "Data Sorting"),
        ("Loading", None, "Batch Load"),
        ("Loading", None, "Incremental Load"),
        ("Loading", None, "File Export"),
        # Importable, and a function, but not a component at all.
        ("Utils", None, "resolve_file"),
        ("Utils", None, "pandas_io"),
        ("Extraction", None, "read_csv_file"),
        ("Extraction", None, "_element_to_dict"),
        ("Loading", None, "_load_to_database"),
        ("Loading", None, "_load_batch_to_db"),
        ("Utils", "cohorts", "state"),
        # Components removed from the tree.
        ("Extraction", None, "xml"),
        ("Extraction", None, "ftp_sftp"),
        # The right label under the wrong type or subtype.
        ("Loading", None, "csv"),
        ("Extraction", "Cohorts", "CSV"),
        ("Loading", None, "Create connection"),
        ("Transformation", None, "Harmonize"),
        # Traversal and separators are not part of any name.
        ("Extraction", None, "../csv"),
        ("Extraction", None, "csv.py"),
        ("Extraction.Utils", None, "csv"),
        ("", None, ""),
    ],
)
def test_anything_else_is_refused(task_type, subtype, label):
    assert not is_known(task_type, subtype, label)


def test_the_list_is_the_seven_the_platform_offers():
    assert len(COMPONENTS) == 7


def test_every_name_is_stored_in_the_form_the_compiler_produces():
    for task_type, subtype, label in COMPONENTS:
        assert normalise(task_type) == task_type
        assert subtype is None or normalise(subtype) == subtype
        assert normalise(label) == label


def test_normalising_a_blank_is_nothing():
    assert normalise(None) is None and normalise("  ") is None
