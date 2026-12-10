"""Resolving an input file: local directories first, then the user's own uploads."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from components.utils import resolve_file
from components.utils.resolve_file import resolve_input_file

USER = "3f0a1c22-9b41-4d0e-8a77-2c1f5b6e0a19"


@pytest.fixture
def dirs(tmp_path: Path, monkeypatch):
    data = tmp_path / "data"
    cache = tmp_path / "cache"
    data.mkdir()
    monkeypatch.setattr(resolve_file, "LOCAL_DIRS", [str(data)])
    monkeypatch.setattr(resolve_file, "DOWNLOAD_CACHE_DIR", str(cache))
    return data, cache


@pytest.fixture
def storage(monkeypatch):
    """A stand-in for the worker's storage client that records what it was asked for."""
    asked: list[tuple[str, str]] = []
    objects: dict[str, bytes] = {}

    def fake_download(path: str, bucket: str, **_):
        asked.append((path, bucket))
        if path not in objects:
            raise RuntimeError("Object not found at http://supabase-envoy:8000 with key SECRET-VALUE")
        return objects[path]

    monkeypatch.setattr("components.utils.supabase_storage.download_from_bucket", fake_download)
    return asked, objects


def test_a_file_in_a_local_directory_is_found_there(dirs, storage):
    data, _ = dirs
    (data / "in.csv").write_text("a\n1\n")

    assert resolve_input_file("in.csv", USER) == str((data / "in.csv").resolve())
    assert storage[0] == []


def test_an_absolute_path_inside_a_local_directory_is_found(dirs, storage):
    data, _ = dirs
    (data / "in.csv").write_text("a\n1\n")
    assert resolve_input_file(str(data / "in.csv"), USER) == str((data / "in.csv").resolve())


@pytest.mark.parametrize("name", ["/etc/passwd", "/proc/self/environ", "../../etc/passwd", "../x.csv"])
def test_a_path_outside_every_allowed_directory_is_never_read(dirs, storage, name):
    with pytest.raises(FileNotFoundError):
        resolve_input_file(name, USER)
    assert storage[0] == []


def test_a_file_that_is_not_local_is_fetched_from_the_users_own_folder(dirs, storage):
    _, cache = dirs
    asked, objects = storage
    objects[f"uploads/{USER}/mine.csv"] = b"a,b\n1,2\n"

    path = resolve_input_file("mine.csv", USER)

    assert asked == [(f"uploads/{USER}/mine.csv", "user-uploads")]
    assert Path(path).read_bytes() == b"a,b\n1,2\n"
    assert Path(path).resolve().is_relative_to(cache.resolve() / USER)


def test_two_users_do_not_share_a_cached_file(dirs, storage):
    asked, objects = storage
    other = "11111111-2222-3333-4444-555555555555"
    objects[f"uploads/{USER}/f.csv"] = b"mine"
    objects[f"uploads/{other}/f.csv"] = b"theirs"

    assert Path(resolve_input_file("f.csv", USER)).read_bytes() == b"mine"
    assert Path(resolve_input_file("f.csv", other)).read_bytes() == b"theirs"


def test_without_a_user_nothing_is_fetched(dirs, storage):
    with pytest.raises(FileNotFoundError):
        resolve_input_file("mine.csv", None)
    assert storage[0] == []


@pytest.mark.parametrize("user", ["../other-user", "a/b", "", "user id", "..", "u\x00"])
def test_a_user_id_that_is_not_an_identifier_is_not_used_to_build_a_path(dirs, storage, user):
    with pytest.raises(FileNotFoundError):
        resolve_input_file("f.csv", user)
    assert storage[0] == []


@pytest.mark.parametrize("name", ["../other.csv", "a/../../other.csv"])
def test_a_name_cannot_climb_out_of_the_users_folder(dirs, storage, name):
    with pytest.raises(FileNotFoundError):
        resolve_input_file(name, USER)
    assert storage[0] == []


def test_an_absolute_name_is_never_sent_to_storage(dirs, storage):
    with pytest.raises(FileNotFoundError):
        resolve_input_file("/anything.csv", USER)
    assert storage[0] == []


def test_a_failed_download_is_not_a_leak(dirs, storage, caplog):
    """The storage client's message can carry an address or a key; the log carries its type."""
    with caplog.at_level(logging.DEBUG):
        with pytest.raises(FileNotFoundError) as caught:
            resolve_input_file("absent.csv", USER)

    assert "SECRET-VALUE" not in caplog.text and "SECRET-VALUE" not in str(caught.value)
    assert "supabase-envoy" not in caplog.text
    assert "RuntimeError" in caplog.text


def test_the_error_does_not_list_where_it_looked(dirs, storage):
    data, cache = dirs
    with pytest.raises(FileNotFoundError) as caught:
        resolve_input_file("absent.csv", USER)
    assert str(data) not in str(caught.value) and str(cache) not in str(caught.value)
