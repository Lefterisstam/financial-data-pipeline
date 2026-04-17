import logging
from datetime import datetime, timezone
from typing import Dict, List

import pandas as pd
import yfinance as yf

from config.settings import settings

logger = logging.getLogger(__name__)


class YahooFinanceIngester:
    """Fetches historical stock prices from Yahoo Finance and saves them to Bronze."""

    def fetch_historical(self, symbol: str, period: str = "1y") -> pd.DataFrame:
        logger.info(f"Downloading {symbol} from Yahoo Finance (period: {period})...")

        ticker = yf.Ticker(symbol)
        df = ticker.history(period=period)

        if df.empty:
            raise ValueError(f"Yahoo Finance returned no data for {symbol} (period={period}).")

        df.reset_index(inplace=True)
        df["ingestion_timestamp"] = datetime.now(tz=timezone.utc).isoformat()
        df["data_source"] = "yahoo_finance"

        self._save_to_bronze(symbol, df)
        return df

    def fetch_multiple(self, symbols: List[str], period: str = "1y") -> Dict[str, pd.DataFrame]:
        logger.info(f"Downloading {len(symbols)} symbol(s) from Yahoo Finance: {', '.join(symbols)}")
        results: Dict[str, pd.DataFrame] = {}

        for symbol in symbols:
            try:
                df = self.fetch_historical(symbol=symbol, period=period)
                results[symbol] = df
            except Exception as e:
                logger.error(f"Skipping {symbol}: {e}")

        return results

    def _save_to_bronze(self, symbol: str, df: pd.DataFrame) -> None:
        today_date = datetime.now().strftime("%Y-%m-%d")
        save_dir = settings.DATA_PATH / "bronze" / "raw" / symbol
        save_dir.mkdir(parents=True, exist_ok=True)
        file_path = save_dir / f"{today_date}_yf.parquet"
        df.to_parquet(file_path, engine="pyarrow", index=False)
        logger.info(f"Saved {symbol} (Yahoo Finance) → Bronze.")
