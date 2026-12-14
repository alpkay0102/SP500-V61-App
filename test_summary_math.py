def test_unrealized_pnl_identity():
    initial_capital = 10000.0
    realized_pnl = 125.0
    equity = 10180.0
    unrealized = equity - initial_capital - realized_pnl
    assert unrealized == 55.0
    assert initial_capital + realized_pnl + unrealized == equity


def test_drawdown_from_initial_high_water_mark():
    equity_values = [10000.0, 10500.0, 9800.0, 10200.0]
    peak = equity_values[0]
    max_drawdown = 0.0
    for value in equity_values[1:]:
        peak = max(peak, value)
        max_drawdown = min(max_drawdown, (value / peak - 1.0) * 100.0)
    assert round(max_drawdown, 4) == round((9800 / 10500 - 1) * 100, 4)
