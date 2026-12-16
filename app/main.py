
from datetime import datetime, timezone
from fastapi import FastAPI, Depends, HTTPException
from sqlalchemy.orm import Session
from sqlalchemy import select, func
from threading import Lock

from .db import Base, engine, get_db
from .models import EngineStatus, DailyEquity, PositionSnapshot, ClosedTrade
from .security import require_api_key
from .engine_adapter import engine_status
from .config import settings

cycle_lock = Lock()

app = FastAPI(
    title=settings.APP_NAME,
    version="0.1.0",
    description="Cloud API foundation for the V6.1 paper-trading application. Paper only."
)


@app.on_event("startup")
def startup():
    Base.metadata.create_all(bind=engine)


@app.get("/health")
def health():
    return {
        "ok": True,
        "paper_only": True,
        "utc": datetime.now(timezone.utc).isoformat()
    }


@app.get("/v1/status", dependencies=[Depends(require_api_key)])
def status(db: Session = Depends(get_db)):
    row = db.get(EngineStatus, 1)
    adapter = engine_status()

    if row is None:
        return {
            "status": "not_started",
            "message": adapter["message"],
            "last_run_utc": None,
            "last_market_date": None,
            "paper_only": True,
            "engine_integrated": adapter["integrated"]
        }

    return {
        "status": row.status,
        "message": row.message,
        "last_run_utc": (
            row.last_run_utc.isoformat()
            if row.last_run_utc else None
        ),
        "last_market_date": row.last_market_date,
        "paper_only": True,
        "engine_integrated": adapter["integrated"]
    }


@app.get("/v1/summary", dependencies=[Depends(require_api_key)])
def summary(db: Session = Depends(get_db)):

    latest = db.scalar(
        select(DailyEquity)
        .order_by(DailyEquity.market_date.desc())
        .limit(1)
    )

    trade_count = db.scalar(
        select(func.count(ClosedTrade.id))
    ) or 0

    realized_pnl = float(
        db.scalar(
            select(func.coalesce(func.sum(ClosedTrade.net_pnl), 0.0))
        ) or 0.0
    )

    if latest is None:
        return {
            "initial_capital": 10000.0,
            "cash": 10000.0,
            "market_value": 0.0,
            "equity": 10000.0,
            "total_return_pct": 0.0,
            "realized_pnl": 0.0,
            "unrealized_pnl": 0.0,
            "open_positions": 0,
            "closed_trades": trade_count,
            "max_drawdown_pct": 0.0,
            "paper_only": True,
            "data_available": False
        }

    history = db.scalars(
        select(DailyEquity)
        .order_by(DailyEquity.market_date.asc())
    ).all()

    equity_values = [10000.0] + [
        float(row.equity) for row in history
    ]

    peak = equity_values[0]
    max_drawdown = 0.0

    for value in equity_values[1:]:
        peak = max(peak, value)

        if peak > 0:
            drawdown = (value / peak - 1.0) * 100.0
            max_drawdown = min(max_drawdown, drawdown)

    equity_value = float(latest.equity)

    return {
        "initial_capital": 10000.0,
        "cash": float(latest.cash),
        "market_value": float(latest.market_value),
        "equity": equity_value,
        "total_return_pct": (
            (equity_value / 10000.0 - 1.0) * 100.0
        ),
        "realized_pnl": realized_pnl,
        "unrealized_pnl": (
            equity_value - 10000.0 - realized_pnl
        ),
        "open_positions": int(latest.open_positions),
        "closed_trades": trade_count,
        "max_drawdown_pct": max_drawdown,
        "paper_only": True,
        "data_available": True
    }


@app.get("/v1/equity", dependencies=[Depends(require_api_key)])
def equity_history(
    limit: int = 365,
    db: Session = Depends(get_db)
):

    if not 1 <= limit <= 2000:
        raise HTTPException(
            status_code=400,
            detail="limit must be between 1 and 2000"
        )

    rows = db.scalars(
        select(DailyEquity)
        .order_by(DailyEquity.market_date.desc())
        .limit(limit)
    ).all()

    return [
        {
            "date": r.market_date,
            "cash": r.cash,
            "market_value": r.market_value,
            "equity": r.equity,
            "open_positions": r.open_positions
        }
        for r in reversed(rows)
    ]


@app.get("/v1/positions", dependencies=[Depends(require_api_key)])
def positions(db: Session = Depends(get_db)):

    latest_date = db.scalar(
        select(func.max(DailyEquity.market_date))
    )

    if not latest_date:
        return []

    rows = db.scalars(
        select(PositionSnapshot)
        .where(PositionSnapshot.market_date == latest_date)
        .order_by(PositionSnapshot.ticker)
    ).all()

    return [
        {
            "ticker": r.ticker,
            "shares": r.shares,
            "entry_date": r.entry_date,
            "entry_price": r.entry_price,
            "stop": r.stop_price,
            "target": r.target_price,
            "last_close": r.last_close
        }
        for r in rows
    ]


@app.get("/v1/trades", dependencies=[Depends(require_api_key)])
def trades(
    limit: int = 200,
    db: Session = Depends(get_db)
):

    if not 1 <= limit <= 2000:
        raise HTTPException(
            status_code=400,
            detail="limit must be between 1 and 2000"
        )

    rows = db.scalars(
        select(ClosedTrade)
        .order_by(ClosedTrade.exit_date.desc())
        .limit(limit)
    ).all()

    return [
        {
            "ticker": r.ticker,
            "entry_date": r.entry_date,
            "exit_date": r.exit_date,
            "entry_price": r.entry_price,
            "exit_price": r.exit_price,
            "shares": r.shares,
            "fees": r.total_fees,
            "net_pnl": r.net_pnl,
            "reason": r.reason
        }
        for r in rows
    ]


@app.post(
    "/v1/run-paper-cycle",
    dependencies=[Depends(require_api_key)]
)
def run_paper_cycle_endpoint(db: Session = Depends(get_db)):

    # Prevent overlapping paper cycles.
    if not cycle_lock.acquire(blocking=False):
        raise HTTPException(
            status_code=409,
            detail="A paper cycle is already running."
        )

    try:
        from .engine_v61 import run_daily_cycle

        result = run_daily_cycle()

        # Sync equity history.
        for item in result["equity_log"]:

            existing = db.scalar(
                select(DailyEquity).where(
                    DailyEquity.market_date == item["date"]
                )
            )

            if existing is None:
                existing = DailyEquity(
                    market_date=item["date"],
                    cash=item["cash"],
                    market_value=item["market_value"],
                    equity=item["equity"],
                    open_positions=item["open_positions"],
                    missing_price_tickers=item.get(
                        "missing_price_tickers", ""
                    )
                )
                db.add(existing)

            else:
                existing.cash = item["cash"]
                existing.market_value = item["market_value"]
                existing.equity = item["equity"]
                existing.open_positions = item["open_positions"]
                existing.missing_price_tickers = item.get(
                    "missing_price_tickers", ""
                )

        # Rebuild latest position snapshots.
        latest_date = result["last_market_date"]

        db.query(PositionSnapshot).filter(
            PositionSnapshot.market_date == latest_date
        ).delete(synchronize_session=False)

        for ticker, pos in result["positions"].items():

            db.add(
                PositionSnapshot(
                    market_date=latest_date,
                    ticker=ticker,
                    shares=int(pos["shares"]),
                    entry_date=pos["entry_date"],
                    entry_price=float(pos["entry_price"]),
                    stop_price=float(pos["stop"]),
                    target_price=float(pos["target"]),
                    last_close=float(pos["last_close"])
                )
            )

        # Sync closed trades from canonical engine state.
        db.query(ClosedTrade).delete(
            synchronize_session=False
        )

        for trade in result["trades"]:

            db.add(
                ClosedTrade(
                    ticker=trade["ticker"],
                    entry_date=trade["entry_date"],
                    exit_date=trade["exit_date"],
                    entry_price=float(trade["entry_price"]),
                    exit_price=float(trade["exit_price"]),
                    shares=int(trade["shares"]),
                    total_fees=float(trade["total_fees"]),
                    net_pnl=float(trade["net_pnl"]),
                    reason=trade["reason"]
                )
            )

        # Update engine status.
        status_row = db.get(EngineStatus, 1)

        if status_row is None:
            status_row = EngineStatus(id=1)
            db.add(status_row)

        status_row.status = "paper_cycle_complete"

        status_row.message = (
            f"Processed {result['processed_dates']} new dates; "
            f"{result['total_symbols'] - result['failed_symbols']} "
            "symbols prepared. Paper only."
        )

        status_row.last_run_utc = datetime.now(timezone.utc)
        status_row.last_market_date = latest_date
        status_row.paper_only = True

        db.commit()

        return {
            "ok": True,
            "paper_only": True,
            "processed_dates": result["processed_dates"],
            "last_market_date": latest_date,
            "equity": result["equity"],
            "open_positions": result["open_positions"],
            "closed_trades": result["closed_trades"],
            "symbols_total": result["total_symbols"],
            "symbols_failed": result["failed_symbols"],
            "database_synced": True
        }

    except Exception as exc:

        db.rollback()

        try:
            status_row = db.get(EngineStatus, 1)

            if status_row is None:
                status_row = EngineStatus(id=1)
                db.add(status_row)

            status_row.status = "error"
            status_row.message = str(exc)[:480]
            status_row.last_run_utc = datetime.now(timezone.utc)

            db.commit()

        except Exception:
            db.rollback()

        raise HTTPException(
            status_code=500,
            detail=f"Paper engine failed: {str(exc)[:300]}"
        )

    finally:
        cycle_lock.release()
