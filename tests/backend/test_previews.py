"""A bounded look at a task's result: its size must not depend on the result's."""

from __future__ import annotations

import json

from api.utils.previews import MAX_CELL, MAX_COLUMNS, MAX_ENTRIES, MAX_ROWS, MAX_TEXT, preview


def rows(n, **extra):
    return [{"person_id": i, "gender": "F", **extra} for i in range(n)]


def test_nothing_is_empty():
    assert preview(None) == {"kind": "empty"}


def test_a_list_of_records_is_a_table_with_the_columns_in_the_order_they_appear():
    result = preview([{"b": 1, "a": "x"}, {"b": 2, "c": None}])
    assert result == {
        "kind": "table",
        "columns": ["b", "a", "c"],
        "rows": [[1, "x", None], [2, None, None]],
        "total_rows": 2,
        "hidden_columns": 0,
    }


def test_a_large_table_is_cut_to_its_first_rows_and_says_how_many_there_were():
    result = preview(rows(5000))
    assert len(result["rows"]) == MAX_ROWS and result["total_rows"] == 5000
    assert result["rows"][0][0] == 0


def test_a_wide_table_is_cut_to_its_first_columns_and_says_how_many_were_left_out():
    wide = [{f"c{i}": i for i in range(MAX_COLUMNS + 7)}]
    result = preview(wide)
    assert len(result["columns"]) == MAX_COLUMNS and result["hidden_columns"] == 7
    assert all(len(row) == MAX_COLUMNS for row in result["rows"])


def test_a_long_cell_is_cut_and_a_nested_one_is_shown_as_text():
    result = preview([{"note": "x" * 10_000, "nested": {"a": [1, 2]}}])
    note, nested = result["rows"][0]
    assert len(note) == MAX_CELL + 1 and note.endswith("…")
    assert nested == '{"a": [1, 2]}'


def test_a_mapping_of_tables_is_each_entry_previewed():
    """What a loader returns: one list of records for each table it fills."""
    result = preview({"person": rows(3), "observation": rows(200)})
    assert result["kind"] == "mapping"
    assert result["entries"]["person"]["total_rows"] == 3
    assert result["entries"]["observation"]["total_rows"] == 200
    assert len(result["entries"]["observation"]["rows"]) == MAX_ROWS


def test_a_mapping_with_many_entries_is_cut_and_says_so():
    result = preview({f"k{i}": i for i in range(MAX_ENTRIES + 5)})
    assert len(result["entries"]) == MAX_ENTRIES and result["hidden_entries"] == 5


def test_anything_else_is_its_text_cut_short():
    short = preview("a connection id")
    assert short == {"kind": "text", "text": "a connection id", "truncated": False}

    long = preview(list(range(10_000)))
    assert long["kind"] == "text" and long["truncated"] is True and len(long["text"]) == MAX_TEXT


def test_a_list_of_things_that_are_not_records_is_text_not_a_table():
    assert preview([1, 2, 3])["kind"] == "text"
    assert preview([{"a": 1}, 5])["kind"] in ("table", "text")


def test_an_empty_list_and_an_empty_mapping_are_text():
    assert preview([])["kind"] == "text" and preview({})["kind"] == "text"


def test_a_nesting_deeper_than_the_limit_ends_as_text_and_does_not_recurse_forever():
    deep: dict = {"a": 1}
    for _ in range(50):
        deep = {"k": deep}
    assert len(json.dumps(preview(deep))) < 5_000


def test_the_size_of_a_preview_does_not_grow_with_its_input():
    small = len(json.dumps(preview({"data": rows(100, note="y" * 500)})))
    large = len(json.dumps(preview({"data": rows(100_000, note="y" * 500)})))
    assert large < small * 1.1
