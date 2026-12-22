"""Brinson 归因 · 输入层:把回测持仓、基准权重、个股收益、行业归属整理成计算层要的数组。

本地版:行业归属取本地 exposure 表的 31 个申万行业哑变量,个股收益取 daily_bar 的复权价。
持仓、基准权重的读取在 common/data.py(和 barra 共用)。

【配对规则】今天的收益由"昨天收盘后的持仓"赚来,所以 t 日的归因用 t-1 日的权重、t-1 日的行业、t 日的个股收益。
"""
import numpy as np
import pandas as pd

from ..common.data import drift_bench, holdings_weights, load_index_weights, weights_on
from ..local import provider

from .calc import brinson
from .names import INDUSTRY, KEYS, UNCLASSIFIED


class ReturnData:
    """一个回测区间需要的全部输入。创建时一次性取数,之后 day() 逐日取出计算层要的数组。

    参数
      positions  回测持仓表(见 holdings_weights)
      daily      回测每日收益表,两列:date、today_return
      bench      基准指数代码,例如 "000300.SH"
      start, end 区间起止日期,字符串
      report     可选。回测报告自己的每日数据,至少有 date、benchmark_returns(报告的基准日收益)两列。
                 给了它,收益分解树的基准收益就和回测报告一致,我们用成分股重建的基准与它的差单列为"基准口径差"
    属性
      dates   有持仓的交易日列表(升序)
      cal     回测区间内所有交易日(升序),包含建仓前空仓的日子
      actual  Series,回测每天的真实收益(索引是日期)
      W, BW   持仓权重、基准权重快照
      BWD     {日期: Series},基准权重快照在两次快照之间随股价漂移后的每日权重
      bench_report  Series 或 None,回测报告的基准日收益"""

    def __init__(self, positions, daily, bench, start, end, report=None):
        self.W = holdings_weights(positions)
        self.dates = sorted(self.W)
        d = daily.copy()
        d["date"] = pd.to_datetime(d.date)
        self.actual = d.set_index("date").today_return.astype(float)
        self.BW = load_index_weights(bench, start, end)
        codes = sorted(set(positions.instrument) | set().union(*[set(s.index) for s in self.BW.values()]))
        # 行业归属:exposure 表里 31 个行业哑变量,哪一列是 1 就属于哪个行业,全 0 的放进"未分类"
        self.IND = provider.industry_map(codes, start, end)
        # 个股日收益:复权收盘价的涨跌幅。停牌日价格没变,收益是 0(用前值填充)
        self.ret = provider.stock_returns(codes, start, end)
        self.cal = [d for d in self.ret.index if d >= pd.Timestamp(start)]
        self.bench_report = None
        if report is not None:
            rp = report.copy()
            rp["date"] = pd.to_datetime(rp.date)
            self.bench_report = rp.set_index("date").benchmark_returns.astype(float)
        self.BWD = drift_bench(self.BW, self.ret, self.cal)       # 基准权重按个股涨跌漂移(共用函数)

    def day(self, prev, t):
        """取 t 日归因要的数组:用 prev(前一个交易日)收盘的权重和行业,配 t 日的个股收益。

        参数
          prev  前一个交易日,必须在 self.cal 里。prev 没有持仓(建仓前)时,组合权重全为 0
          t     当天
        返回 dict
          wp, wb  形状 (n,)    组合和基准权重
          r       形状 (n,)    t 日个股收益(缺失记 0)
          G       形状 (n, K)  行业哑变量,列顺序是 names.KEYS
          codes   形状 (n,)    股票代码"""
        wp, wb = self.W.get(prev, pd.Series(dtype=float)), self.BWD[prev]
        codes = wp.index.union(wb.index)
        ind = self.IND[prev].reindex(codes).fillna(UNCLASSIFIED)
        G = (np.asarray(ind, dtype=object)[:, None] == np.array(KEYS)[None, :]).astype(float)   # 每只股票一行,属于哪个行业哪列是 1
        r = self.ret.loc[t].reindex(codes).fillna(0.0).values
        return {"wp": wp.reindex(codes).fillna(0.0).values, "wb": wb.reindex(codes).fillna(0.0).values,
                "r": r, "G": G, "codes": np.array(codes)}


def run_period(rd, method="BHB"):
    """逐日算整个区间:对每对相邻的有持仓交易日 (prev, t),取数组、调计算层,再把日期放进结果。

    参数
      rd      ReturnData
      method  "BHB" 或 "BF"(见 calc.effects)
    返回 列表,每个交易日一个 dict(calc.brinson 的返回值加 "date"),直接交给指标层。
    说明:从回测的第二个交易日开始(第一天没有前一天)。建仓前的空仓日组合权重为 0,配置效应就是"没持仓,少赚或少亏了基准";
         建仓当天的真实收益(按开盘价成交)在指标层归入"交易及其他"。"""
    out = []
    for prev, t in zip(rd.cal[:-1], rd.cal[1:]):
        a = rd.day(prev, t)
        e = brinson(a["wp"], a["wb"], a["r"], a["G"], method)
        e["date"] = t
        out.append(e)
    return out
