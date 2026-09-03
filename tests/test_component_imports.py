"""Every component module must import on its own.

A component that imports a package the image does not install fails at import time, which Airflow
surfaces as a DAG import error rather than a task failure - the whole workflow disappears instead
of one task going red. That is easy to introduce, because a package installed as some other
package's dependency works until the day the resolver stops pulling it in.

This walks the component package and imports every module it finds, so the check covers new
components automatically without anyone remembering to add them here.
"""

from __future__ import annotations

import importlib
import pkgutil

import pytest

import components
from conftest import COMPONENTS_ROOT


def discover_component_modules() -> list[str]:
    """Every importable module under the component package, as dotted names."""
    return sorted(
        module.name
        for module in pkgutil.walk_packages(
            components.__path__, prefix=f"{components.__name__}."
        )
        if not module.ispkg
    )


COMPONENT_MODULES = discover_component_modules()


def test_component_package_is_importable():
    """The package itself imports and sits where the tests expect it.

    This is what stops the parametrised test below from passing vacuously: if the package moved or
    the import path broke, discovery would return nothing and every import test would silently
    vanish. This one fails instead.
    """
    assert COMPONENTS_ROOT.is_dir(), f"component package missing at {COMPONENTS_ROOT}"
    assert components.__file__ is not None
    assert COMPONENTS_ROOT.samefile(next(iter(components.__path__)))


def test_discovery_reports_what_it_found(record_property):
    """Record the module count so an empty run is visible rather than silent."""
    record_property("component_modules_discovered", len(COMPONENT_MODULES))
    assert isinstance(COMPONENT_MODULES, list)


@pytest.mark.skipif(not COMPONENT_MODULES, reason="no component modules present yet")
@pytest.mark.parametrize("module_name", COMPONENT_MODULES)
def test_component_module_imports(module_name: str):
    """Importing the module must not raise - most often a missing declared dependency."""
    importlib.import_module(module_name)
