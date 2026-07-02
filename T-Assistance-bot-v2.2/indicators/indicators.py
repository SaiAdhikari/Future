import pandas as pd


def add_indicators(df):

    df = df.copy()

    # EMA20
    df["EMA20"] = df["Close"].ewm(span=20).mean()

    # EMA50
    df["EMA50"] = df["Close"].ewm(span=50).mean()

    # VWAP
    typical_price = (
        df["High"] +
        df["Low"] +
        df["Close"]
    ) / 3

    # Intraday VWAP resets at the start of each trading session.
    session = pd.Series(df.index.date, index=df.index)
    cumulative_volume = df["Volume"].groupby(session).cumsum()

    cumulative_tp_volume = (
        typical_price * df["Volume"]
    ).groupby(session).cumsum()

    df["VWAP"] = (
        cumulative_tp_volume /
        cumulative_volume.replace(0, pd.NA)
    )

    # Volume Average
    df["VOL_AVG"] = (
        df["Volume"]
        .rolling(20)
        .mean()
    )

    # Volume Ratio
    df["VOL_RATIO"] = (
        df["Volume"] /
        df["VOL_AVG"]
    )

    return df
