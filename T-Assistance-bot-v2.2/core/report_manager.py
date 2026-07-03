"""Generate every live and historical report for one scanner run."""

from reports.report_writer import write_text_report
from reports.writers.breakdown_writer import write_breakdown_candidates
from reports.writers.breakout_writer import write_breakout_candidates
from reports.writers.csv_writer import write_csv_report
from reports.writers.dashboard_writer import write_dashboard
from reports.writers.history_writer import archive_live_reports
from reports.writers.market_writer import write_market_report
from reports.writers.sector_writer import write_sector_summary
from reports.writers.watchlist_writer import write_watchlist
from core.report_consistency import validate_report_consistency
from scanner.signal_normalizer import NORMALIZED_FIELDS, normalize_results
from reports.v23_report_manager import generate_v23_reports
from entry_optimizer.report import write_entry_reports


def generate_reports(results, market_results):
    if any(any(field not in stock for field in NORMALIZED_FIELDS) for stock in results):
        results = normalize_results(results)
    live_files = [
        write_text_report(results, market_results),
        write_csv_report(results),
        write_dashboard(results, market_results),
        write_watchlist(results),
        write_market_report(market_results),
        write_sector_summary(results),
        write_breakout_candidates(results),
        write_breakdown_candidates(results),
    ]
    write_entry_reports(results)
    generate_v23_reports()
    archive_live_reports(live_files)
    validate_report_consistency()
    return live_files
