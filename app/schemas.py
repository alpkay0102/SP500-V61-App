from pydantic import BaseModel
from typing import Optional

class StatusOut(BaseModel):
    status: str
    message: str
    last_run_utc: Optional[str] = None
    last_market_date: Optional[str] = None
    paper_only: bool = True

class SummaryOut(BaseModel):
    initial_capital: float
    cash: float
    market_value: float
    equity: float
    total_return_pct: float
    realized_pnl: float
    unrealized_pnl: float
    open_positions: int
    closed_trades: int
    max_drawdown_pct: float
    paper_only: bool = True
