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


def generate_reports(results, market_results):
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
    archive_live_reports(live_files)
    return live_files
