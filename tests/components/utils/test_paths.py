"""Keeping a path a workflow supplies inside the directory a component may use."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from components.utils.paths import resolve_within


def test_a_relative_name_resolves_under_the_root(tmp_path: Path):
    assert resolve_within(str(tmp_path), "data/in.csv") == str(tmp_path.resolve() / "data" / "in.csv")


def test_an_absolute_path_inside_the_root_is_accepted(tmp_path: Path):
    inside = tmp_path / "in.csv"
    assert resolve_within(str(tmp_path), str(inside)) == str(inside.resolve())


@pytest.mark.parametrize(
    "name",
    [
        "../outside.csv",
        "data/../../outside.csv",
        "/etc/passwd",
        "/proc/self/environ",
        "./../..",
        "data/./../../x",
    ],
)
def test_a_path_that_leaves_the_root_is_refused(tmp_path: Path, name):
    with pytest.raises(ValueError, match="outside the directory"):
        resolve_within(str(tmp_path), name)


@pytest.mark.parametrize("name", ["", "   ", "a\x00b", None, 3])
def test_an_empty_or_malformed_name_is_refused(tmp_path: Path, name):
    with pytest.raises(ValueError, match="required"):
        resolve_within(str(tmp_path), name)


def test_a_symlink_that_points_out_of_the_root_is_refused(tmp_path: Path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.csv").write_text("x")
    root = tmp_path / "root"
    root.mkdir()
    os.symlink(outside, root / "link")

    with pytest.raises(ValueError, match="outside the directory"):
        resolve_within(str(root), "link/secret.csv")


def test_a_sibling_directory_with_the_same_prefix_is_not_inside(tmp_path: Path):
    """`/data-evil` starts with `/data`, which is not the same thing as being inside it."""
    root = tmp_path / "data"
    sibling = tmp_path / "data-evil"
    root.mkdir()
    sibling.mkdir()

    with pytest.raises(ValueError, match="outside the directory"):
        resolve_within(str(root), str(sibling / "x.csv"))


def test_the_root_may_have_a_trailing_slash(tmp_path: Path):
    assert resolve_within(str(tmp_path) + "/", "a.csv") == str(tmp_path.resolve() / "a.csv")
