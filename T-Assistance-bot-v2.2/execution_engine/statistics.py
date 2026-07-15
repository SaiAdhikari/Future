"""Paper execution statistics."""

import pandas as pd


def _num(value, default=0.0):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return default if pd.isna(number) else number


def calculate_stats(trades):
    if trades.empty:
        return {
            "total_trades": 0, "open_trades": 0, "closed_trades": 0,
            "wins": 0, "losses": 0, "win_rate": 0.0, "loss_rate": 0.0,
            "net_pnl": 0.0, "best_trade": 0.0, "worst_trade": 0.0,
            "average_win": 0.0, "average_loss": 0.0, "profit_factor": 0.0,
            "strategy_pnl": {}, "source_pnl": {},
        }
    frame = trades.copy()
    frame["realized_pnl"] = pd.to_numeric(frame.get("realized_pnl"), errors="coerce").fillna(0.0)
    closed = frame[frame["status"].astype(str).str.upper().isin(
        {
            "SL_HIT", "TARGET_HIT", "TARGET1", "TARGET2", "TARGET_2_HIT",
            "CTC_EXIT", "T1_CTC_EXIT", "TIME_EXIT",
            "SIGNAL_INVALIDATED", "PATTERN_EXIT", "EARLY_EXIT", "EXITED", "CLOSED",
        }
    )]
    open_ = frame[~frame.index.isin(closed.index)]
    wins = closed[closed["realized_pnl"] > 0]
    losses = closed[closed["realized_pnl"] < 0]
    gross_profit = wins["realized_pnl"].sum()
    gross_loss = abs(losses["realized_pnl"].sum())
    total_closed = len(closed)
    return {
        "total_trades": int(len(frame)),
        "open_trades": int(len(open_)),
        "closed_trades": int(total_closed),
        "wins": int(len(wins)),
        "losses": int(len(losses)),
        "win_rate": round((len(wins) / total_closed) * 100, 2) if total_closed else 0.0,
        "loss_rate": round((len(losses) / total_closed) * 100, 2) if total_closed else 0.0,
        "net_pnl": round(frame["realized_pnl"].sum(), 2),
        "best_trade": round(frame["realized_pnl"].max(), 2) if not frame.empty else 0.0,
        "worst_trade": round(frame["realized_pnl"].min(), 2) if not frame.empty else 0.0,
        "average_win": round(wins["realized_pnl"].mean(), 2) if not wins.empty else 0.0,
        "average_loss": round(losses["realized_pnl"].mean(), 2) if not losses.empty else 0.0,
        "profit_factor": round(gross_profit / gross_loss, 2) if gross_loss else 0.0,
        "strategy_pnl": frame.groupby("strategy_name")["realized_pnl"].sum().round(2).to_dict()
        if "strategy_name" in frame.columns else {},
        "source_pnl": frame.groupby("source")["realized_pnl"].sum().round(2).to_dict()
        if "source" in frame.columns else {},
    }
