import sys
import os
import json
from pathlib import Path
from datetime import datetime

# Make sure the project root is on the path when running via `streamlit run dashboard/app.py`
sys.path.insert(0, str(Path(__file__).parent.parent))

import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go
import plotly.express as px
from plotly.subplots import make_subplots

from config.settings import settings

# ------------------------------------------------------------------
# Page Config
# ------------------------------------------------------------------
st.set_page_config(page_title="Market Data Pipeline", layout="wide")

# ------------------------------------------------------------------
# Data Loading
# ------------------------------------------------------------------
@st.cache_data(ttl=300)
def load_manifest() -> dict:
    manifest_path = settings.DATA_PATH / "gold" / "manifest.json"
    if manifest_path.exists():
        try:
            with open(manifest_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}


@st.cache_data(ttl=300)
def load_gold_data(selected_symbols: list) -> pd.DataFrame:
    gold_dir = settings.DATA_PATH / "gold"
    if not gold_dir.exists():
        st.warning("Gold layer not found. Run the pipeline first: `python run_pipeline.py`")
        return pd.DataFrame()

    all_files = list(gold_dir.glob("symbol=*/*.parquet"))
    if not all_files:
        st.warning("No data in the Gold layer yet. Run: `python run_pipeline.py`")
        return pd.DataFrame()

    all_dfs = []
    for f in all_files:
        symbol_part = f.parent.name
        if "symbol=" not in symbol_part:
            continue
        symbol = symbol_part.split("=")[1]
        if selected_symbols and symbol not in selected_symbols:
            continue
        try:
            temp_df = pd.read_parquet(f)
            temp_df["symbol"] = symbol
            all_dfs.append(temp_df)
        except Exception as e:
            st.error(f"Could not load {f.name}: {e}")

    if not all_dfs:
        return pd.DataFrame()

    df = pd.concat(all_dfs, ignore_index=True)
    df.columns = [c.lower().replace(" ", "_") for c in df.columns]

    if "date" in df.columns:
        df["date"] = pd.to_datetime(df["date"]).dt.tz_localize(None)

    return df


@st.cache_data(ttl=300)
def load_latest_ge_results() -> list:
    quality_dir = settings.DATA_PATH / "quality"
    if not quality_dir.exists():
        return []

    files = list(quality_dir.glob("ge_results_*.json"))
    if not files:
        return []

    results = []
    for layer in ["silver", "gold"]:
        layer_files = [f for f in files if f"_{layer}_" in f.name]
        if layer_files:
            latest = max(layer_files, key=os.path.getctime)
            with open(latest, "r") as f:
                res = json.load(f)
                res["layer"] = layer
                res["file_time"] = datetime.fromtimestamp(
                    os.path.getctime(latest)
                ).strftime("%Y-%m-%d %H:%M")
                results.append(res)
    return results


def get_layer_size_mb(layer: str) -> float:
    path = settings.DATA_PATH / layer
    if not path.exists():
        return 0.0
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file()) / (1024 * 1024)


# ------------------------------------------------------------------
# Sidebar
# ------------------------------------------------------------------
st.sidebar.title("Settings")

manifest = load_manifest()
default_symbols = ["AAPL", "GOOGL", "MSFT", "AMZN", "TSLA", "NVDA"]
available_symbols = manifest.get("symbols_included", default_symbols)

if st.sidebar.button("Refresh Data"):
    st.cache_data.clear()
    st.rerun()

selected_symbols = st.sidebar.multiselect(
    "Symbols",
    options=available_symbols,
    default=available_symbols[:1] if available_symbols else default_symbols[:1],
)

date_range = st.sidebar.date_input(
    "Date Range",
    value=(pd.to_datetime("2023-01-01"), pd.to_datetime("today")),
)

st.sidebar.markdown("### Indicators")
show_sma20 = st.sidebar.checkbox("SMA 20", value=True)
show_sma50 = st.sidebar.checkbox("SMA 50", value=True)
show_rsi = st.sidebar.checkbox("RSI 14", value=True)
show_macd = st.sidebar.checkbox("MACD", value=True)
show_volume = st.sidebar.checkbox("Volume", value=False)


# ------------------------------------------------------------------
# Load & Filter Data
# ------------------------------------------------------------------
df = load_gold_data(tuple(selected_symbols))

if df.empty:
    st.warning("No data found. Please run: `python run_pipeline.py`")
    st.stop()

if len(date_range) != 2:
    st.stop()

start_date, end_date = date_range
if start_date > end_date:
    st.error("Start date must be before end date.")
    st.stop()

df_filtered = df[
    (df["symbol"].isin(selected_symbols)) &
    (df["date"] >= pd.to_datetime(start_date)) &
    (df["date"] <= pd.to_datetime(end_date))
].copy()


# ------------------------------------------------------------------
# Tabs
# ------------------------------------------------------------------
tab1, tab2, tab3, tab4 = st.tabs(["Price & Indicators", "Performance", "Data Quality", "Pipeline Status"])


# ------------------------------------------------------------------
# TAB 1: Price & Indicators
# ------------------------------------------------------------------
with tab1:
    if not selected_symbols:
        st.info("Select at least one symbol from the sidebar.")
    else:
        for symbol in selected_symbols:
            st.markdown(f"### {symbol}")
            symbol_df = df_filtered[df_filtered["symbol"] == symbol].sort_values("date")

            row_count = 1
            if show_rsi:    row_count += 1
            if show_macd:   row_count += 1
            if show_volume: row_count += 1

            if row_count == 1:
                row_heights = [1.0]
            else:
                subplot_height = 0.5 / (row_count - 1)
                row_heights = [0.5] + [subplot_height] * (row_count - 1)

            fig = make_subplots(
                rows=row_count, cols=1,
                shared_xaxes=True,
                vertical_spacing=0.03,
                row_heights=row_heights,
            )

            fig.add_trace(go.Candlestick(
                x=symbol_df["date"],
                open=symbol_df["open"],
                high=symbol_df["high"],
                low=symbol_df["low"],
                close=symbol_df["close"],
                name="Price",
            ), row=1, col=1)

            if show_sma20 and "sma_20" in symbol_df.columns:
                fig.add_trace(go.Scatter(
                    x=symbol_df["date"], y=symbol_df["sma_20"],
                    mode="lines", name="SMA 20", line=dict(color="orange"),
                ), row=1, col=1)
            elif show_sma20:
                st.warning(f"SMA 20 not yet available for {symbol} (needs more historical data).")

            if show_sma50 and "sma_50" in symbol_df.columns:
                fig.add_trace(go.Scatter(
                    x=symbol_df["date"], y=symbol_df["sma_50"],
                    mode="lines", name="SMA 50", line=dict(color="blue"),
                ), row=1, col=1)
            elif show_sma50:
                st.warning(f"SMA 50 not yet available for {symbol} (needs more historical data).")

            current_row = 2

            if show_volume and "volume" in symbol_df.columns:
                bar_colors = [
                    "green" if symbol_df["close"].iloc[i] >= symbol_df["open"].iloc[i] else "red"
                    for i in range(len(symbol_df))
                ]
                fig.add_trace(go.Bar(
                    x=symbol_df["date"], y=symbol_df["volume"],
                    name="Volume", marker_color=bar_colors,
                ), row=current_row, col=1)
                current_row += 1

            if show_rsi and "rsi_14" in symbol_df.columns:
                fig.add_trace(go.Scatter(
                    x=symbol_df["date"], y=symbol_df["rsi_14"],
                    name="RSI 14", line=dict(color="purple"),
                ), row=current_row, col=1)
                fig.add_hline(y=70, line_dash="dash", line_color="red",   row=current_row, col=1)
                fig.add_hline(y=30, line_dash="dash", line_color="green", row=current_row, col=1)
                current_row += 1
            elif show_rsi:
                st.warning(f"RSI not available for {symbol}.")

            if show_macd and "macd" in symbol_df.columns:
                macd_signal = symbol_df.get("macd_signal", symbol_df["macd"].ewm(span=9, adjust=False).mean())
                macd_hist   = symbol_df.get("macd_hist",   symbol_df["macd"] - macd_signal)

                fig.add_trace(go.Scatter(
                    x=symbol_df["date"], y=symbol_df["macd"],
                    name="MACD", line=dict(color="blue"),
                ), row=current_row, col=1)
                fig.add_trace(go.Scatter(
                    x=symbol_df["date"], y=macd_signal,
                    name="Signal", line=dict(color="orange"),
                ), row=current_row, col=1)
                fig.add_trace(go.Bar(
                    x=symbol_df["date"], y=macd_hist,
                    name="Histogram", marker_color="gray",
                ), row=current_row, col=1)
                current_row += 1
            elif show_macd:
                st.warning(f"MACD not available for {symbol}.")

            fig.update_layout(
                height=800,
                xaxis_rangeslider_visible=False,
                title_text=f"{symbol}",
            )
            st.plotly_chart(fig, width="stretch")


# ------------------------------------------------------------------
# TAB 2: Performance
# ------------------------------------------------------------------
with tab2:
    if selected_symbols:
        for symbol in selected_symbols:
            sym_df = df_filtered[df_filtered["symbol"] == symbol].copy()
            if sym_df.empty:
                continue

            ret = sym_df["daily_return"].fillna(0) / 100
            total_return = (
                (sym_df["close"].iloc[-1] - sym_df["close"].iloc[0]) / sym_df["close"].iloc[0]
            ) * 100

            cumulative = (1 + ret).cumprod()
            peak = cumulative.cummax()
            max_dd = ((cumulative - peak) / peak).min() * 100
            ann_vol = ret.std() * np.sqrt(252) * 100
            sharpe = (ret.mean() / ret.std() * np.sqrt(252)) if ret.std() != 0 else 0

            st.markdown(f"#### {symbol} — Key Metrics")
            cols = st.columns(4)
            cols[0].metric("Total Return",      f"{total_return:.2f}%")
            cols[1].metric("Max Drawdown",      f"{max_dd:.2f}%")
            cols[2].metric("Sharpe Ratio",      f"{sharpe:.2f}")
            cols[3].metric("Annualized Vol",    f"{ann_vol:.2f}%")

        st.markdown("---")

        fig_cum = go.Figure()
        for symbol in selected_symbols:
            sym_df = df_filtered[df_filtered["symbol"] == symbol].sort_values("date")
            if not sym_df.empty:
                normalized = (sym_df["close"] / sym_df["close"].iloc[0]) * 100
                fig_cum.add_trace(go.Scatter(
                    x=sym_df["date"], y=normalized, mode="lines", name=symbol,
                ))
        fig_cum.update_layout(
            title="Cumulative Returns (normalized to 100)",
            yaxis_title="Index Value",
        )
        st.plotly_chart(fig_cum, width="stretch")

        st.markdown("---")

        all_hm = pd.DataFrame()
        for symbol in selected_symbols:
            sym_df = df_filtered[df_filtered["symbol"] == symbol].copy()
            sym_df["Year"]  = sym_df["date"].dt.year
            sym_df["Month"] = sym_df["date"].dt.month
            monthly = sym_df.groupby(["Year", "Month"]).agg(
                first_close=("close", "first"), last_close=("close", "last")
            )
            monthly["Return"] = (
                (monthly["last_close"] - monthly["first_close"]) / monthly["first_close"] * 100
            )
            monthly = monthly.reset_index()
            monthly["Symbol"] = symbol
            all_hm = pd.concat([all_hm, monthly])

        if not all_hm.empty:
            all_hm["DateLabel"] = (
                all_hm["Year"].astype(str) + "-" + all_hm["Month"].astype(str).str.zfill(2)
            )
            pivot_hm = all_hm.pivot_table(index="Symbol", columns="DateLabel", values="Return")
            fig_hm = px.imshow(
                pivot_hm,
                text_auto=".1f",
                color_continuous_scale="RdYlGn",
                title="Monthly Returns (%) Heatmap",
            )
            st.plotly_chart(fig_hm, width="stretch")


# ------------------------------------------------------------------
# TAB 3: Data Quality
# ------------------------------------------------------------------
with tab3:
    st.markdown("### Validation Results (Great Expectations)")
    ge_results = load_latest_ge_results()

    if not ge_results:
        st.info("No validation results yet. Run the pipeline to generate them.")
    else:
        for res in ge_results:
            st.markdown(f"#### {res['layer'].upper()} Layer")
            st.markdown(f"**Overall:** {'✅ Passed' if res['passed'] else '❌ Failed'}")
            st.caption(f"Last run: {res['file_time']}")

            res_list = []
            for item in res.get("results", []):
                res_list.append({
                    "Check": item.get("expectation", "Unknown"),
                    "Parameters": str(item.get("kwargs", {})),
                    "Status": "PASS" if item.get("success") else "FAIL",
                    "Error": item.get("exception", False),
                })

            res_df = pd.DataFrame(res_list)

            def color_status(val):
                return f"color: {'green' if val == 'PASS' else 'red'}"

            st.dataframe(res_df.style.map(color_status, subset=["Status"]), width="stretch")
            st.markdown("---")


# ------------------------------------------------------------------
# TAB 4: Pipeline Status
# ------------------------------------------------------------------
with tab4:
    st.markdown("### Pipeline Status")

    if not manifest:
        st.info("No pipeline manifest found — the pipeline hasn't run yet.")
    else:
        last_updated = pd.to_datetime(manifest.get("last_updated"))
        hours_ago = (pd.to_datetime(datetime.now()) - last_updated).total_seconds() / 3600

        health_icon = "🟢" if hours_ago < 24 else "🔴"
        st.markdown(f"**Status:** {health_icon} Last updated {hours_ago:.1f} hours ago")

        col1, col2, col3 = st.columns(3)
        col1.metric("Tracked Symbols",  len(manifest.get("symbols_included", [])))
        col2.metric("Total Rows",        manifest.get("total_rows", 0))
        col3.metric("Format",            manifest.get("gold_format", "—"))

        st.markdown("---")
        st.markdown("### Storage Usage")
        v1, v2, v3 = st.columns(3)
        v1.metric("Raw Data (Bronze)",              f"{get_layer_size_mb('bronze'):.2f} MB")
        v2.metric("Cleaned Data (Silver)",          f"{get_layer_size_mb('silver'):.2f} MB")
        v3.metric("Enriched Data with Indicators (Gold)", f"{get_layer_size_mb('gold'):.2f} MB")
