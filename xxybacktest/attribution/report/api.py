"""报告 · 入口函数。一行调用:从回测持仓算出全部指标,返回可以显示、可以出文字的报告对象。需要平台数据,在 AIStudio 上运行。

    from report import run_report
    rep = run_report(perf, "000300.SH", strategy="我的策略")    # perf 是 bigtrader.run 的返回值;也可以直接传 perf.result.positions
    rep.show()                  # notebook 里显示图和每图一句解读
    rep.explain()               # 只要文字
    rep.save("归因报告.html")
    rep.warnings                # 计算中的警告
    rep.inputs, rep.meta        # 画图用的指标表和说明
"""
import pandas as pd

from .inputs import build_inputs
from .report import AttrReport


def run_report(perf, benchmark="000300.SH", *, strategy=None, month_days=30, thresholds=None, **kw):
    """参数
      perf         回测结果(要有 .result.positions),或持仓表 DataFrame(date、instrument、current_qty、hold_percent)
      benchmark    基准指数代码,cn_stock_index_weight 里有的都能用
      strategy     策略名,用于标题和图名;默认 None,显示为"组合"
      month_days   「最近一段」的自然日数,默认 30
      thresholds   覆盖解读用的阈值,见 report.text.THRESHOLDS
      kw           传给 build_inputs:risk_window_days、yearly_note、bench_name、method(Brinson 口径,默认 BF)
    返回 AttrReport。"""
    positions = perf if isinstance(perf, pd.DataFrame) else perf.result.positions
    inputs, meta, warns = build_inputs(positions, benchmark, strategy=strategy, month_days=month_days, **kw)
    rep = AttrReport(inputs, meta, thresholds)
    rep.inputs, rep.meta, rep.warnings = inputs, meta, warns
    return rep
