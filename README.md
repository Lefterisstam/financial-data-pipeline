# Financial Data Pipeline

![Python](https://img.shields.io/badge/Python-3.11+-blue?style=for-the-badge&logo=python)
![Pandas](https://img.shields.io/badge/Pandas-Data%20Processing-150458?style=for-the-badge&logo=pandas)
![Streamlit](https://img.shields.io/badge/Streamlit-Dashboard-FF4B4B?style=for-the-badge&logo=streamlit)
![Great Expectations](https://img.shields.io/badge/Data%20Quality-Great%20Expectations-orange?style=for-the-badge)

An end-to-end financial data pipeline. It pulls stock prices from two sources, computes technical indicators, runs data quality checks, and serves everything through an interactive dashboard.

---

## How it works

```
┌─────────────────────┐        ┌─────────────────────┐
│   Alpha Vantage API │        │    Yahoo Finance     │
└──────────┬──────────┘        └──────────┬──────────┘
           │                              │
           └──────────────┬───────────────┘
                          ▼
             ┌────────────────────────┐
             │  🥉 Bronze Layer        │
             │  data/bronze/raw/      │
             │  {SYMBOL}/{date}.parquet│
             └────────────┬───────────┘
                          │  bronze_to_silver()
                          ▼
             ┌────────────────────────┐
             │  🥈 Silver Layer        │
             │  data/silver/          │
             │  {SYMBOL}/{date}.parquet│
             └────────────┬───────────┘
                          │  silver_to_gold()
                          ▼
             ┌────────────────────────┐
             │  🥇 Gold Layer          │
             │  data/gold/            │
             │  symbol={SYMBOL}/      │
             └────────────┬───────────┘
                          │
             ┌────────────┴───────────┐
             │                        │
             ▼                        ▼
  ┌──────────────────┐    ┌───────────────────────┐
  │  Quality Reports  │    │  Streamlit Dashboard  │
  │  data/quality/    │    │  localhost:8501        │
  └──────────────────┘    └───────────────────────┘
```

**Medallion architecture** — three layers:
- **Bronze** — raw data exactly as received from the APIs
- **Silver** — cleaned, deduplicated, with correct types
- **Gold** — enriched with technical indicators, ready for analysis

---

## Technical Indicators

| Indicator | Description |
|---|---|
| SMA 20 / 50 | Simple Moving Average |
| EMA 12 / 26 | Exponential Moving Average |
| MACD + Signal + Histogram | Momentum indicator |
| RSI 14 | Relative Strength Index (0-100) |
| Daily Return | Daily % price change |
| Rolling Volatility 30d | 30-day rolling standard deviation |

---

## Quick Start

```bash
# 1. Clone and install
git clone https://github.com/yourusername/financial-data-pipeline.git
cd financial-data-pipeline
pip install -r requirements.txt

# 2. Set your API key (free at https://www.alphavantage.co/support/#api-key)
cp .env.example .env
# Open .env and fill in ALPHA_VANTAGE_API_KEY

# 3. Run the pipeline
python run_pipeline.py

# 4. Open the dashboard
streamlit run dashboard/app.py
# -> http://localhost:8501
```

---

## Usage

```bash
# Full pipeline -- fetch, transform, quality checks
python run_pipeline.py

# Skip fetching, just re-run transform + quality on existing data
python run_pipeline.py --skip-ingestion

# Specific symbols only
python run_pipeline.py --symbols AAPL TSLA MSFT

# Run tests
pytest tests/ -v
```

**Scheduling** -- run daily after market close (18:00 UTC, weekdays):
```bash
# Linux / macOS cron
0 18 * * 1-5  cd /path/to/project && python run_pipeline.py

# Windows Task Scheduler
# Action:  python C:\path\to\project\run_pipeline.py
# Trigger: Weekly, Mon-Fri, 18:00
```

---

## Project Structure

```
financial-data-pipeline/
│
├── run_pipeline.py           ← main entry point, this is what you run
│
├── config/
│   └── settings.py           ← Pydantic settings loaded from .env
│
├── ingestion/
│   ├── alpha_vantage.py      ← Alpha Vantage client (rate limiting + retries)
│   └── yahoo_finance.py      ← Yahoo Finance client
│
├── pipeline/
│   ├── transformation.py     ← Bronze → Silver → Gold (Pandas)
│   └── quality_runner.py     ← quality checks + Great Expectations
│
├── quality/
│   └── ge_suite.py           ← Great Expectations validation suite
│
├── dashboard/
│   └── app.py                ← Streamlit dashboard
│
├── tests/
│   └── test_ingestion.py     ← unit tests (no real API calls)
│
├── .env.example              ← copy to .env and add your API key
├── requirements.txt
├── Dockerfile
└── docker-compose.yml
```

---

## Dashboard

Four tabs:

- **Price & Indicators** -- Candlestick chart with SMA, RSI, MACD, and Volume overlays
- **Performance** -- Total Return, Max Drawdown, Sharpe Ratio, Annualized Volatility, Monthly Returns heatmap
- **Data Quality** -- Great Expectations validation results per layer
- **Pipeline Status** -- Last run time, row counts, storage per layer

---

## Default Symbols

`AAPL  GOOGL  MSFT  AMZN  TSLA  NVDA`

Change them with `--symbols` at runtime, or update `DEFAULT_SYMBOLS` in `run_pipeline.py`.
