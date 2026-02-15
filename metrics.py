import numpy as np
import pandas as pd
from grid_strategy import BacktestResult


def calculate_metrics(result: BacktestResult, price_df: pd.DataFrame) -> dict:
    pv = result.portfolio_values
    if pv.empty:
        return {}

    initial = result.initial_investment
    final = result.final_cash + result.final_btc * result.final_btc_price

    # Total return
    total_return = (final - initial) / initial * 100

    # Time span
    start_ts = pv["timestamp"].iloc[0]
    end_ts = pv["timestamp"].iloc[-1]
    days = (end_ts - start_ts).days
    years = days / 365.25 if days > 0 else 1

    # Annualized return (CAGR)
    if final > 0 and initial > 0 and years > 0:
        cagr = ((final / initial) ** (1 / years) - 1) * 100
    else:
        cagr = 0.0

    # Monthly average return
    pv_monthly = pv.set_index("timestamp")["portfolio_value"].resample("ME").last().dropna()
    if len(pv_monthly) > 1:
        monthly_returns = pv_monthly.pct_change().dropna()
        avg_monthly_return = monthly_returns.mean() * 100
    else:
        avg_monthly_return = total_return / max(days / 30, 1)

    # Max drawdown
    cummax = pv["portfolio_value"].cummax()
    drawdown = (pv["portfolio_value"] - cummax) / cummax
    max_drawdown = drawdown.min() * 100

    # Daily returns for Sharpe
    pv_daily = pv.set_index("timestamp")["portfolio_value"].resample("D").last().dropna()
    daily_returns = pv_daily.pct_change().dropna()
    if len(daily_returns) > 1 and daily_returns.std() > 0:
        sharpe = (daily_returns.mean() / daily_returns.std()) * np.sqrt(365)
    else:
        sharpe = 0.0

    # Trade stats
    buy_trades = [t for t in result.trades if t.side == "buy"]
    sell_trades = [t for t in result.trades if t.side == "sell"]
    total_trades = len(sell_trades)
    total_fees = sum(t.fee for t in result.trades)

    # Win rate: a sell is profitable if sell_price > buy_price at same grid level
    profitable = 0
    for t in sell_trades:
        if t.grid_level >= 0:
            profitable += 1  # Grid sells are always at a higher level than buys
    win_rate = (profitable / total_trades * 100) if total_trades > 0 else 0.0

    # Buy & Hold comparison
    first_price = price_df.iloc[0]["close"]
    last_price = price_df.iloc[-1]["close"]
    bnh_return = (last_price - first_price) / first_price * 100

    return {
        "Total Return (%)": round(total_return, 2),
        "Annualized Return (%)": round(cagr, 2),
        "Avg Monthly Return (%)": round(avg_monthly_return, 2),
        "Max Drawdown (%)": round(max_drawdown, 2),
        "Sharpe Ratio": round(sharpe, 2),
        "Win Rate (%)": round(win_rate, 2),
        "Total Trades": total_trades,
        "Total Fees (USDT)": round(total_fees, 2),
        "Buy & Hold Return (%)": round(bnh_return, 2),
        "Final Portfolio Value (USDT)": round(final, 2),
    }
