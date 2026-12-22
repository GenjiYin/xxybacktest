"""
xxybacktest — A股量化回测框架

使用方式:
    from xxybacktest import run_backtest, OrderCost, FixedSlippage
    from xxybacktest import order, order_value, order_target_value, order_target_percent
"""

from .backtest import run_backtest
from .config import init, get_data_path
from .objects import (
    Position,
    Order,
    OrderCost,
    FixedSlippage,
    PriceRelatedSlippage,
)
from .trading import (
    order,
    order_buy,
    order_sell,
    order_value,
    order_target_value,
    order_target_percent,
    inout_cash,
)
from .context import DictObj, create_context
from .events import Event, load_events, insert_event, register_daily
from .performance import Performance
from .rules import Rules
from .types import Context
from .data import Data

# 模拟交易模块
from . import simulation

__version__ = "0.1.0"

# 绩效归因(Barra + Brinson),一行调用: attribute(ctx)
# 走按需加载:归因是重模块(整套引擎 + 会给 bigquant 装 charts 替身),不该让
# `import xxybacktest` 这种最轻的操作也背上它。用到 attribute 时才真正加载。
_LAZY = {
    "attribute": "attribution",
    "Attribution": "attribution",
    # 策略库：把 ctx 落库进 xxydb（strat_code / strat_runs / strat_nav）
    "save_strategy": "strategy",
    "list_strategies": "strategy",
    "load_nav": "strategy",
    "get_code": "strategy",
}


def __getattr__(name):
    if name in _LAZY:
        import importlib

        mod = importlib.import_module(f".{_LAZY[name]}", __name__)
        return getattr(mod, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__():
    return sorted(set(globals()) | set(_LAZY))
