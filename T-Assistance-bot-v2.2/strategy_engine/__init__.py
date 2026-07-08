"""Independent, registry-based custom strategy engine."""

__all__ = ["StrategyEngine"]


def __getattr__(name):
    # Keep ``python -m strategy_engine.engine`` free from eager-import warnings.
    if name == "StrategyEngine":
        from strategy_engine.engine import StrategyEngine
        return StrategyEngine
    raise AttributeError(name)
