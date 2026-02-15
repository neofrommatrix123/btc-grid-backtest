import pandas as pd
import numpy as np
from dataclasses import dataclass
from typing import Optional


@dataclass
class GridConfig:
    upper_price: float
    lower_price: float
    num_grids: int = 10
    total_investment: float = 10000.0
    grid_type: str = "arithmetic"  # "arithmetic" or "geometric"
    fee_rate: float = 0.001  # 0.1%
    stop_loss: Optional[float] = None
    take_profit: Optional[float] = None


@dataclass
class Trade:
    timestamp: pd.Timestamp
    side: str  # "buy" or "sell"
    price: float
    amount: float  # BTC quantity
    fee: float
    grid_level: int


@dataclass
class BacktestResult:
    trades: list
    portfolio_values: pd.DataFrame
    grid_levels: list
    final_cash: float
    final_btc: float
    final_btc_price: float
    initial_investment: float
    stopped_reason: Optional[str] = None


def calculate_grid_levels(config: GridConfig) -> list[float]:
    if config.grid_type == "geometric":
        ratio = (config.upper_price / config.lower_price) ** (1 / config.num_grids)
        levels = [config.lower_price * (ratio ** i) for i in range(config.num_grids + 1)]
    else:
        step = (config.upper_price - config.lower_price) / config.num_grids
        levels = [config.lower_price + step * i for i in range(config.num_grids + 1)]
    return levels


def _find_grid_index(price: float, levels: list[float]) -> int:
    """Return the index of the grid band the price is in.
    If price is at or below levels[0], return -1 (below grid).
    If price is at or above levels[-1], return len(levels)-1 (above grid).
    Otherwise return i such that levels[i] <= price < levels[i+1].
    """
    if price <= levels[0]:
        return -1
    if price >= levels[-1]:
        return len(levels) - 1
    for i in range(len(levels) - 1):
        if levels[i] <= price < levels[i + 1]:
            return i
    return len(levels) - 2


def run_backtest(config: GridConfig, df: pd.DataFrame) -> BacktestResult:
    levels = calculate_grid_levels(config)
    num_grids = len(levels) - 1  # number of grid intervals

    capital_per_grid = config.total_investment / num_grids

    cash = config.total_investment
    btc = 0.0
    trades = []
    portfolio_records = []

    # grid_holdings[i] = BTC amount bought at level[i], to be sold at level[i+1]
    grid_holdings = [0.0] * (num_grids + 1)

    stopped_reason = None
    first_price = df.iloc[0]["close"]

    # Initial setup: buy at all grid levels below the starting price.
    # At entry, for each grid band i, if buy level (levels[i]) < entry price,
    # we assume the position is filled with sell target at levels[i+1].
    for i in range(num_grids):
        if levels[i] < first_price:
            buy_price = levels[i]
            fee = capital_per_grid * config.fee_rate
            net_capital = capital_per_grid - fee
            btc_amount = net_capital / buy_price
            if cash >= capital_per_grid:
                cash -= capital_per_grid
                btc += btc_amount
                grid_holdings[i] = btc_amount
                trades.append(Trade(
                    timestamp=df.iloc[0]["timestamp"],
                    side="buy", price=buy_price,
                    amount=btc_amount, fee=fee, grid_level=i,
                ))

    # Track which grid band the price was in at end of last candle
    prev_close = first_price

    for idx in range(1, len(df)):
        row = df.iloc[idx]
        ts = row["timestamp"]
        candle_low = row["low"]
        candle_high = row["high"]
        candle_close = row["close"]

        # Check stop loss
        if config.stop_loss is not None and candle_low <= config.stop_loss:
            if btc > 0:
                fee = btc * config.stop_loss * config.fee_rate
                cash += btc * config.stop_loss - fee
                trades.append(Trade(ts, "sell", config.stop_loss, btc, fee, -1))
                btc = 0.0
                grid_holdings = [0.0] * (num_grids + 1)
            stopped_reason = "stop_loss"
            portfolio_records.append({
                "timestamp": ts, "portfolio_value": cash,
                "cash": cash, "btc_value": 0.0,
            })
            break

        # Check take profit
        if config.take_profit is not None and candle_high >= config.take_profit:
            if btc > 0:
                fee = btc * config.take_profit * config.fee_rate
                cash += btc * config.take_profit - fee
                trades.append(Trade(ts, "sell", config.take_profit, btc, fee, -1))
                btc = 0.0
                grid_holdings = [0.0] * (num_grids + 1)
            stopped_reason = "take_profit"
            portfolio_records.append({
                "timestamp": ts, "portfolio_value": cash,
                "cash": cash, "btc_value": 0.0,
            })
            break

        # Determine which grid levels were crossed in this candle.
        # We use the candle's low and high to detect crossings.
        # A level is "crossed down" if prev_close was above it and candle_low went below it.
        # A level is "crossed up" if prev_close was below it and candle_high went above it.
        #
        # Process sells first (price going up), then buys (price going down),
        # to avoid buying and selling at the same level in one candle
        # when the candle range is very wide.

        # SELLS: price rose through grid levels (sell at level[i+1] for holdings at level[i])
        for i in range(num_grids):
            sell_level = levels[i + 1]
            if grid_holdings[i] > 0.0 and candle_high >= sell_level and prev_close < sell_level:
                btc_amount = grid_holdings[i]
                revenue = btc_amount * sell_level
                fee = revenue * config.fee_rate
                cash += revenue - fee
                btc -= btc_amount
                grid_holdings[i] = 0.0
                trades.append(Trade(ts, "sell", sell_level, btc_amount, fee, i))

        # BUYS: price dropped through grid levels (buy at level[i])
        for i in range(num_grids - 1, -1, -1):
            buy_level = levels[i]
            trigger_level = levels[i + 1]  # price must cross down through the upper boundary
            if grid_holdings[i] == 0.0 and candle_low <= buy_level and prev_close >= trigger_level:
                fee = capital_per_grid * config.fee_rate
                net_capital = capital_per_grid - fee
                btc_amount = net_capital / buy_level
                if cash >= capital_per_grid:
                    cash -= capital_per_grid
                    btc += btc_amount
                    grid_holdings[i] = btc_amount
                    trades.append(Trade(ts, "buy", buy_level, btc_amount, fee, i))

        prev_close = candle_close
        btc_value = btc * candle_close
        portfolio_records.append({
            "timestamp": ts,
            "portfolio_value": cash + btc_value,
            "cash": cash,
            "btc_value": btc_value,
        })

    portfolio_df = pd.DataFrame(portfolio_records)

    return BacktestResult(
        trades=trades,
        portfolio_values=portfolio_df,
        grid_levels=levels,
        final_cash=cash,
        final_btc=btc,
        final_btc_price=df.iloc[-1]["close"] if not stopped_reason else (
            config.stop_loss if stopped_reason == "stop_loss" else config.take_profit
        ),
        initial_investment=config.total_investment,
        stopped_reason=stopped_reason,
    )
