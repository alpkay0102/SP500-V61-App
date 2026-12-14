import pandas as pd
from app.engine_v61 import add_indicators, _default_state

def test_indicator_columns_exist():
    idx = pd.date_range("2024-01-01", periods=160, freq="B")
    close = pd.Series(range(100, 260), index=idx, dtype=float)
    frame = pd.DataFrame({
        "Open": close, "High": close + 1, "Low": close - 1, "Close": close
    }, index=idx)
    result = add_indicators(frame)
    for col in ["EMA20", "EMA50", "RSI", "ATR", "SIGNAL", "PREV_SIGNAL", "PREV_ATR"]:
        assert col in result.columns
    assert result["ATR"].notna().sum() > 100

def test_default_state_shape():
    state = _default_state()
    assert state["cash"] == 10000.0
    assert state["positions"] == {}
    assert state["trades"] == []
    assert state["last_date"] is None
