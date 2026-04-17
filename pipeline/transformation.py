"""
Local transformation pipeline: Bronze → Silver → Gold.
Uses Pandas for all processing — runs entirely on the local machine.
"""
import json
import logging
from datetime import datetime

logger = logging.getLogger(__name__)


def bronze_to_silver() -> None:
    import pandas as pd
    from config.settings import settings

    bronze_raw_path = settings.DATA_PATH / "bronze" / "raw"
    if not bronze_raw_path.exists():
        logger.warning("No raw data in Bronze yet — skipping Silver transformation.")
        return

    all_dfs = []
    for file_path in bronze_raw_path.rglob("*.parquet"):
        symbol = file_path.parent.name
        df = pd.read_parquet(file_path)
        if df.empty:
            continue
        # Alpha Vantage uses "1. open" style column names
        col_map = {
            c: c.split(". ")[-1].lower() if ". " in c else c.lower()
            for c in df.columns
        }
        df = df.rename(columns=col_map)
        df["symbol"] = symbol
        all_dfs.append(df)

    if not all_dfs:
        logger.warning("All Bronze files were empty — nothing to process.")
        return

    combined_df = pd.concat(all_dfs, ignore_index=True)

    expected_cols = [
        "date", "symbol", "open", "high", "low", "close",
        "volume", "ingestion_timestamp", "data_source",
    ]
    for col in expected_cols:
        if col not in combined_df.columns:
            combined_df[col] = pd.NA

    combined_df = combined_df[expected_cols]
    combined_df["date"] = pd.to_datetime(combined_df["date"], utc=True).dt.tz_localize(None)
    combined_df["symbol"] = combined_df["symbol"].astype(str)

    for col in ["open", "high", "low", "close", "volume"]:
        combined_df[col] = pd.to_numeric(combined_df[col], errors="coerce")

    combined_df = (
        combined_df
        .sort_values("date", ascending=False)
        .drop_duplicates(subset=["symbol", "date"])
    )
    combined_df = combined_df.sort_values(["symbol", "date"])
    combined_df["close"] = combined_df.groupby("symbol")["close"].ffill()
    combined_df = combined_df.dropna(subset=["volume"])

    total_records = 0
    for symbol, group_df in combined_df.groupby("symbol"):
        for date_val, date_df in group_df.groupby(group_df["date"].dt.strftime("%Y-%m-%d")):
            save_dir = settings.DATA_PATH / "silver" / symbol
            save_dir.mkdir(parents=True, exist_ok=True)
            date_df.to_parquet(save_dir / f"{date_val}.parquet", engine="pyarrow", index=False)
            total_records += len(date_df)

    logger.info(f"Bronze → Silver: {total_records:,} records saved.")


def silver_to_gold() -> None:
    import pandas as pd
    from config.settings import settings

    silver_path = settings.DATA_PATH / "silver"
    if not silver_path.exists():
        logger.warning("Silver layer is empty — skipping Gold transformation.")
        return

    all_silver = [pd.read_parquet(f) for f in silver_path.rglob("*.parquet")]
    if not all_silver:
        logger.warning("No Silver files found — skipping Gold transformation.")
        return

    df = pd.concat(all_silver, ignore_index=True)
    df = df.sort_values(["symbol", "date"]).reset_index(drop=True)

    results = []
    for symbol, group in df.groupby("symbol"):
        g = group.copy()
        close = g["close"]

        g["SMA_20"] = close.rolling(window=20).mean()
        g["SMA_50"] = close.rolling(window=50).mean()
        g["EMA_12"] = close.ewm(span=12, adjust=False).mean()
        g["EMA_26"] = close.ewm(span=26, adjust=False).mean()
        g["MACD"] = g["EMA_12"] - g["EMA_26"]
        g["MACD_signal"] = g["MACD"].ewm(span=9, adjust=False).mean()
        g["MACD_hist"] = g["MACD"] - g["MACD_signal"]

        delta = close.diff()
        gain = delta.where(delta > 0, 0).rolling(window=14).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(window=14).mean()
        rs = gain / loss.replace(0, 1e-10)
        g["RSI_14"] = 100 - (100 / (1 + rs))

        g["daily_return"] = close.pct_change() * 100
        g["rolling_volatility_30d"] = g["daily_return"].rolling(window=30).std()

        g["data_quality_flag"] = "OK"
        out_of_bounds = g["RSI_14"].notna() & ((g["RSI_14"] < 0) | (g["RSI_14"] > 100))
        g.loc[out_of_bounds, "data_quality_flag"] = "CHECK"

        results.append(g)

    final_df = pd.concat(results, ignore_index=True)

    gold_dir = settings.DATA_PATH / "gold"
    for symbol, group in final_df.groupby("symbol"):
        part_dir = gold_dir / f"symbol={symbol}"
        part_dir.mkdir(parents=True, exist_ok=True)
        group.to_parquet(
            part_dir / "part-00000.snappy.parquet",
            engine="pyarrow",
            index=False,
            compression="snappy",
        )

    logger.info(
        f"Silver → Gold: {len(final_df):,} rows across {final_df['symbol'].nunique()} symbols."
    )


def update_metadata() -> None:
    """Writes gold/manifest.json with current pipeline state."""
    import pandas as pd
    from config.settings import settings

    gold_dir = settings.DATA_PATH / "gold"
    all_files = list(gold_dir.glob("symbol=*/*.parquet"))

    if not all_files:
        logger.warning("No Gold data to index yet.")
        return

    all_dfs = []
    for f in all_files:
        symbol = f.parent.name.split("=")[1]
        temp = pd.read_parquet(f)
        temp["symbol"] = symbol
        all_dfs.append(temp)

    combined = pd.concat(all_dfs, ignore_index=True)
    manifest = {
        "last_updated": datetime.utcnow().isoformat(),
        "symbols_included": combined["symbol"].unique().tolist(),
        "total_rows": len(combined),
        "gold_format": "hive_partitioned",
    }

    with open(gold_dir / "manifest.json", "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=4)

    logger.info(f"Manifest updated — {len(manifest['symbols_included'])} symbols, {manifest['total_rows']:,} rows.")
