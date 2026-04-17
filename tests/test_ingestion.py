import pytest
import pandas as pd
from unittest.mock import MagicMock, patch
from requests.exceptions import ConnectionError


# ─────────────────────────────────────────────────────────────────────────────
# Alpha Vantage
# ─────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def mock_alpha_vantage_response():
    return {
        "Meta Data": {
            "1. Information": "Daily Prices (open, high, low, close) and Volumes",
            "2. Symbol": "AAPL",
        },
        "Time Series (Daily)": {
            "2024-05-10": {
                "1. open": "184.9000", "2. high": "185.0900",
                "3. low": "182.1300",  "4. close": "183.0500", "5. volume": "50759496",
            },
            "2024-05-09": {
                "1. open": "182.5600", "2. high": "184.6600",
                "3. low": "182.1100",  "4. close": "184.3200", "5. volume": "48982974",
            },
        },
    }


@patch("ingestion.alpha_vantage.settings")
@patch("ingestion.alpha_vantage.requests.get")
@patch("ingestion.alpha_vantage.AlphaVantageIngester._save_to_bronze")
def test_alpha_vantage_success(mock_save, mock_get, mock_settings, mock_alpha_vantage_response):
    """Successful fetch returns correct columns and row count."""
    mock_settings.ALPHA_VANTAGE_API_KEY = "dummy_key"

    mock_response = MagicMock()
    mock_response.json.return_value = mock_alpha_vantage_response
    mock_get.return_value = mock_response

    from ingestion.alpha_vantage import AlphaVantageIngester
    df = AlphaVantageIngester().fetch_daily_prices("AAPL")

    assert not df.empty
    assert "date" in df.columns
    assert "ingestion_timestamp" in df.columns
    assert "data_source" in df.columns
    assert len(df) == 2
    mock_save.assert_called_once()
    assert df.iloc[0]["date"] == "2024-05-10"


@patch("ingestion.alpha_vantage.settings")
@patch("ingestion.alpha_vantage.requests.get")
def test_alpha_vantage_rate_limit(mock_get, mock_settings):
    """Rate-limit response raises ValueError."""
    mock_settings.ALPHA_VANTAGE_API_KEY = "dummy_key"

    mock_response = MagicMock()
    mock_response.json.return_value = {
        "Information": "Thank you for using Alpha Vantage! Our standard API call frequency is 5 calls per minute."
    }
    mock_get.return_value = mock_response

    from ingestion.alpha_vantage import AlphaVantageIngester
    with pytest.raises(ValueError, match="Rate limit exceeded"):
        AlphaVantageIngester().fetch_daily_prices("AAPL")


@patch("ingestion.alpha_vantage.settings")
@patch("ingestion.alpha_vantage.requests.get")
def test_alpha_vantage_retry_logic(mock_get, mock_settings):
    """Connection errors exhaust 3 retries before surfacing."""
    mock_settings.ALPHA_VANTAGE_API_KEY = "dummy_key"
    mock_get.side_effect = ConnectionError("Connection dropped")

    from ingestion.alpha_vantage import AlphaVantageIngester
    with pytest.raises(ConnectionError):
        AlphaVantageIngester().fetch_daily_prices("AAPL")

    assert mock_get.call_count == 3


# ─────────────────────────────────────────────────────────────────────────────
# Yahoo Finance
# ─────────────────────────────────────────────────────────────────────────────

@patch("ingestion.yahoo_finance.settings")
@patch("ingestion.yahoo_finance.yf.Ticker")
@patch("ingestion.yahoo_finance.YahooFinanceIngester._save_to_bronze")
def test_yahoo_finance_success(mock_save, mock_ticker_class, mock_settings):
    """Successful fetch includes reset index and metadata columns."""
    mock_settings.LOG_LEVEL = "INFO"

    dummy_df = pd.DataFrame({
        "Date": pd.to_datetime(["2024-05-09", "2024-05-10"]),
        "Open":   [182.56, 184.90],
        "High":   [184.66, 185.09],
        "Low":    [182.11, 182.13],
        "Close":  [184.32, 183.05],
        "Volume": [48982974, 50759496],
    }).set_index("Date")

    mock_ticker_instance = MagicMock()
    mock_ticker_instance.history.return_value = dummy_df
    mock_ticker_class.return_value = mock_ticker_instance

    from ingestion.yahoo_finance import YahooFinanceIngester
    df = YahooFinanceIngester().fetch_historical("MSFT")

    assert not df.empty
    assert "Date" in df.columns
    assert "ingestion_timestamp" in df.columns
    assert "data_source" in df.columns
    assert len(df) == 2
    mock_save.assert_called_once()


@patch("ingestion.yahoo_finance.settings")
@patch("ingestion.yahoo_finance.yf.Ticker")
def test_yahoo_finance_empty_data(mock_ticker_class, mock_settings):
    """Empty response raises ValueError."""
    mock_settings.LOG_LEVEL = "INFO"

    mock_ticker_instance = MagicMock()
    mock_ticker_instance.history.return_value = pd.DataFrame()
    mock_ticker_class.return_value = mock_ticker_instance

    from ingestion.yahoo_finance import YahooFinanceIngester
    with pytest.raises(ValueError, match="No data returned"):
        YahooFinanceIngester().fetch_historical("INVALID")
