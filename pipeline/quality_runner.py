"""
Data quality checks for the Silver and Gold layers.
"""
import json
import logging
from datetime import datetime, timedelta
from typing import Any, Dict

logger = logging.getLogger(__name__)


def run_ge_validation() -> None:
    """
    Runs Great Expectations validation on Silver and Gold data and saves
    ge_results_*.json files that the dashboard's Data Quality tab reads.
    """
    import pandas as pd
    from config.settings import settings

    try:
        from quality.ge_suite import run_silver_validation, run_gold_validation
    except Exception as exc:
        logger.warning(f"Great Expectations not available — skipping: {exc}")
        return

    silver_path = settings.DATA_PATH / "silver"
    if silver_path.exists():
        all_dfs = [pd.read_parquet(f) for f in silver_path.rglob("*.parquet")]
        if all_dfs:
            df = pd.concat(all_dfs, ignore_index=True)
            try:
                run_silver_validation(df)
                logger.info("Great Expectations: Silver validated.")
            except Exception as exc:
                logger.warning(f"Great Expectations Silver validation failed: {exc}")

    gold_dir = settings.DATA_PATH / "gold"
    all_files = list(gold_dir.glob("symbol=*/*.parquet")) if gold_dir.exists() else []
    if all_files:
        all_dfs = []
        for f in all_files:
            symbol = f.parent.name.split("=")[1]
            temp = pd.read_parquet(f)
            temp["symbol"] = symbol
            all_dfs.append(temp)
        df = pd.concat(all_dfs, ignore_index=True)
        try:
            run_gold_validation(df)
            logger.info("Great Expectations: Gold validated.")
        except Exception as exc:
            logger.warning(f"Great Expectations Gold validation failed: {exc}")


def check_silver_quality() -> Dict[str, Any]:
    """
    Validates the Silver layer. Checks for nulls, valid prices, no duplicates, and freshness.
    Raises ValueError if any check fails.
    """
    import pandas as pd
    from config.settings import settings

    silver_path = settings.DATA_PATH / "silver"
    report: Dict[str, Any] = {"check_silver": "PASS", "details": [], "rows_checked": 0}

    if not silver_path.exists():
        report["check_silver"] = "FAIL"
        report["details"].append("Silver layer hasn't been created yet.")
        return report

    try:
        all_dfs = [pd.read_parquet(f) for f in silver_path.rglob("*.parquet")]

        if not all_dfs:
            report["check_silver"] = "FAIL"
            report["details"].append("No Silver files found — did the pipeline run?")
            return report

        df = pd.concat(all_dfs, ignore_index=True)
        report["rows_checked"] = int(len(df))

        nulls = df[["close", "date", "symbol"]].isnull().sum()
        if nulls.any():
            report["check_silver"] = "FAIL"
            report["details"].append(
                f"Missing values in key columns: {nulls[nulls > 0].to_dict()}"
            )

        if (df["close"] <= 0).any():
            report["check_silver"] = "FAIL"
            report["details"].append("Some closing prices are zero or negative.")
        if (df["volume"] < 0).any():
            report["check_silver"] = "FAIL"
            report["details"].append("Some volume values are negative.")

        df["date"] = pd.to_datetime(df["date"])
        max_date = df["date"].max()
        # 10-day window to account for weekends and holidays
        freshness_cutoff = pd.Timestamp(datetime.now() - timedelta(days=10))
        if max_date < freshness_cutoff:
            report["check_silver"] = "FAIL"
            report["details"].append(
                f"Most recent data is from {max_date.date()} — that's over 10 days ago. "
                "Consider re-running the pipeline."
            )

        duplicates = df[df.duplicated(subset=["symbol", "date"])]
        if not duplicates.empty:
            report["check_silver"] = "FAIL"
            report["details"].append(
                f"Found {len(duplicates)} duplicate (symbol, date) entries."
            )

    except Exception as e:
        report["check_silver"] = "FAIL"
        report["details"].append(f"Unexpected error during check: {str(e)}")

    if report["check_silver"] == "FAIL":
        raise ValueError(f"Silver quality checks failed: {report['details']}")

    return report


def check_gold_quality() -> Dict[str, Any]:
    """
    Validates the Gold layer. Checks for required indicator columns, RSI bounds, and SMA warmup.
    Raises ValueError if any check fails.
    """
    import pandas as pd
    from config.settings import settings

    gold_dir = settings.DATA_PATH / "gold"
    report: Dict[str, Any] = {"check_gold": "PASS", "details": [], "rows_checked": 0}

    all_files = list(gold_dir.glob("symbol=*/*.parquet")) if gold_dir.exists() else []

    if not all_files:
        report["check_gold"] = "FAIL"
        report["details"].append("No Gold files found — did the pipeline run?")
        return report

    try:
        all_dfs = []
        for f in all_files:
            symbol = f.parent.name.split("=")[1]
            temp = pd.read_parquet(f)
            temp["symbol"] = symbol
            all_dfs.append(temp)

        df = pd.concat(all_dfs, ignore_index=True)
        report["rows_checked"] = int(len(df))

        # Normalise column names to uppercase for comparison
        df.columns = [
            c.upper()
            if c.upper() in {"SMA_20", "SMA_50", "EMA_12", "EMA_26", "MACD", "RSI_14",
                              "MACD_SIGNAL", "MACD_HIST"}
            else c
            for c in df.columns
        ]

        expected_feats = [
            "SMA_20", "SMA_50", "EMA_12", "EMA_26",
            "MACD", "MACD_signal", "RSI_14",
            "daily_return", "rolling_volatility_30d",
        ]
        df_cols_upper = {c.upper() for c in df.columns}
        missing_cols = [c for c in expected_feats if c.upper() not in df_cols_upper]
        if missing_cols:
            report["check_gold"] = "FAIL"
            report["details"].append(f"Missing indicator columns: {missing_cols}")

        rsi_col = next((c for c in df.columns if c.upper() == "RSI_14"), None)
        if rsi_col:
            rsi_vals = df[rsi_col].dropna()
            if (rsi_vals < 0).any() or (rsi_vals > 100).any():
                report["check_gold"] = "FAIL"
                report["details"].append("RSI values found outside the 0–100 range.")

        sma50_col = next((c for c in df.columns if c.upper() == "SMA_50"), None)
        if sma50_col:
            for symbol, group in df.groupby("symbol"):
                group = group.sort_values("date")
                if len(group) > 50:
                    nulls_after_warmup = group[sma50_col].iloc[50:].isnull().sum()
                    if nulls_after_warmup > 0:
                        report["check_gold"] = "FAIL"
                        report["details"].append(
                            f"{symbol}: {nulls_after_warmup} missing SMA 50 values after warmup period."
                        )

    except Exception as e:
        report["check_gold"] = "FAIL"
        report["details"].append(f"Unexpected error during check: {str(e)}")

    if report["check_gold"] == "FAIL":
        raise ValueError(f"Gold quality checks failed: {report['details']}")

    return report


def generate_quality_report(
    silver_report: Dict[str, Any],
    gold_report: Dict[str, Any],
) -> None:
    """Writes the combined quality results to a timestamped JSON report."""
    from config.settings import settings

    quality_dir = settings.DATA_PATH / "quality"
    quality_dir.mkdir(parents=True, exist_ok=True)

    today_date = datetime.now().strftime("%Y-%m-%d")
    report_path = quality_dir / f"report_{today_date}.json"

    final_report = {
        "timestamp": datetime.now().isoformat(),
        "silver": silver_report,
        "gold": gold_report,
        "overall_status": (
            "PASS"
            if silver_report.get("check_silver") == "PASS"
            and gold_report.get("check_gold") == "PASS"
            else "FAIL"
        ),
    }

    with open(report_path, "w", encoding="utf-8") as f:
        json.dump(final_report, f, indent=4)

    logger.info(f"Quality report saved → {report_path}")
