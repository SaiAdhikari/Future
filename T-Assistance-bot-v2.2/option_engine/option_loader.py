"""Load and validate the stock scanner output."""

import pandas as pd
from pathlib import Path

from option_engine.option_config import (
    INDEX_FILE,
    REQUIRED_INDEX_COLUMNS,
    REQUIRED_SCANNER_COLUMNS,
    SCANNER_FILE,
)


class OptionEngineInputError(RuntimeError):
    """Raised when scanner output cannot be consumed safely."""


COLUMN_ALIASES = {
    "Symbol": "Stock",
    "Stock Close": "Close",
    "Close Price": "Close",
}


def load_scanner_output(scanner_file=SCANNER_FILE):
    scanner_file = Path(scanner_file).resolve()

    if not scanner_file.exists():
        raise OptionEngineInputError(
            f"Scanner output not found: {scanner_file}. Run the V2.2 scanner first."
        )

    try:
        scanner = pd.read_csv(scanner_file)
    except pd.errors.EmptyDataError:
        return pd.DataFrame(columns=REQUIRED_SCANNER_COLUMNS)
    except (OSError, pd.errors.ParserError) as error:
        raise OptionEngineInputError(
            f"Could not read scanner output: {error}"
        ) from error

    scanner.columns = [str(column).strip() for column in scanner.columns]
    scanner.rename(columns=COLUMN_ALIASES, inplace=True)

    missing = [
        column for column in REQUIRED_SCANNER_COLUMNS
        if column not in scanner.columns
    ]
    if missing:
        raise OptionEngineInputError(
            "Scanner output is missing required column(s): "
            + ", ".join(missing)
            + ". Rerun the V2.2 scanner to regenerate scanner.csv."
        )

    scanner["Close"] = pd.to_numeric(scanner["Close"], errors="coerce")
    scanner["Day High"] = pd.to_numeric(scanner["Day High"], errors="coerce")
    scanner["Day Low"] = pd.to_numeric(scanner["Day Low"], errors="coerce")
    scanner["Opportunity Score"] = pd.to_numeric(
        scanner["Opportunity Score"],
        errors="coerce",
    ).fillna(0)
    scanner["Timing Score"] = pd.to_numeric(
        scanner["Timing Score"], errors="coerce"
    ).fillna(0)
    if "Opportunity Remaining %" not in scanner.columns:
        scanner["Opportunity Remaining %"] = scanner["Timing Score"]
    scanner["Opportunity Remaining %"] = pd.to_numeric(
        scanner["Opportunity Remaining %"], errors="coerce"
    ).fillna(0)

    for column in ("Is Late Entry", "Is Confirmed", "Is Momentum", "Is Watchlist"):
        scanner[column] = scanner[column].map(
            lambda value: str(value).strip().upper() in ("TRUE", "1", "YES")
        )

    return scanner


def load_index_output(index_file=INDEX_FILE):
    index_file = Path(index_file).resolve()

    if not index_file.exists():
        raise OptionEngineInputError(
            f"Index summary not found: {index_file}. "
            "Rerun the V2.2 scanner to generate it."
        )

    try:
        indexes = pd.read_csv(index_file)
    except pd.errors.EmptyDataError:
        return pd.DataFrame(columns=REQUIRED_INDEX_COLUMNS)
    except (OSError, pd.errors.ParserError) as error:
        raise OptionEngineInputError(
            f"Could not read index summary: {error}"
        ) from error

    indexes.columns = [str(column).strip() for column in indexes.columns]
    missing = [
        column for column in REQUIRED_INDEX_COLUMNS
        if column not in indexes.columns
    ]
    if missing:
        raise OptionEngineInputError(
            "Index summary is missing required column(s): "
            + ", ".join(missing)
            + ". Rerun the V2.2 scanner to regenerate index_summary.csv."
        )

    for column in ("Change", "Close", "Day High", "Day Low"):
        indexes[column] = pd.to_numeric(indexes[column], errors="coerce")

    return indexes
