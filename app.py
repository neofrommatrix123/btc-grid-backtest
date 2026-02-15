import streamlit as st
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
from datetime import date

from data_fetcher import fetch_ohlcv
from grid_strategy import GridConfig, run_backtest, calculate_grid_levels
from metrics import calculate_metrics

st.set_page_config(page_title="BTC Grid Strategy Backtester", layout="wide")
st.title("Bitcoin Grid Strategy Backtester")

# ── Sidebar: Parameters ──
with st.sidebar:
    st.header("Grid Parameters")

    upper_price = st.number_input("Upper Price (USDT)", value=70000.0, step=1000.0)
    lower_price = st.number_input("Lower Price (USDT)", value=50000.0, step=1000.0)
    num_grids = st.slider("Number of Grids", min_value=2, max_value=100, value=10)
    total_investment = st.number_input("Total Investment (USDT)", value=10000.0, step=1000.0)
    grid_type = st.selectbox("Grid Type", ["arithmetic", "geometric"])
    fee_rate = st.number_input("Fee Rate (%)", value=0.1, step=0.01, format="%.2f")

    st.header("Stop Loss / Take Profit")
    use_sl = st.checkbox("Enable Stop Loss")
    stop_loss = st.number_input("Stop Loss Price", value=0.0, step=1000.0) if use_sl else None
    use_tp = st.checkbox("Enable Take Profit")
    take_profit = st.number_input("Take Profit Price", value=0.0, step=1000.0) if use_tp else None

    st.header("Time Window")
    start_date = st.date_input("Start Date", value=date(2024, 1, 1))
    end_date = st.date_input("End Date", value=date(2024, 12, 31))
    timeframe_options = {
        "1 Day": "1d",
        "1 Hour": "1h",
        "15 Minutes": "15m",
        "5 Minutes": "5m",
    }
    timeframe_label = st.selectbox(
        "Candle Interval (data granularity)",
        list(timeframe_options.keys()),
        index=1,
        help="How often price data is sampled. Smaller intervals = more precise but slower to fetch.",
    )
    timeframe = timeframe_options[timeframe_label]

    run_btn = st.button("Run Backtest", type="primary", use_container_width=True)

# ── Main Area ──
if run_btn:
    if upper_price <= lower_price:
        st.error("Upper price must be greater than lower price.")
        st.stop()

    # Fetch data
    with st.spinner("Fetching BTC/USDT price data..."):
        try:
            df = fetch_ohlcv(
                symbol="BTC/USDT",
                timeframe=timeframe,
                start_date=start_date.strftime("%Y-%m-%d"),
                end_date=end_date.strftime("%Y-%m-%d"),
            )
        except Exception as e:
            st.error(f"Failed to fetch data: {e}")
            st.stop()

    if df.empty:
        st.error("No data returned for the selected period.")
        st.stop()

    config = GridConfig(
        upper_price=upper_price,
        lower_price=lower_price,
        num_grids=num_grids,
        total_investment=total_investment,
        grid_type=grid_type,
        fee_rate=fee_rate / 100,
        stop_loss=stop_loss if use_sl else None,
        take_profit=take_profit if use_tp else None,
    )

    # Run backtest
    with st.spinner("Running backtest..."):
        result = run_backtest(config, df)
        metrics = calculate_metrics(result, df)

    if result.stopped_reason:
        st.warning(f"Strategy stopped early: {result.stopped_reason}")

    # ── Metrics Cards ──
    st.subheader("Performance Summary")
    cols = st.columns(5)
    metric_items = list(metrics.items())
    for i, (key, val) in enumerate(metric_items):
        col = cols[i % 5]
        fmt = f"{val:+.2f}%" if "%" in key else (f"{val:,.2f}" if isinstance(val, float) else str(val))
        col.metric(label=key, value=fmt)

    # ── Strategy Analysis ──
    st.subheader("Strategy Analysis")

    # Compute analysis data
    buy_trades = [t for t in result.trades if t.side == "buy"]
    sell_trades = [t for t in result.trades if t.side == "sell"]
    total_fees = sum(t.fee for t in result.trades)
    grid_spread = result.grid_levels[1] - result.grid_levels[0] if len(result.grid_levels) > 1 else 0
    grid_spread_pct = grid_spread / result.grid_levels[0] * 100 if result.grid_levels[0] > 0 else 0
    final_value = result.final_cash + result.final_btc * result.final_btc_price

    price_min = df["low"].min()
    price_max = df["high"].max()
    price_range = price_max - price_min
    grid_range = upper_price - lower_price
    grid_coverage = min(grid_range / price_range * 100, 100) if price_range > 0 else 0

    # Time price spent inside vs outside grid range
    inside = ((df["close"] >= lower_price) & (df["close"] <= upper_price)).sum()
    total_candles = len(df)
    time_in_range_pct = inside / total_candles * 100 if total_candles > 0 else 0

    # Capital utilization: how much capital was actually used for trades
    total_buy_volume = sum(t.price * t.amount for t in buy_trades)
    capital_turnover = total_buy_volume / total_investment if total_investment > 0 else 0

    # Grid profit per round trip (avg)
    completed_sells = [t for t in sell_trades if t.grid_level >= 0]
    if config.grid_type == "geometric":
        ratio = (upper_price / lower_price) ** (1 / num_grids)
        avg_profit_per_trip = ((ratio - 1) * 100) - (fee_rate * 2)
    else:
        avg_profit_per_trip = (grid_spread_pct) - (fee_rate * 2)

    # Unrealized P&L
    unrealized = result.final_btc * (result.final_btc_price - df.iloc[0]["close"]) if result.final_btc > 0 else 0

    a1, a2 = st.columns(2)

    with a1:
        st.markdown("**Grid Structure**")
        if config.grid_type == "geometric":
            ratio = (upper_price / lower_price) ** (1 / num_grids)
            st.write(f"- Grid spacing: **{(ratio-1)*100:.2f}%** per level (geometric)")
        else:
            st.write(f"- Grid spacing: **${grid_spread:,.2f}** ({grid_spread_pct:.2f}%) per level")
        st.write(f"- Profit per round trip (before fees): **{grid_spread_pct:.2f}%**")
        st.write(f"- Profit per round trip (after fees): **{avg_profit_per_trip:.2f}%**")
        st.write(f"- Capital per grid: **${total_investment / num_grids:,.2f}**")
        if avg_profit_per_trip <= 0:
            st.error(
                f"Grid gap ({grid_spread_pct:.2f}%) is smaller than round-trip fees "
                f"({fee_rate * 2:.2f}%). Every completed trade loses money."
            )

    with a2:
        st.markdown("**Market Coverage**")
        st.write(f"- Price ranged from **${price_min:,.0f}** to **${price_max:,.0f}** (${price_range:,.0f} range)")
        st.write(f"- Grid covers **${grid_range:,.0f}** of that range (**{grid_coverage:.1f}%**)")
        st.write(f"- Price was inside grid range **{time_in_range_pct:.1f}%** of the time")
        if time_in_range_pct < 50:
            st.warning(
                f"Price was outside your grid range {100 - time_in_range_pct:.1f}% of the time. "
                "The strategy can only earn when price oscillates within the grid."
            )

    a3, a4 = st.columns(2)

    with a3:
        st.markdown("**Capital Efficiency**")
        st.write(f"- Total buy volume: **${total_buy_volume:,.2f}**")
        st.write(f"- Capital turnover: **{capital_turnover:.2f}x**")
        st.write(f"- Total fees paid: **${total_fees:,.2f}** ({total_fees / total_investment * 100:.2f}% of capital)")
        st.write(f"- Completed round trips: **{len(completed_sells)}**")
        realized_grid_profit = sum(
            t.price * t.amount for t in completed_sells
        ) - sum(
            t.price * t.amount for t in buy_trades if t.grid_level >= 0
        )
        st.write(f"- Realized grid profit: **${realized_grid_profit:,.2f}**")

    with a4:
        st.markdown("**Position at End**")
        st.write(f"- Cash: **${result.final_cash:,.2f}**")
        st.write(f"- BTC held: **{result.final_btc:.6f}** (${result.final_btc * result.final_btc_price:,.2f})")
        st.write(f"- Unrealized P&L: **${unrealized:,.2f}**")
        btc_pct = (result.final_btc * result.final_btc_price) / final_value * 100 if final_value > 0 else 0
        st.write(f"- Portfolio allocation: **{btc_pct:.1f}%** BTC / **{100 - btc_pct:.1f}%** Cash")

    # Summary explanation
    st.markdown("---")
    st.markdown("**Why this performance?**")
    explanations = []

    total_return = metrics.get("Total Return (%)", 0)
    bnh = metrics.get("Buy & Hold Return (%)", 0)

    if total_return > bnh:
        explanations.append(
            f"The grid strategy **outperformed** buy & hold by "
            f"**{total_return - bnh:+.2f}%**. Grid trading profits from volatility "
            f"within the range — the more the price oscillates, the more round trips complete."
        )
    else:
        explanations.append(
            f"The grid strategy **underperformed** buy & hold by "
            f"**{total_return - bnh:.2f}%**. In trending markets, grid strategies "
            f"sell positions too early on the way up, missing further upside."
        )

    if time_in_range_pct < 70:
        explanations.append(
            f"Price was outside the grid range **{100 - time_in_range_pct:.0f}%** of the time. "
            f"Consider widening the grid range to capture more price action."
        )

    if avg_profit_per_trip < 0.5 and avg_profit_per_trip > 0:
        explanations.append(
            f"The profit per round trip is thin (**{avg_profit_per_trip:.2f}%**). "
            f"Fewer grids (wider spacing) would increase profit per trade but reduce frequency."
        )

    if num_grids > 30 and len(completed_sells) < num_grids:
        explanations.append(
            f"With {num_grids} grids, capital is spread thin "
            f"(${total_investment / num_grids:,.2f} per grid). "
            f"Only {len(completed_sells)} round trips completed."
        )

    if total_fees > abs(realized_grid_profit) * 0.3 and total_fees > 0:
        explanations.append(
            f"Fees consumed **${total_fees:,.2f}** — that's "
            f"**{total_fees / max(abs(realized_grid_profit), 1) * 100:.0f}%** of your grid profit. "
            f"Consider fewer grids or a lower fee exchange."
        )

    for exp in explanations:
        st.write(f"- {exp}")

    # ── Equity Curve ──
    st.subheader("Equity Curve")
    pv = result.portfolio_values
    if not pv.empty:
        fig_eq = go.Figure()
        fig_eq.add_trace(go.Scatter(
            x=pv["timestamp"], y=pv["portfolio_value"],
            mode="lines", name="Portfolio Value",
            line=dict(color="#2196F3", width=2),
        ))
        fig_eq.update_layout(
            yaxis_title="USDT", xaxis_title="Date",
            height=400, template="plotly_dark",
        )
        st.plotly_chart(fig_eq, use_container_width=True)

    # ── Price Chart with Grid Levels ──
    st.subheader("Price & Grid Levels")
    fig_price = go.Figure()
    fig_price.add_trace(go.Scatter(
        x=df["timestamp"], y=df["close"],
        mode="lines", name="BTC Price",
        line=dict(color="#FF9800", width=1.5),
    ))
    for lvl in result.grid_levels:
        fig_price.add_hline(
            y=lvl, line_dash="dot",
            line_color="rgba(100,200,100,0.4)",
            annotation_text=f"${lvl:,.0f}",
        )
    fig_price.update_layout(
        yaxis_title="USDT", xaxis_title="Date",
        height=500, template="plotly_dark",
    )
    st.plotly_chart(fig_price, use_container_width=True)

    # ── Drawdown Chart ──
    st.subheader("Drawdown")
    if not pv.empty:
        cummax = pv["portfolio_value"].cummax()
        dd = (pv["portfolio_value"] - cummax) / cummax * 100
        fig_dd = go.Figure()
        fig_dd.add_trace(go.Scatter(
            x=pv["timestamp"], y=dd,
            mode="lines", name="Drawdown",
            fill="tozeroy",
            line=dict(color="#F44336", width=1),
        ))
        fig_dd.update_layout(
            yaxis_title="Drawdown (%)", xaxis_title="Date",
            height=300, template="plotly_dark",
        )
        st.plotly_chart(fig_dd, use_container_width=True)

    # ── Buy & Hold Comparison ──
    st.subheader("Grid Strategy vs Buy & Hold")
    if not pv.empty:
        first_price = df.iloc[0]["close"]
        bnh_values = (df["close"] / first_price) * total_investment
        fig_cmp = go.Figure()
        fig_cmp.add_trace(go.Scatter(
            x=pv["timestamp"], y=pv["portfolio_value"],
            mode="lines", name="Grid Strategy",
            line=dict(color="#2196F3", width=2),
        ))
        fig_cmp.add_trace(go.Scatter(
            x=df["timestamp"], y=bnh_values,
            mode="lines", name="Buy & Hold",
            line=dict(color="#FF9800", width=2, dash="dash"),
        ))
        fig_cmp.update_layout(
            yaxis_title="USDT", xaxis_title="Date",
            height=400, template="plotly_dark",
        )
        st.plotly_chart(fig_cmp, use_container_width=True)

    # ── Trade Log ──
    with st.expander("Trade Log (click to expand)"):
        if result.trades:
            trade_data = [{
                "Time": t.timestamp,
                "Side": t.side.upper(),
                "Price": f"${t.price:,.2f}",
                "Amount (BTC)": f"{t.amount:.6f}",
                "Fee (USDT)": f"${t.fee:.2f}",
                "Grid Level": t.grid_level,
            } for t in result.trades]
            st.dataframe(pd.DataFrame(trade_data), use_container_width=True)
        else:
            st.write("No trades executed.")
else:
    st.info("Configure parameters in the sidebar and click **Run Backtest** to start.")
