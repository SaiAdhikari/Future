"""Private persistent state for OI snapshots and locked strategy levels."""

import json
from pathlib import Path

import pandas as pd

from strategy_engine.strategy_config import STRATEGY_STATE_DIR


class StrategyStateStore:
    def __init__(self, state_dir=STRATEGY_STATE_DIR):
        self.state_dir = Path(state_dir)
        self.runtime_file = self.state_dir / "runtime_state.json"
        self.oi_file = self.state_dir / "oi_snapshots.csv"
        self.contract_file = self.state_dir / "oi_contract_snapshots.csv"
        self.state_dir.mkdir(parents=True, exist_ok=True)

    def load_runtime(self, strategy_id, trade_date):
        try:
            payload = json.loads(self.runtime_file.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            payload = {}
        if payload.get("trade_date") != str(trade_date):
            payload = {"trade_date": str(trade_date), "strategies": {}}
        strategies = payload.setdefault("strategies", {})
        runtime = strategies.setdefault(strategy_id, {"oi_universe": [], "sides": {}})
        return payload, runtime

    def save_runtime(self, payload):
        self.state_dir.mkdir(parents=True, exist_ok=True)
        temporary = self.runtime_file.with_suffix(".tmp")
        temporary.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
        temporary.replace(self.runtime_file)

    @staticmethod
    def _read(path):
        try:
            return pd.read_csv(path)
        except (FileNotFoundError, pd.errors.EmptyDataError, OSError):
            return pd.DataFrame()

    def oi_history(self, strategy_id, trade_date):
        frame = self._read(self.oi_file)
        if frame.empty:
            return frame
        return frame[
            frame["Strategy ID"].astype(str).eq(str(strategy_id))
            & frame["Trade Date"].astype(str).eq(str(trade_date))
        ].sort_values("Timestamp")

    def contract_history(self, strategy_id, trade_date):
        frame = self._read(self.contract_file)
        if frame.empty:
            return frame
        return frame[
            frame["Strategy ID"].astype(str).eq(str(strategy_id))
            & frame["Trade Date"].astype(str).eq(str(trade_date))
        ].sort_values("Timestamp")

    def append_snapshot(self, strategy_id, trade_date, timestamp, aggregate, contract_rows):
        timestamp = str(timestamp)
        oi_frame = self._read(self.oi_file)
        aggregate_row = {
            "Strategy ID": strategy_id, "Trade Date": str(trade_date),
            **aggregate, "Timestamp": timestamp,
        }
        if not oi_frame.empty:
            duplicate = (
                oi_frame["Strategy ID"].astype(str).eq(str(strategy_id))
                & oi_frame["Trade Date"].astype(str).eq(str(trade_date))
                & oi_frame["Timestamp"].astype(str).eq(timestamp)
            )
            oi_frame = oi_frame.loc[~duplicate]
        oi_frame = pd.concat([oi_frame, pd.DataFrame([aggregate_row])], ignore_index=True, sort=False)
        oi_frame.to_csv(self.oi_file, index=False)

        detail = self._read(self.contract_file)
        rows = [
            {
                "Strategy ID": strategy_id, "Trade Date": str(trade_date),
                "Timestamp": timestamp, **row,
            }
            for row in contract_rows
        ]
        if not detail.empty:
            duplicate = (
                detail["Strategy ID"].astype(str).eq(str(strategy_id))
                & detail["Trade Date"].astype(str).eq(str(trade_date))
                & detail["Timestamp"].astype(str).eq(timestamp)
            )
            detail = detail.loc[~duplicate]
        detail = pd.concat([detail, pd.DataFrame(rows)], ignore_index=True, sort=False)
        detail.to_csv(self.contract_file, index=False)

    def detail_at(self, strategy_id, trade_date, timestamp):
        frame = self.contract_history(strategy_id, trade_date)
        if frame.empty:
            return []
        rows = frame[frame["Timestamp"].astype(str).eq(str(timestamp))]
        return [
            {
                "tradingsymbol": row["tradingsymbol"],
                "instrument_token": int(row["instrument_token"]),
                "expiry": row["expiry"], "strike": float(row["strike"]),
                "option_type": row["option_type"], "timestamp": row.get("timestamp", timestamp),
                "oi": int(row["oi"]), "ltp": float(row["ltp"]),
                "volume": int(row.get("volume", 0) or 0),
            }
            for _, row in rows.iterrows()
        ]

