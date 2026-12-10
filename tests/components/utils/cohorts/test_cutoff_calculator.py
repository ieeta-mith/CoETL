"""Tests for the cut-off and abnormality rows derived from a biomarker measurement."""

from __future__ import annotations

from components.utils.cohorts import cutoff_calculator as cc
from components.utils.cohorts.sah_constants import NO, YES

AMYLOID = "2000000070"
AMYLOID_CUTOFF = "2000000297"
HDS = "2000000121"
HDS_ABNORMAL = "2000000122"


def amyloid_row(measure):
    return {"Patient ID": "P1", "Variable": "Amyloid Beta 1-42", "Measure": measure, "MeasureNumber": measure}


def test_emits_both_a_cut_off_and_an_abnormality_row():
    rows = cc.calculate(amyloid_row("450"), AMYLOID, {AMYLOID_CUTOFF: {"operator": "<", "value": 600}})

    assert [row["VariableConcept"] for row in rows] == ["2000000297", "2000000071"]


def test_records_which_cut_off_was_applied():
    rows = cc.calculate(amyloid_row("450"), AMYLOID, {AMYLOID_CUTOFF: {"operator": "<", "value": 600}})

    cut_off = rows[0]
    assert cut_off["Variable"] == "Amyloid Beta 1-42 Cut-off"
    assert cut_off["MeasureString"] == "<600"
    assert cut_off["Measure"] == "Calculated automatically"
    assert cut_off["MeasureNumber"] is None


def test_a_measure_under_a_less_than_cut_off_is_abnormal():
    rows = cc.calculate(amyloid_row("450"), AMYLOID, {AMYLOID_CUTOFF: {"operator": "<", "value": 600}})

    assert rows[1]["MeasureConcept"] == YES


def test_a_measure_over_a_less_than_cut_off_is_normal():
    rows = cc.calculate(amyloid_row("900"), AMYLOID, {AMYLOID_CUTOFF: {"operator": "<", "value": 600}})

    assert rows[1]["MeasureConcept"] == NO


def test_a_greater_than_cut_off_reads_the_other_way():
    tau_row = {"Patient ID": "P1", "Measure": "450"}
    rules = {"2000000298": {"operator": ">", "value": 400}}

    rows = cc.calculate(tau_row, "2000000075", rules)

    assert rows[1]["MeasureConcept"] == YES


def test_a_fixed_threshold_emits_only_the_verdict():
    rows = cc.calculate({"Measure": "60"}, HDS, {HDS_ABNORMAL: {"operator": ">", "value": 52}})

    assert len(rows) == 1
    assert rows[0]["Variable"] == "HDS Abnormal"
    assert rows[0]["MeasureConcept"] == YES


def test_a_concept_with_no_cut_off_relation_derives_nothing():
    assert cc.calculate({"Measure": "10"}, "2000000999", {AMYLOID_CUTOFF: {"operator": "<", "value": 600}}) == []


def test_no_rule_for_the_concept_derives_nothing():
    assert cc.calculate(amyloid_row("450"), AMYLOID, {}) == []


def test_a_rule_that_declines_to_set_a_threshold_derives_nothing():
    rules = {AMYLOID_CUTOFF: {"conditionalMethod": lambda row: (None, None)}}

    assert cc.calculate(amyloid_row("450"), AMYLOID, rules) == []


def test_a_rule_can_decide_the_threshold_from_the_row():
    rules = {AMYLOID_CUTOFF: {"conditionalMethod": lambda row: ("<", 1000)}}

    rows = cc.calculate(amyloid_row("900"), AMYLOID, rules)

    assert rows[0]["MeasureString"] == "<1000"
    assert rows[1]["MeasureConcept"] == YES


def test_a_non_numeric_measure_yields_the_cut_off_but_no_verdict():
    rows = cc.calculate(amyloid_row("n.a."), AMYLOID, {AMYLOID_CUTOFF: {"operator": "<", "value": 600}})

    assert [row["VariableConcept"] for row in rows] == ["2000000297"]


def test_an_unrecognised_operator_yields_no_verdict():
    rows = cc.calculate(amyloid_row("450"), AMYLOID, {AMYLOID_CUTOFF: {"operator": "~", "value": 600}})

    assert [row["VariableConcept"] for row in rows] == ["2000000297"]


def test_the_row_it_was_given_is_left_alone():
    row = amyloid_row("450")

    cc.calculate(row, AMYLOID, {AMYLOID_CUTOFF: {"operator": "<", "value": 600}})

    assert row["Measure"] == "450"
    assert row["Variable"] == "Amyloid Beta 1-42"


def test_the_derived_rows_keep_the_identifying_columns():
    rows = cc.calculate(amyloid_row("450"), AMYLOID, {AMYLOID_CUTOFF: {"operator": "<", "value": 600}})

    assert all(row["Patient ID"] == "P1" for row in rows)


def test_no_measure_value_reaches_the_log(caplog):
    with caplog.at_level("WARNING"):
        cc.calculate(amyloid_row("1234.5"), AMYLOID, {AMYLOID_CUTOFF: {"operator": "~", "value": 600}})

    assert "1234.5" not in caplog.text
