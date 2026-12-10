"""Tests for the test harness itself.

``call_component`` is the one piece of real logic in ``conftest.py``, and every component test
written from here on goes through it. Until components land it has nothing exercising it, so it is
tested directly against the decorator it is meant to unwrap.
"""

from __future__ import annotations

import pytest

from conftest import call_component

task = pytest.importorskip(
    "airflow.sdk", reason="Airflow is not installed in this environment"
).task


def test_calls_a_plain_function():
    """An undecorated component is called as-is."""

    def double(value, *, offset=0):
        return value * 2 + offset

    assert call_component(double, 3, offset=1) == 7


def test_calls_a_task_decorated_function():
    """The decorator's callable is invoked, not the decorator object.

    Calling a ``@task`` object directly builds a task instance and needs a DAG context; the point
    of the helper is that a test gets the plain function back instead.
    """

    @task
    def add(a, b=2):
        return a + b

    assert call_component(add, 1, b=5) == 6


def test_propagates_exceptions():
    """Failures surface as themselves, so a test can assert on them."""

    @task
    def explode():
        raise ValueError("boom")

    with pytest.raises(ValueError, match="boom"):
        call_component(explode)


def test_rejects_something_that_cannot_be_called():
    """A non-callable is a mistake in the test, and says so rather than failing obscurely."""
    with pytest.raises(TypeError, match="does not expose a callable"):
        call_component("not a component")


def test_the_components_under_test_are_the_working_tree_not_a_copy_in_the_image():
    """The image carries its own copy of the components on the import path; the suite must not meet it.

    pytest puts `airflow/dags` first, which is what makes the working tree win. If that ever stopped
    being true every test would pass against code nobody had just changed.
    """
    from pathlib import Path

    import components

    repo_root = Path(__file__).resolve().parents[1]
    assert Path(components.__file__).resolve().is_relative_to(repo_root / "airflow" / "dags")
