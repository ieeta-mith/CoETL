"""Reusable task components for CoETL workflows.

Each submodule holds components of one kind. Every component is importable on its own, and every
third-party package a component imports is declared in ``airflow/requirements-airflow.txt`` - a
package that happens to be installed as some other package's dependency does not count as
available, and the import test in ``tests/test_component_imports.py`` enforces that.
"""
