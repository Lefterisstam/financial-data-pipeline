#!/usr/bin/env python3
"""
Financial Data Pipeline — standalone runner.

Usage:
    python run_pipeline.py                       # full pipeline
    python run_pipeline.py --skip-ingestion      # transform + quality only
    python run_pipeline.py --symbols AAPL MSFT   # specific symbols

Schedule (weekdays 18:00 UTC, after market close):
    Linux/macOS:  0 18 * * 1-5  cd /path/to/project && python run_pipeline.py
    Windows Task: Action = python run_pipeline.py, Trigger = Weekly Mon-Fri 18:00
"""
import argparse
import logging
import sys
from datetime import datetime

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(message)s",
    datefmt="%H:%M:%S",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("pipeline")

DEFAULT_SYMBOLS = ["AAPL", "GOOGL", "MSFT", "AMZN", "TSLA", "NVDA"]


def check_api_health() -> bool:
    import requests
    try:
        resp = requests.get(
            "https://www.alphavantage.co/query",
            params={"function": "TIME_SERIES_DAILY", "symbol": "IBM", "apikey": "demo"},
            timeout=15,
        )
        return resp.status_code == 200
    except Exception as e:
        logger.warning(f"Could not reach Alpha Vantage: {e}")
        return False


def run_ingestion(symbols: list) -> None:
    from ingestion.alpha_vantage import AlphaVantageIngester
    from ingestion.yahoo_finance import YahooFinanceIngester

    AlphaVantageIngester().fetch_multiple_symbols(symbols)
    YahooFinanceIngester().fetch_multiple(symbols=symbols, period="1y")


def validate_bronze(symbols: list) -> None:
    from config.settings import settings
    today = datetime.now().strftime("%Y-%m-%d")
    missing, empty = [], []
    for symbol in symbols:
        bronze_dir = settings.DATA_PATH / "bronze" / "raw" / symbol
        today_files = list(bronze_dir.glob(f"{today}*.parquet")) if bronze_dir.exists() else []
        if not today_files:
            missing.append(symbol)
        else:
            empty += [str(p) for p in today_files if p.stat().st_size == 0]
    if missing or empty:
        raise ValueError(
            f"Raw data missing for: {missing}. Empty files: {empty}"
        )
    logger.info("Raw data looks good — moving on.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Financial Data Pipeline")
    parser.add_argument("--symbols", nargs="+", default=DEFAULT_SYMBOLS, metavar="SYMBOL")
    parser.add_argument("--skip-ingestion", action="store_true",
                        help="Skip ingestion, run transform + quality only")
    args = parser.parse_args()

    symbols = args.symbols
    start = datetime.now()
    logger.info(f"Starting pipeline — {len(symbols)} symbol(s): {', '.join(symbols)}")

    # ── Step 1-2: Ingestion ────────────────────────────────────────────
    if not args.skip_ingestion:
        logger.info("Step 1/4  Checking if Alpha Vantage is online...")
        if not check_api_health():
            logger.warning("Alpha Vantage seems unreachable — will try anyway.")

        logger.info("Step 2/4  Downloading market data...")
        run_ingestion(symbols)
        validate_bronze(symbols)
    else:
        logger.info("Steps 1-2  Skipping data download.")

    # ── Step 3: Transformation ─────────────────────────────────────────
    logger.info("Step 3/4  Transforming data (Bronze → Silver → Gold)...")
    from pipeline.transformation import bronze_to_silver, silver_to_gold, update_metadata
    bronze_to_silver()
    silver_to_gold()
    update_metadata()

    # ── Step 4: Quality checks ─────────────────────────────────────────
    logger.info("Step 4/4  Running quality checks...")
    from pipeline.quality_runner import (
        check_silver_quality, check_gold_quality,
        generate_quality_report, run_ge_validation,
    )

    silver_report: dict = {"check_silver": "FAIL", "details": ["Not run"], "rows_checked": 0}
    gold_report:   dict = {"check_gold":   "FAIL", "details": ["Not run"], "rows_checked": 0}

    try:
        silver_report = check_silver_quality()
    except ValueError as exc:
        logger.error(f"Silver quality check failed: {exc}")

    try:
        gold_report = check_gold_quality()
    except ValueError as exc:
        logger.error(f"Gold quality check failed: {exc}")

    generate_quality_report(silver_report, gold_report)
    run_ge_validation()

    # ── Summary ────────────────────────────────────────────────────────
    overall = (
        "PASS"
        if silver_report.get("check_silver") == "PASS"
        and gold_report.get("check_gold") == "PASS"
        else "FAIL"
    )
    elapsed = (datetime.now() - start).total_seconds()
    status_label = "All good!" if overall == "PASS" else "Some checks failed."
    logger.info(
        f"Pipeline finished in {elapsed:.0f}s — {status_label} "
        f"({silver_report.get('rows_checked', '?')} silver rows, "
        f"{gold_report.get('rows_checked', '?')} gold rows)"
    )

    if overall == "FAIL":
        sys.exit(1)


if __name__ == "__main__":
    main()
