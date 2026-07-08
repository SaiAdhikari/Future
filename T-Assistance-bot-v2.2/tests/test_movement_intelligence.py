import tempfile
import unittest
from datetime import datetime
from pathlib import Path

import pandas as pd

from intelligence.movement_engine import calculate_movement
from intelligence.movement_state import refresh_movement_state


def candles(direction=1, periods=16, end="2026-07-03 10:30:00"):
    index = pd.date_range(end=pd.Timestamp(end), periods=periods, freq="5min")
    close = [100 + direction * (position * 0.12) for position in range(periods)]
    return pd.DataFrame(
        {
            "Open": close,
            "High": [value + 0.1 for value in close],
            "Low": [value - 0.1 for value in close],
            "Close": close,
            "Volume": [1000] * periods,
        },
        index=index,
    )


class Provider:
    def __init__(self, direction=1, periods=16, end="2026-07-03 10:30:00"):
        self.frame = candles(direction=direction, periods=periods, end=end)

    def candles(self, symbol):
        return self.frame.copy()


class SparseProvider(Provider):
    def candles(self, symbol):
        if symbol not in {"HDFCBANK", "NIFTY 50", "NIFTY BANK"}:
            raise RuntimeError("not available")
        return self.frame.copy()


def option_file(root, bullish=True):
    path = root / "index_options.csv"
    rows = []
    for index in ("NIFTY", "BANKNIFTY"):
        rows.append(
            {
                "Stock": index,
                "Action": "BUY" if bullish else "SELL",
                "CE/PE": "CE" if bullish else "PE",
                "Put Writing Confirmed": bullish,
                "Call Writing Confirmed": not bullish,
                "OI Analysis": "Long Build-up",
                "OI Price Confluence": "Confirmed Directional",
                "Premium Momentum": "Premium Rising",
            }
        )
    pd.DataFrame(rows).to_csv(path, index=False)
    return path


class MovementIntelligenceTests(unittest.TestCase):
    def test_rising_constituents_and_put_writing_are_bullish(self):
        with tempfile.TemporaryDirectory() as temp:
            options = option_file(Path(temp), bullish=True)
            movement, _, errors = calculate_movement(
                provider=Provider(direction=1), index_options_path=options
            )

        self.assertFalse(errors)
        self.assertEqual(set(movement["Outlook"]), {"BULLISH"})
        self.assertTrue((movement["Movement Score"] >= 30).all())
        self.assertTrue((movement["Weight Coverage %"] > 50).all())

    def test_falling_constituents_and_call_writing_are_bearish(self):
        with tempfile.TemporaryDirectory() as temp:
            options = option_file(Path(temp), bullish=False)
            movement, _, _ = calculate_movement(
                provider=Provider(direction=-1), index_options_path=options
            )

        self.assertEqual(set(movement["Outlook"]), {"BEARISH"})
        self.assertTrue((movement["Movement Score"] <= -30).all())

    def test_low_constituent_weight_coverage_is_not_presented_as_directional(self):
        with tempfile.TemporaryDirectory() as temp:
            options = option_file(Path(temp), bullish=True)
            movement, _, errors = calculate_movement(
                provider=SparseProvider(direction=1), index_options_path=options
            )

        self.assertTrue(errors)
        self.assertEqual(set(movement["Outlook"]), {"DATA INSUFFICIENT"})

    def test_direction_requires_second_snapshot_and_forecasts_are_evaluated(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            state = root / "state"
            options = option_file(root, bullish=True)
            first, forecasts, _ = refresh_movement_state(
                provider=Provider(direction=1, end="2026-07-03 10:30:00"),
                now=datetime(2026, 7, 3, 10, 32), state_dir=state,
                index_options_path=options,
            )
            second, forecasts, _ = refresh_movement_state(
                provider=Provider(direction=1, periods=17, end="2026-07-03 10:35:00"),
                now=datetime(2026, 7, 3, 10, 37), state_dir=state,
                index_options_path=options,
            )
            third, forecasts, _ = refresh_movement_state(
                provider=Provider(direction=1, periods=24, end="2026-07-03 11:10:00"),
                now=datetime(2026, 7, 3, 11, 12), state_dir=state,
                index_options_path=options,
            )

        self.assertEqual(set(first["Confirmation"]), {"DEVELOPING"})
        self.assertEqual(set(second["Confirmation"]), {"CONFIRMED"})
        completed = forecasts[
            forecasts["Forecast ID"].astype(str).str.contains("20260703_1035")
        ]
        self.assertEqual(len(completed), 4)
        self.assertEqual(set(completed["Status"]), {"EVALUATED"})
        self.assertEqual(set(completed["Result"]), {"CORRECT"})
        self.assertTrue(third["Track Record"].astype(str).str.contains("correct").all())


if __name__ == "__main__":
    unittest.main()
