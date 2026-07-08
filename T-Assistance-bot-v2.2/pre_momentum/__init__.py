"""Pre-momentum radar reports.

This package is presentation/intelligence only.  It reads existing scanner,
option, and premium-entry outputs and creates an early warning view without
changing scanner, option, or strategy logic.
"""

from pre_momentum.radar import write_pre_momentum_report


__all__ = ["write_pre_momentum_report"]
