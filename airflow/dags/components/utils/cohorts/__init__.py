"""Helpers behind the cohort harmonization and migration components.

Nothing here is a component in its own right except ``standard_ad_hoc.create_new_measures``: the
rest are the rule sets, lookup tables and calculators that the ``transformation.cohorts``
components call into.

Every rule set that accumulates anything across rows takes a state object from ``state.py``
rather than keeping module-level dictionaries. An Airflow worker reuses its process between task
runs, so module-level accumulators would carry one cohort's demographics into the next run's
calculations.
"""
