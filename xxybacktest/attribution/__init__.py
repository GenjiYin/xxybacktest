# -*- coding: utf-8 -*-
"""绩效归因:Barra(波动/因子收益) + Brinson(配置/现金/选择,BF) + 可交互 HTML 报告。

对外只有两个名字::

    from xxybacktest import attribute

    att = attribute(ctx)      # ctx = run_backtest(...) 的返回值
    att.summary()             # 终端结论
    att.report("x.html")      # 自包含报告

数据不用传路径:``attribute(ctx)`` 自动沿用这次回测的 ``data_path``。
不确定数据齐不齐时先跑 ``check_data()``::

    from xxybacktest.attribution import check_data
    check_data()
"""
from .api import Attribution, attribute, check_data, prune_reports

__all__ = ["attribute", "Attribution", "check_data", "prune_reports"]
