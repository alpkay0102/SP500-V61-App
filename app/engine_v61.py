
"""
Extracted V6.1 daily paper engine.
Only daily OHLC data, no broker integration, no live orders.
This module is deliberately callable once per explicit API request.
"""

import json
import os
import time
from pathlib import Path
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import yfinance as yf


INITIAL_CAPITAL = 10_000.0
PAPER_ALLOCATION = 0.10
MAX_POSITIONS = 5
FEE_RATE = 0.001
SLIPPAGE = 0.0005
DOWNLOAD_PERIOD = "5y"
BATCH_SIZE = 40

EMA_FAST, EMA_SLOW = 20, 50
RSI_PERIOD, ATR_PERIOD = 14, 14
RSI_MIN, RSI_MAX = 50, 70
STOP_ATR, TARGET_ATR = 2.0, 4.0


DATA_DIR = Path(
    os.getenv(
        "DATA_DIR",
        str(Path(__file__).resolve().parent.parent / "data")
    )
)

STATE_PATH = DATA_DIR / "v6_1_state.json"
DATA_DIR.mkdir(parents=True, exist_ok=True)


def _safe_float(value, default=np.nan):
    try:
        v = float(value)
        return v if np.isfinite(v) else default
    except Exception:
        return default


def _default_state():
    return {
        "state_version": 1,
        "initial_capital": INITIAL_CAPITAL,
        "cash": INITIAL_CAPITAL,
        "positions": {},
        "trades": [],
        "equity_log": [],
        "last_date": None,
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "updated_utc": datetime.now(timezone.utc).isoformat()
    }


def load_state():
    if not STATE_PATH.exists():
        return _default_state()

    with STATE_PATH.open("r", encoding="utf-8") as f:
        state = json.load(f)

    if state.get("state_version") != 1:
        raise RuntimeError("Unsupported V6.1 state version")

    if abs(
        float(state.get("initial_capital", -1)) - INITIAL_CAPITAL
    ) > 1e-8:
        raise RuntimeError(
            "Initial capital does not match saved V6.1 state"
        )

    for key in ("cash", "positions", "trades", "equity_log", "last_date"):
        if key not in state:
            raise RuntimeError(f"V6.1 state missing key: {key}")

    return state


def save_state(state):
    state["updated_utc"] = datetime.now(timezone.utc).isoformat()

    tmp = STATE_PATH.with_suffix(".tmp")

    with tmp.open("w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())

    os.replace(tmp, STATE_PATH)


def get_symbols():
    try:
        tables = pd.read_html(
            "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"
        )
        symbols = next(
            t for t in tables if "Symbol" in t.columns
        )["Symbol"].tolist()

    except Exception:
        fallback = (
            "https://raw.githubusercontent.com/datasets/"
            "s-and-p-500-companies/master/data/constituents.csv"
        )
        symbols = pd.read_csv(fallback)["Symbol"].tolist()

    return sorted(
        set(
            str(s).strip().replace(".", "-")
            for s in symbols
            if str(s).strip()
        )
    )


def clean_frame(raw, ticker):
    if raw is None or raw.empty:
        return None

    if isinstance(raw.columns, pd.MultiIndex):
        frame = None

        for level in range(raw.columns.nlevels):
            if ticker in raw.columns.get_level_values(level):
                frame = raw.xs(ticker, axis=1, level=level)
                break

        if frame is None:
            return None

    else:
        frame = raw.copy()

    frame.columns = [str(c).title() for c in frame.columns]

    required = ["Open", "High", "Low", "Close"]

    if not all(c in frame.columns for c in required):
        return None

    frame = frame[required].copy()

    for col in required:
        frame[col] = pd.to_numeric(
            frame[col], errors="coerce"
        )

    frame = frame.dropna()
    frame = frame[
        ~frame.index.duplicated(keep="last")
    ].sort_index()

    idx = pd.to_datetime(frame.index)

    try:
        if idx.tz is not None:
            idx = idx.tz_localize(None)
    except Exception:
        pass

    frame.index = idx

    return frame if len(frame) > 100 else None


def add_indicators(df):
    x = df.copy()

    x["EMA20"] = x["Close"].ewm(
        span=EMA_FAST, adjust=False
    ).mean()

    x["EMA50"] = x["Close"].ewm(
        span=EMA_SLOW, adjust=False
    ).mean()

    delta = x["Close"].diff()

    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)

    avg_gain = gain.ewm(
        alpha=1 / RSI_PERIOD,
        adjust=False,
        min_periods=RSI_PERIOD
    ).mean()

    avg_loss = loss.ewm(
        alpha=1 / RSI_PERIOD,
        adjust=False,
        min_periods=RSI_PERIOD
    ).mean()

    rs = avg_gain / avg_loss.replace(0, np.nan)

    x["RSI"] = 100 - 100 / (1 + rs)

    x.loc[
        (avg_loss == 0) & (avg_gain > 0),
        "RSI"
    ] = 100

    prev_close = x["Close"].shift(1)

    tr = pd.concat(
        [
            x["High"] - x["Low"],
            (x["High"] - prev_close).abs(),
            (x["Low"] - prev_close).abs()
        ],
        axis=1
    ).max(axis=1)

    x["ATR"] = tr.ewm(
        alpha=1 / ATR_PERIOD,
        adjust=False,
        min_periods=ATR_PERIOD
    ).mean()

    x["SIGNAL"] = (
        (x["EMA20"] > x["EMA50"])
        & (x["Close"] > x["EMA20"])
        & (x["RSI"] >= RSI_MIN)
        & (x["RSI"] <= RSI_MAX)
        & (x["ATR"] > 0)
    )

    # Previous session signal
    x["PREV_SIGNAL"] = (
        x["SIGNAL"]
        .shift(1)
        .astype("boolean")
        .fillna(False)
        .astype(bool)
    )

    x["PREV_ATR"] = x["ATR"].shift(1)

    x["PREV_STRENGTH"] = (
        x["EMA20"] / x["EMA50"] - 1
    ).shift(1)

    return x


def download_market():
    symbols = get_symbols()

    prepared = {}
    failed = []

    for start in range(0, len(symbols), BATCH_SIZE):
        batch = symbols[start:start + BATCH_SIZE]

        raw = yf.download(
            batch,
            period=DOWNLOAD_PERIOD,
            interval="1d",
            auto_adjust=True,
            group_by="ticker",
            progress=False,
            threads=False
        )

        for ticker in batch:
            frame = clean_frame(raw, ticker)

            if frame is not None:
                try:
                    x = add_indicators(frame)

                    if x["PREV_ATR"].notna().sum() > 50:
                        prepared[ticker] = x
                    else:
                        failed.append(ticker)

                except Exception:
                    failed.append(ticker)

            else:
                failed.append(ticker)

        time.sleep(0.15)

    spy_raw = yf.download(
        "SPY",
        period=DOWNLOAD_PERIOD,
        interval="1d",
        auto_adjust=True,
        progress=False,
        threads=False
    )

    spy = clean_frame(spy_raw, "SPY")

    if spy is None or len(spy) < 250:
        raise RuntimeError("Insufficient SPY data")

    if len(prepared) < 100:
        raise RuntimeError(
            f"Too few prepared symbols: {len(prepared)}"
        )

    return prepared, spy, len(symbols), len(failed)


def _row(prepared, ticker, date):
    df = prepared.get(ticker)

    if df is None or date not in df.index:
        return None

    row = df.loc[date]

    return row.iloc[-1] if isinstance(row, pd.DataFrame) else row


def _valid_ohl(row):
    if row is None:
        return False

    vals = [
        _safe_float(row.get(k))
        for k in ("Open", "High", "Low", "Close")
    ]

    return all(
        np.isfinite(v) and v > 0
        for v in vals
    )


def run_daily_cycle():
    """
    Fetch latest daily data, process only unprocessed SPY sessions,
    persist state atomically.
    """

    prepared, spy, total_symbols, failed_symbols = download_market()

    state = load_state()

    dates = pd.DatetimeIndex(
        spy.index
    ).sort_values().unique()

    latest = pd.Timestamp(dates[-1])

    if state["last_date"] is None:
        new_dates = pd.DatetimeIndex([latest])
    else:
        new_dates = dates[
            dates > pd.Timestamp(state["last_date"])
        ]

    def close_position(ticker, date_label, raw_price, reason):
        pos = state["positions"].get(ticker)

        if pos is None:
            return

        raw_price = _safe_float(raw_price)

        if not np.isfinite(raw_price) or raw_price <= 0:
            return

        exit_price = raw_price * (1 - SLIPPAGE)

        shares = int(pos["shares"])
        proceeds = shares * exit_price
        exit_fee = proceeds * FEE_RATE
        net = proceeds - exit_fee

        state["cash"] = float(state["cash"]) + net

        pnl = net - (
            float(pos["entry_cost"])
            + float(pos["entry_fee"])
        )

        state["trades"].append({
            "ticker": ticker,
            "entry_date": pos["entry_date"],
            "exit_date": date_label,
            "entry_price": pos["entry_price"],
            "exit_price": exit_price,
            "shares": shares,
            "entry_fee": pos["entry_fee"],
            "exit_fee": exit_fee,
            "total_fees": (
                float(pos["entry_fee"]) + exit_fee
            ),
            "net_pnl": pnl,
            "reason": reason
        })

        del state["positions"][ticker]

    processed = 0

    for current_date in new_dates:
        date_label = pd.Timestamp(
            current_date
        ).strftime("%Y-%m-%d")

        # A: Opening gap exits and trend exits.

        for ticker in list(state["positions"]):
            row = _row(
                prepared, ticker, current_date
            )

            if not _valid_ohl(row):
                continue

            op = float(row["Open"])
            pos = state["positions"][ticker]

            if op <= float(pos["stop"]):
                close_position(
                    ticker, date_label, op, "STOP_GAP"
                )

            elif op >= float(pos["target"]):
                close_position(
                    ticker, date_label, op, "TARGET_GAP"
                )

            elif not bool(row["PREV_SIGNAL"]):
                close_position(
                    ticker, date_label, op, "TREND_EXIT"
                )

        # B/C: Rank candidates by prior-session EMA spread.

        candidates = []

        for ticker in prepared:
            if ticker in state["positions"]:
                continue

            row = _row(
                prepared, ticker, current_date
            )

            if row is None or not bool(row["PREV_SIGNAL"]):
                continue

            op = _safe_float(row.get("Open"))
            atr = _safe_float(row.get("PREV_ATR"))
            strength = _safe_float(
                row.get("PREV_STRENGTH"), 0.0
            )

            if (
                np.isfinite(op)
                and op > 0
                and np.isfinite(atr)
                and atr > 0
                and np.isfinite(strength)
            ):
                candidates.append(
                    (strength, ticker, op, atr)
                )

        candidates.sort(
            key=lambda z: z[0],
            reverse=True
        )

        newly_opened = []

        for strength, ticker, raw_open, atr in candidates:

            if (
                len(state["positions"]) >= MAX_POSITIONS
                or ticker in state["positions"]
                or state["cash"] <= 0
            ):
                continue

            opening_equity = float(state["cash"])

            for held_ticker, held_pos in state["positions"].items():
                held_row = _row(
                    prepared, held_ticker, current_date
                )

                held_open = (
                    _safe_float(held_row.get("Open"))
                    if held_row is not None
                    else np.nan
                )

                if not np.isfinite(held_open) or held_open <= 0:
                    held_open = _safe_float(
                        held_pos.get("last_close"), 0.0
                    )

                opening_equity += (
                    int(held_pos["shares"]) * held_open
                )

            budget = min(
                float(state["cash"]),
                opening_equity * PAPER_ALLOCATION
            )

            entry_price = raw_open * (1 + SLIPPAGE)
            per_share = entry_price * (1 + FEE_RATE)

            shares = int(budget / per_share)

            if shares <= 0:
                continue

            entry_cost = shares * entry_price
            entry_fee = entry_cost * FEE_RATE

            total_required = entry_cost + entry_fee

            if (
                total_required
                > float(state["cash"]) + 1e-8
            ):
                continue

            stop = entry_price - STOP_ATR * atr
            target = entry_price + TARGET_ATR * atr

            if stop <= 0 or target <= entry_price:
                continue

            state["cash"] = (
                float(state["cash"]) - total_required
            )

            state["positions"][ticker] = {
                "entry_date": date_label,
                "entry_price": entry_price,
                "shares": shares,
                "entry_cost": entry_cost,
                "entry_fee": entry_fee,
                "stop": stop,
                "target": target,
                "last_close": raw_open
            }

            newly_opened.append(ticker)

        # D: Intraday exits; stop-first if both levels are touched.

        for ticker in list(state["positions"]):
            row = _row(
                prepared, ticker, current_date
            )

            if not _valid_ohl(row):
                continue

            pos = state["positions"][ticker]

            hit_stop = (
                float(row["Low"]) <= float(pos["stop"])
            )

            hit_target = (
                float(row["High"]) >= float(pos["target"])
            )

            if hit_stop and hit_target:
                reason = (
                    "ENTRY_DAY_BOTH_STOP_FIRST"
                    if ticker in newly_opened
                    else "BOTH_TOUCHED_STOP_FIRST"
                )

                close_position(
                    ticker,
                    date_label,
                    pos["stop"],
                    reason
                )

            elif hit_stop:
                close_position(
                    ticker,
                    date_label,
                    pos["stop"],
                    (
                        "ENTRY_DAY_STOP"
                        if ticker in newly_opened
                        else "STOP"
                    )
                )

            elif hit_target:
                close_position(
                    ticker,
                    date_label,
                    pos["target"],
                    (
                        "ENTRY_DAY_TARGET"
                        if ticker in newly_opened
                        else "TARGET"
                    )
                )

        # E: Mark positions to closing price and persist state.

        market_value = 0.0
        missing = []

        for ticker, pos in state["positions"].items():
            row = _row(
                prepared, ticker, current_date
            )

            px = (
                _safe_float(row.get("Close"))
                if row is not None
                else np.nan
            )

            if np.isfinite(px) and px > 0:
                pos["last_close"] = px

            else:
                px = _safe_float(
                    pos.get("last_close"), 0.0
                )
                missing.append(ticker)

            market_value += int(pos["shares"]) * px

        equity = float(state["cash"]) + market_value

        state["equity_log"].append({
            "date": date_label,
            "cash": float(state["cash"]),
            "market_value": market_value,
            "equity": equity,
            "open_positions": len(state["positions"]),
            "missing_price_tickers": ";".join(missing)
        })

        state["last_date"] = date_label

        save_state(state)

        processed += 1

    latest_row = (
        state["equity_log"][-1]
        if state["equity_log"]
        else None
    )

    if latest_row:
        equity = float(latest_row["equity"])
        cash = float(latest_row["cash"])
        market_value = float(latest_row["market_value"])

    else:
        cash = float(state["cash"])

        market_value = sum(
            int(p["shares"])
            * _safe_float(p.get("last_close"), 0.0)
            for p in state["positions"].values()
        )

        equity = cash + market_value

    return {
        "processed_dates": processed,
        "last_market_date": state["last_date"],
        "initial_capital": INITIAL_CAPITAL,
        "cash": cash,
        "market_value": market_value,
        "equity": equity,
        "total_return_pct": (
            equity / INITIAL_CAPITAL - 1
        ) * 100,
        "open_positions": len(state["positions"]),
        "closed_trades": len(state["trades"]),
        "total_symbols": total_symbols,
        "failed_symbols": failed_symbols,
        "positions": state["positions"],
        "trades": state["trades"],
        "equity_log": state["equity_log"],
        "paper_only": True
    }
