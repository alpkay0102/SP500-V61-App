from sqlalchemy import String, Float, Integer, DateTime, JSON, Boolean
from sqlalchemy.orm import Mapped, mapped_column
from datetime import datetime, timezone
from .db import Base

class EngineStatus(Base):
    __tablename__ = "engine_status"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    last_run_utc: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_market_date: Mapped[str | None] = mapped_column(String(10), nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="not_started")
    message: Mapped[str] = mapped_column(String(500), default="Engine has not been imported or run")
    paper_only: Mapped[bool] = mapped_column(Boolean, default=True)

class DailyEquity(Base):
    __tablename__ = "daily_equity"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    market_date: Mapped[str] = mapped_column(String(10), unique=True, index=True)
    cash: Mapped[float] = mapped_column(Float)
    market_value: Mapped[float] = mapped_column(Float)
    equity: Mapped[float] = mapped_column(Float)
    open_positions: Mapped[int] = mapped_column(Integer)
    missing_price_tickers: Mapped[str] = mapped_column(String(2000), default="")

class PositionSnapshot(Base):
    __tablename__ = "position_snapshots"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    market_date: Mapped[str] = mapped_column(String(10), index=True)
    ticker: Mapped[str] = mapped_column(String(20), index=True)
    shares: Mapped[int] = mapped_column(Integer)
    entry_date: Mapped[str] = mapped_column(String(10))
    entry_price: Mapped[float] = mapped_column(Float)
    stop_price: Mapped[float] = mapped_column(Float)
    target_price: Mapped[float] = mapped_column(Float)
    last_close: Mapped[float] = mapped_column(Float)

class ClosedTrade(Base):
    __tablename__ = "closed_trades"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ticker: Mapped[str] = mapped_column(String(20), index=True)
    entry_date: Mapped[str] = mapped_column(String(10))
    exit_date: Mapped[str] = mapped_column(String(10), index=True)
    entry_price: Mapped[float] = mapped_column(Float)
    exit_price: Mapped[float] = mapped_column(Float)
    shares: Mapped[int] = mapped_column(Integer)
    total_fees: Mapped[float] = mapped_column(Float)
    net_pnl: Mapped[float] = mapped_column(Float)
    reason: Mapped[str] = mapped_column(String(80))
