import os
import time
import ccxt
import pandas as pd
from datetime import datetime, timedelta


DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")


def _cache_path(symbol: str, timeframe: str, start: str, end: str) -> str:
    os.makedirs(DATA_DIR, exist_ok=True)
    safe = symbol.replace("/", "_")
    return os.path.join(DATA_DIR, f"{safe}_{timeframe}_{start}_{end}.csv")


def fetch_ohlcv(
    symbol: str = "BTC/USDT",
    timeframe: str = "1h",
    start_date: str = "2024-01-01",
    end_date: str = "2024-12-31",
) -> pd.DataFrame:
    cache_file = _cache_path(symbol, timeframe, start_date, end_date)
    if os.path.exists(cache_file):
        df = pd.read_csv(cache_file, parse_dates=["timestamp"])
        return df

    # Exchanges ordered by reliability of `since` parameter support
    exchanges = [
        ("okx", ccxt.okx, "BTC/USDT"),
        ("bitfinex", ccxt.bitfinex, "BTC/USDT"),
        ("kraken", ccxt.kraken, "BTC/USD"),
    ]

    since = int(datetime.strptime(start_date, "%Y-%m-%d").timestamp() * 1000)
    end_ts = int(
        (datetime.strptime(end_date, "%Y-%m-%d") + timedelta(days=1)).timestamp() * 1000
    )

    all_candles = []
    exchange = None
    pair = symbol

    for name, ExchangeClass, default_pair in exchanges:
        try:
            exchange = ExchangeClass({"enableRateLimit": True})
            pair = default_pair
            test = exchange.fetch_ohlcv(pair, timeframe, since=since, limit=3)
            if test and test[0][0] <= since + 86400000:
                # Verify exchange actually respected our `since` (within 1 day)
                break
        except Exception:
            exchange = None
            continue

    if exchange is None:
        raise RuntimeError(
            "Could not connect to any supported exchange. "
            "Please check your internet connection."
        )

    cursor = since
    while cursor < end_ts:
        candles = exchange.fetch_ohlcv(pair, timeframe, since=cursor, limit=500)
        if not candles:
            break
        # Deduplicate — only add candles we haven't seen
        new_candles = [c for c in candles if c[0] >= cursor]
        if not new_candles:
            break
        all_candles.extend(new_candles)
        cursor = new_candles[-1][0] + 1
        time.sleep(exchange.rateLimit / 1000)

    if not all_candles:
        return pd.DataFrame(columns=["timestamp", "open", "high", "low", "close", "volume"])

    df = pd.DataFrame(all_candles, columns=["timestamp", "open", "high", "low", "close", "volume"])
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms")
    df = df[df["timestamp"] < datetime.strptime(end_date, "%Y-%m-%d") + timedelta(days=1)]
    df = df.drop_duplicates(subset=["timestamp"]).reset_index(drop=True)

    df.to_csv(cache_file, index=False)
    return df
