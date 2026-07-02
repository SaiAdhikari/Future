"""Small, reusable text-table helpers for report writers."""

from tabulate import tabulate


def display(value):
    if value is None or str(value) in ("", "<NA>", "nan", "None"):
        return "-"
    return value


def short_text(value, limit=56):
    text = str(display(value)).replace("\n", " ").strip()
    if len(text) <= limit:
        return text
    return text[: max(limit - 3, 0)].rstrip() + "..."


def format_table(rows, headers, colalign=None):
    rows = list(rows)
    if not rows:
        return "None"
    return tabulate(
        rows,
        headers=headers,
        tablefmt="simple",
        disable_numparse=True,
        colalign=colalign,
    )


def write_table(file, rows, headers, colalign=None):
    file.write(format_table(rows, headers, colalign=colalign))
    file.write("\n\n")


def normalized_row(stock, include_reason=False, parser_compatible=False):
    stage = display(stock.get("signal_stage", stock.get("Signal Stage")))
    action = display(stock.get("action", stock.get("Action")))
    status = display(stock.get("trade_status", stock.get("Trade Status")))
    bias = display(stock.get("option_bias", stock.get("Option Bias")))
    if parser_compatible:
        stage = f"Stage={stage} |"
        action = f"Action={action} |"
        status = f"Trade={status} |"
        bias = f"Bias={bias} |"
    row = [
        display(stock.get("symbol", stock.get("Stock"))),
        stage,
        action,
        status,
        bias,
        display(stock.get("trend", stock.get("Stock Trend"))),
        display(stock.get("opportunity_score", stock.get("Opportunity Score", stock.get("Signal Score")))),
        display(stock.get("grade", stock.get("Trade Quality"))),
        display(stock.get("confidence", stock.get("Confidence"))),
    ]
    if include_reason:
        row.append(short_text(stock.get("reason", stock.get("Reason")), 52))
    return row


def print_table(data, headers):
    print(format_table(data, headers))
