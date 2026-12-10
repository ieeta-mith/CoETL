"""Clean data by removing duplicates, filling missing values, and dropping outliers."""

from __future__ import annotations

from typing import Dict

import numpy as np
import pandas as pd
from airflow.sdk import task
from scipy import stats
from sklearn.ensemble import IsolationForest

from components.utils.pandas_io import to_records


def _fill_missing(frame: pd.DataFrame, strategy: str) -> pd.DataFrame:
    """Fill or drop missing values according to ``strategy``."""
    if strategy == "drop":
        return frame.dropna()

    if strategy in ("mean", "median"):
        numeric_cols = frame.select_dtypes(include=[np.number]).columns
        fill_values = frame[numeric_cols].mean() if strategy == "mean" else frame[numeric_cols].median()
        frame[numeric_cols] = frame[numeric_cols].fillna(fill_values)
        for col in frame.columns.difference(numeric_cols):
            mode = frame[col].mode()
            if not mode.empty:
                frame[col] = frame[col].fillna(mode[0])
        return frame

    if strategy == "mode":
        for col in frame.columns:
            mode = frame[col].mode()
            if not mode.empty:
                frame[col] = frame[col].fillna(mode[0])
        return frame

    if strategy == "forward_fill":
        return frame.ffill()

    if strategy == "backward_fill":
        return frame.bfill()

    return frame


def _drop_outliers(frame: pd.DataFrame, method: str, threshold: float) -> pd.DataFrame:
    """Drop rows flagged as outliers in any numeric column, by ``method``."""
    if method == "none" or frame.empty:
        return frame

    numeric_cols = frame.select_dtypes(include=[np.number]).columns
    if len(numeric_cols) == 0:
        return frame

    if method == "zscore":
        for col in numeric_cols:
            non_null = frame[col].dropna()
            z_scores = np.abs(stats.zscore(non_null))
            outlier_index = non_null.index[z_scores > threshold]
            frame = frame[~frame.index.isin(outlier_index)]

    elif method == "iqr":
        for col in numeric_cols:
            q1, q3 = frame[col].quantile(0.25), frame[col].quantile(0.75)
            iqr = q3 - q1
            lower, upper = q1 - threshold * iqr, q3 + threshold * iqr
            frame = frame[(frame[col] >= lower) & (frame[col] <= upper)]

    elif method == "isolation_forest" and len(frame) > 10:
        model = IsolationForest(contamination=0.1, random_state=42)
        is_outlier = model.fit_predict(frame[numeric_cols].fillna(0)) == -1
        frame = frame[~is_outlier]

    return frame


@task
def data_cleaning(
    data: Dict[str, object],
    remove_duplicates: bool = True,
    handle_missing_values: str = "drop",
    outlier_detection: str = "zscore",
    outlier_threshold: float = 3.0,
) -> Dict[str, object]:
    """Clean data by handling duplicates, missing values, and outliers.

    Args:
        data: Input data from an extraction or transformation task.
        remove_duplicates: Whether to remove duplicate records.
        handle_missing_values: Strategy for missing values (drop, mean, median, mode,
            forward_fill, backward_fill).
        outlier_detection: Method for outlier detection (none, zscore, iqr, isolation_forest).
        outlier_threshold: Threshold for outlier detection.

    Returns:
        Dictionary containing cleaned data and metadata.
    """
    input_data = data.get("data", [])
    if not input_data:
        raise ValueError("No data provided for cleaning")

    frame = pd.DataFrame(input_data)
    original_shape = frame.shape

    duplicates_removed = 0
    if remove_duplicates:
        initial_rows = len(frame)
        frame = frame.drop_duplicates()
        duplicates_removed = initial_rows - len(frame)

    missing_before = int(frame.isnull().sum().sum())
    if missing_before > 0:
        frame = _fill_missing(frame, handle_missing_values)
    missing_after = int(frame.isnull().sum().sum())

    initial_rows = len(frame)
    frame = _drop_outliers(frame, outlier_detection, outlier_threshold)
    outliers_removed = initial_rows - len(frame)

    final_shape = frame.shape

    cleaning_stats = {
        "original_rows": original_shape[0],
        "original_columns": original_shape[1],
        "final_rows": final_shape[0],
        "final_columns": final_shape[1],
        "duplicates_removed": duplicates_removed,
        "missing_values_before": missing_before,
        "missing_values_after": missing_after,
        "outliers_removed": outliers_removed,
        "missing_strategy": handle_missing_values,
        "outlier_method": outlier_detection,
    }

    return {
        "data": to_records(frame),
        "filename": f"cleaned_{data.get('filename', 'data')}.csv",
        "cleaning_stats": cleaning_stats,
        "shape": final_shape,
    }
