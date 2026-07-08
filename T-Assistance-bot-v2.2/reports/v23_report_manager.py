"""Generate V2.3 additive overview/review reports."""

from intelligence.report import write_intelligence_report
from pre_momentum.radar import write_pre_momentum_report
from reports.writers.day_review_writer import write_day_review
from reports.writers.today_writer import write_today
from reports.writers.tracked_trades_writer import write_tracked_trades


def generate_v23_reports():
    pre_momentum_text, pre_momentum_csv = write_pre_momentum_report()
    day_text, day_csv = write_day_review()
    intelligence_text, intelligence_csv = write_intelligence_report()
    return [
        pre_momentum_text,
        pre_momentum_csv,
        write_today(),
        write_tracked_trades(),
        day_text,
        day_csv,
        intelligence_text,
        intelligence_csv,
    ]
