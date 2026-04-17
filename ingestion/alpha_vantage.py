import logging
import time
from datetime import datetime, timezone
from typing import Dict, List

import pandas as pd
import requests
from tenacity import retry, wait_exponential, stop_after_attempt, retry_if_exception_type

from config.settings import settings

logger = logging.getLogger(__name__)


class AlphaVantageIngester:
    """Fetches daily stock prices from Alpha Vantage and saves them to Bronze."""

    BASE_URL = "https://www.alphavantage.co/query"

    def __init__(self) -> None:
        self.api_key = settings.ALPHA_VANTAGE_API_KEY
        if not self.api_key:
            logger.warning("Alpha Vantage API key is missing!")

    @retry(
        retry=retry_if_exception_type((requests.ConnectionError, requests.Timeout, ValueError)),
        wait=wait_exponential(multiplier=1, min=4, max=60),
        stop=stop_after_attempt(3),
        reraise=True,
    )
    def fetch_daily_prices(self, symbol: str, outputsize: str = "compact") -> pd.DataFrame:
        logger.info(f"Downloading {symbol} from Alpha Vantage...")

        params = {
            "function": "TIME_SERIES_DAILY",
            "symbol": symbol,
            "outputsize": outputsize,
            "apikey": self.api_key,
            "datatype": "json",
        }

        response = requests.get(self.BASE_URL, params=params, timeout=15)
        response.raise_for_status()
        data = response.json()

        if "Error Message" in data:
            raise ValueError(f"Alpha Vantage error for {symbol}: {data['Error Message']}")

        if "Information" in data and "rate limit" in data["Information"].lower():
            logger.warning("Alpha Vantage rate limit hit — will retry shortly.")
            raise ValueError("Rate limit exceeded")

        if "Time Series (Daily)" not in data:
            raise ValueError(f"Unexpected response from Alpha Vantage for {symbol}.")

        time_series = data["Time Series (Daily)"]
        df = pd.DataFrame.from_dict(time_series, orient="index")
        df.index.name = "date"
        df.reset_index(inplace=True)

        df["ingestion_timestamp"] = datetime.now(tz=timezone.utc).isoformat()
        df["data_source"] = "alpha_vantage"

        self._save_to_bronze(symbol, df)
        return df

    def fetch_multiple_symbols(self, symbols: List[str]) -> Dict[str, pd.DataFrame]:
        """Fetch data for multiple symbols, respecting the 5 req/min rate limit."""
        logger.info(f"Downloading {len(symbols)} symbol(s) from Alpha Vantage: {', '.join(symbols)}")
        results: Dict[str, pd.DataFrame] = {}

        for i, symbol in enumerate(symbols):
            try:
                df = self.fetch_daily_prices(symbol=symbol, outputsize="compact")
                results[symbol] = df
            except Exception as e:
                logger.error(f"Could not download {symbol}: {e}")

            if i < len(symbols) - 1:
                time.sleep(12)  # 5 requests/min limit

        return results

    def _save_to_bronze(self, symbol: str, df: pd.DataFrame) -> None:
        today_date = datetime.now().strftime("%Y-%m-%d")
        save_dir = settings.DATA_PATH / "bronze" / "raw" / symbol
        save_dir.mkdir(parents=True, exist_ok=True)
        file_path = save_dir / f"{today_date}_av.parquet"
        df.to_parquet(file_path, engine="pyarrow", index=False)
        logger.info(f"Saved {symbol} (Alpha Vantage) → Bronze.")
