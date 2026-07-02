"""Cross-report validation for canonical signal classification fields."""

from pathlib import Path
import re

import pandas as pd


CANONICAL_FIELDS = ("signal_stage", "action", "trade_status", "option_bias")
STALE_TOLERANCE_SECONDS = 5

CSV_FIELD_MAP = {
    "signal_stage": "Signal Stage",
    "action": "Action",
    "trade_status": "Trade Status",
    "option_bias": "Option Bias",
}

SUMMARY_LINE = re.compile(
    r"^(?P<symbol>[A-Z0-9&.\-]+)\s+Stage=(?P<signal_stage>.*?)\s+\|\s+"
    r"Action=(?P<action>.*?)\s+\|\s+Trade=(?P<trade_status>.*?)\s+\|\s+"
    r"Bias=(?P<option_bias>.*?)\s+\|"
)


def _clean(value):
    text = "" if value is None else str(value).strip()
    return "" if text.lower() in ("nan", "none", "<na>") else text.upper()


def _from_csv(path):
    if not path.exists():
        return {}
    try:
        frame = pd.read_csv(path)
    except (pd.errors.EmptyDataError, OSError):
        return {}
    required = ("Stock", *CSV_FIELD_MAP.values())
    if any(column not in frame.columns for column in required):
        return {}
    records = {}
    for _, row in frame.iterrows():
        symbol = _clean(row.get("Stock"))
        if not symbol:
            continue
        records.setdefault(symbol, []).append(
            {field: _clean(row.get(column)) for field, column in CSV_FIELD_MAP.items()}
        )
    return records


def _from_summary_text(path):
    if not path.exists():
        return {}
    records = {}
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        match = SUMMARY_LINE.match(line.strip())
        if not match:
            continue
        values = match.groupdict()
        symbol = _clean(values.pop("symbol"))
        records.setdefault(symbol, []).append(
            {field: _clean(values[field]) for field in CANONICAL_FIELDS}
        )
    return records


def _from_option_text(path):
    if not path.exists():
        return {}
    records = {}
    current = {}
    labels = {
        "Signal Type": "signal_stage",
        "Action": "action",
        "Trade Status": "trade_status",
        "Status": "trade_status",
        "Option Bias": "option_bias",
    }

    def flush():
        symbol = _clean(current.get("symbol"))
        if symbol and all(field in current for field in CANONICAL_FIELDS):
            records.setdefault(symbol, []).append(
                {field: _clean(current[field]) for field in CANONICAL_FIELDS}
            )

    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        stripped = line.strip()
        if stripped.startswith("Stock") and ":" in stripped:
            flush()
            current = {"symbol": stripped.split(":", 1)[1].strip()}
            continue
        for label, field in labels.items():
            if stripped.startswith(f"{label}") and ":" in stripped:
                current[field] = stripped.split(":", 1)[1].strip()
                break
    flush()
    return records


def _merge_warnings(baseline, source_name, records):
    warnings = []
    for symbol, candidates in records.items():
        if symbol not in baseline:
            continue
        expected = baseline[symbol][-1]
        for candidate in candidates:
            if (
                candidate.get("signal_stage") == "CLOSED"
                and expected.get("signal_stage") != "CLOSED"
            ):
                continue
            for field in CANONICAL_FIELDS:
                actual = candidate.get(field, "")
                wanted = expected.get(field, "")
                if actual and wanted and actual != wanted:
                    warnings.append(
                        f"{symbol}: {field} is {actual!r} in {source_name}, "
                        f"but {wanted!r} in scanner.csv"
                    )
    return warnings


def validate_report_consistency(project_root=None, emit=True):
    """Compare canonical labels across current live reports and return warnings."""

    root = Path(project_root) if project_root else Path.cwd()
    live = root / "output" / "live"
    scanner_path = live / "scanner.csv"
    baseline = _from_csv(scanner_path)
    if not baseline:
        return []

    sources = (
        ("dashboard.txt", _from_summary_text(live / "dashboard.txt")),
        ("watchlist.txt", _from_summary_text(live / "watchlist.txt")),
        ("equity option signals.csv", _from_csv(live / "options" / "equity" / "signals.csv")),
        ("equity option signals.txt", _from_option_text(live / "options" / "equity" / "signals.txt")),
    )
    warnings = []
    scanner_time = scanner_path.stat().st_mtime
    for source_name, records in sources:
        path = (
            live / source_name
            if source_name in ("dashboard.txt", "watchlist.txt")
            else live / "options" / "equity" / ("signals.csv" if source_name.endswith("csv") else "signals.txt")
        )
        if (
            path.exists()
            and path.stat().st_mtime + STALE_TOLERANCE_SECONDS < scanner_time
        ):
            warnings.append(f"{source_name} is older than scanner.csv; rerun the option engine")
            continue
        warnings.extend(_merge_warnings(baseline, source_name, records))

    if emit:
        if warnings:
            print("Signal Synchronization Warning:")
            for warning in warnings:
                print(f"- {warning}")
        else:
            print("Signal Synchronization: OK")
    return warnings
