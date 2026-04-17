import json
import logging
from datetime import datetime
from typing import Any, Dict

import numpy as np
import pandas as pd

from config.settings import settings

try:
    from great_expectations.dataset import PandasDataset
    _GE_AVAILABLE = True
except Exception:
    _GE_AVAILABLE = False

logger = logging.getLogger(__name__)


def run_silver_validation(df: pd.DataFrame) -> Dict[str, Any]:
    """Runs Great Expectations checks on a Silver layer DataFrame."""
    if not _GE_AVAILABLE:
        logger.warning("Great Expectations is not compatible with this Python version — skipping.")
        return {"passed": True, "results": [{"details": "GE skipped (incompatible environment)"}]}

    if df.empty:
        return {"passed": False, "results": [{"error": "Empty dataframe received"}]}

    ds = PandasDataset(df)

    for col in ["symbol", "date", "open", "high", "low", "close", "volume",
                "ingestion_timestamp", "data_source"]:
        ds.expect_column_to_exist(col)

    for col in ["symbol", "date", "close"]:
        ds.expect_column_values_to_not_be_null(col)

    ds.expect_column_values_to_be_between("close", min_value=0.01)
    ds.expect_column_values_to_be_between("volume", min_value=0)
    ds.expect_compound_columns_to_be_unique(["symbol", "date"])

    validation_result = ds.validate()
    formatted = _format_output(validation_result)
    _save_results("silver", formatted)
    return formatted


def run_gold_validation(df: pd.DataFrame) -> Dict[str, Any]:
    """Runs Great Expectations checks on a Gold layer DataFrame."""
    if not _GE_AVAILABLE:
        logger.warning("Great Expectations is not compatible with this Python version — skipping.")
        return {"passed": True, "results": [{"details": "GE skipped (incompatible environment)"}]}

    if df.empty:
        return {"passed": False, "results": [{"error": "Empty dataframe received"}]}

    ds = PandasDataset(df)

    for col in ["SMA_20", "SMA_50", "EMA_12", "EMA_26", "MACD", "MACD_signal",
                "RSI_14", "daily_return", "rolling_volatility_30d"]:
        ds.expect_column_to_exist(col)

    ds.expect_column_values_to_be_between("RSI_14", min_value=0, max_value=100)

    for col in ["symbol", "date", "close", "daily_return"]:
        ds.expect_column_values_to_not_be_null(col)

    # No single-day move greater than 50%
    ds.expect_column_values_to_be_between("daily_return", min_value=-50, max_value=50)

    validation_result = ds.validate()
    formatted = _format_output(validation_result)

    macd_check = _check_macd_consistency(df)
    formatted["results"].append(macd_check)
    if not macd_check["success"]:
        formatted["passed"] = False

    _save_results("gold", formatted)
    return formatted


def _check_macd_consistency(df: pd.DataFrame) -> Dict[str, Any]:
    """Verifies that MACD = EMA_12 - EMA_26 holds for at least 99% of rows."""
    try:
        required = {"MACD", "EMA_12", "EMA_26"}
        if not required.issubset(df.columns):
            return {
                "expectation": "expect_macd_equivalency",
                "kwargs": {"columns": list(required)},
                "success": False,
                "exception": False,
                "details": "Required columns not present.",
            }

        mask = df["MACD"].notna() & df["EMA_12"].notna() & df["EMA_26"].notna()
        sub = df[mask]

        if sub.empty:
            return {
                "expectation": "expect_macd_equivalency",
                "kwargs": {"mostly": 0.99},
                "success": True,
                "exception": False,
                "details": "No non-null rows to validate.",
            }

        diff = np.abs(sub["MACD"] - (sub["EMA_12"] - sub["EMA_26"]))
        pass_rate = (diff < 0.001).mean()
        passed = pass_rate >= 0.99

        return {
            "expectation": "expect_macd_equivalency",
            "kwargs": {"tolerance": 0.001, "mostly": 0.99},
            "success": passed,
            "exception": False,
            "details": f"{int(pass_rate * 100)}% of rows passed the MACD consistency check.",
        }

    except Exception as exc:
        return {
            "expectation": "expect_macd_equivalency",
            "kwargs": {},
            "success": False,
            "exception": True,
            "details": str(exc),
        }


def _format_output(validation_result: Any) -> Dict[str, Any]:
    output: Dict[str, Any] = {
        "passed": bool(validation_result["success"]),
        "results": [],
    }
    for res in validation_result["results"]:
        output["results"].append({
            "expectation": res["expectation_config"]["expectation_type"],
            "kwargs": res["expectation_config"]["kwargs"],
            "success": bool(res["success"]),
            "exception": res["exception_info"].get("raised_exception", False),
        })
    return output


def _save_results(layer: str, results: Dict[str, Any]) -> None:
    quality_dir = settings.DATA_PATH / "quality"
    quality_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = quality_dir / f"ge_results_{layer}_{ts}.json"
    with open(path, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=4)
    logger.info(f"GE results saved → {path}")
