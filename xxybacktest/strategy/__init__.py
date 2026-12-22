# -*- coding: utf-8 -*-
"""
================================================================================
strategy —— 策略库：把一次回测的 ctx 落进 xxydb（代码 / 指标 / 净值）
================================================================================
用法::

    from xxybacktest import run_backtest, save_strategy

    ctx = run_backtest(initialize, handle_data, ...)
    run_id = save_strategy(ctx, data_path=r"D:/.../data",
                           strategy_id="dividend_lowvol", name="红利低波",
                           params={...}, tag="baseline")

落三张表（都在 data_path 下，由 xxydb 管理，可直接 SQL 查询）::

    strat_code   策略定义 + 代码快照   1 行 / (strategy_id, code_hash)   不分区
    strat_runs   绩效指标 + 配置       1 行 / run_id                     不分区
    strat_nav    净值序列              1 行 / (run_id, date)             按年分区

读::

    from xxybacktest.strategy import list_strategies, load_nav, get_code

    list_strategies(data_path)                 # 每个策略最近一次回测的指标
    list_strategies(data_path, latest_only=False)  # 全部 run（看迭代历史）
    load_nav(data_path, strategy_id="dividend_lowvol")
    get_code(data_path, strategy_id="dividend_lowvol")

代码快照来源优先级：code= > code_path= > ctx 里记录的回调源码
（回调定义在 .py 文件里能自动取到；notebook 单元里定义时取不到，请显式传 code=/code_path=）
================================================================================
"""
from .api import save_strategy, list_strategies, load_nav, get_code

__all__ = ["save_strategy", "list_strategies", "load_nav", "get_code"]
