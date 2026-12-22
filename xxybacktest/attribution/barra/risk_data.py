"""波动归因 · 输入层:把暴露度、因子协方差、特异风险、因子收益读进内存,再整理成计算层要的数组。

本地版:数据来自 attribute() 定位的数据目录(默认沿用回测的 data_path)里的
exposure / factor_return / specific_return,
其中平台才有的两张表(因子协方差、特异风险)由 local/risk_model.py 的 EWMA 估出来。
因子个数不写死,从 local/factors.py 的清单取(10 风格 + 31 行业 = 41)。
"""
import numpy as np
import pandas as pd

from ..local import provider, risk_model
from ..local.factors import FACTORS

from .calc import annualize_cov, factor_attr


class RiskData:
    """一次把三张风险表读进内存:暴露度、因子协方差、特异风险。

    参数
      codes       要读的股票代码列表(组合持过的、基准成分的并集)
      start, end  日期范围
      fix_cov     保留参数以兼容原签名。本地协方差已经是年化方差口径(×252),
                  不需要再乘 √252,传什么都不会再缩放。
    属性
      factors  因子名列表(41 个)
      F        {日期: (k,k) 年化协方差}
      X        {日期: DataFrame},行是股票、列是因子,值是暴露
      S        {日期: Series},索引是股票、值是特异风险(年化标准差)
      FR       DataFrame,行是日期、列是因子,值是当天的因子收益(行业已并入市场)
    """

    def __init__(self, codes, start, end, fix_cov=True):
        rt = risk_model.tables()
        self.factors = list(FACTORS)
        self.fix_cov = False                     # 本地口径已经是年化,记录一下,别让人误以为还要修

        e = provider.exposure(codes, start, end)
        e["date"] = pd.to_datetime(e["date"])
        self.X = {d: g.set_index("instrument")[self.factors].astype(float) for d, g in e.groupby("date")}

        self.F, self.S = {}, {}
        for d in self.X:
            try:
                self.F[d] = rt.F(d)
                self.S[d] = rt.S(d)
            except KeyError:
                continue                          # 早期日期没有足够历史 -> 让 api 层的缺数据检查报错

        fr = provider.factor_return(start, end)
        self.FR = fr.reindex(columns=self.factors)

    def arrays(self, date, p, b):
        """取某一天,整理成计算层(run_risk)要的数组。

        参数
          date  哪一天
          p     这天的组合权重 Series(索引股票代码),来自 holdings_weights
          b     这天的基准权重 Series(索引股票代码),来自 weights_on
        返回 dict,所有数组的股票顺序一致:
          codes  (n,)    股票代码(组合和基准的并集,排好序)
          p, b   (n,)    组合权重、基准权重,对方没有的填 0
          X      (n,k)   暴露度,缺数据的行是 NaN(由计算层处理)
          s      (n,)    特异风险,缺数据是 NaN
          F      (k,k)   年化协方差"""
        d = pd.Timestamp(date)
        codes = sorted(set(p.index) | set(b.index))
        return {"codes": np.array(codes), "p": p.reindex(codes).fillna(0).values, "b": b.reindex(codes).fillna(0).values,
                "X": self.X[d].reindex(codes).values, "s": self.S[d].reindex(codes).values, "F": self.F[d]}


def factor_attr_days(RD, ret, W, BWD, cal):
    """逐日做因子收益归因。

    参数
      RD   RiskData(要有 X 和 FR)
      ret  stock_returns 的返回值
      W    holdings_weights 的返回值(组合权重快照)
      BWD  drift_bench 的返回值(每天的基准权重)
      cal  交易日列表(升序),相邻两天配成一对 (前一天, 当天)
    返回 (results, dates):results 是每天一个 calc.factor_attr 的返回值,dates 是对应的日期字符串。
    没有暴露度的股票(例如新股)暴露按 0 算,它的整段收益记入选择效应。建仓前没有持仓的日子,组合权重全为 0。"""
    results, dates = [], []
    for prev, t in zip(cal[:-1], cal[1:]):
        wp, wb = W.get(prev, pd.Series(dtype=float)), BWD[prev]
        codes = wp.index.union(wb.index)
        X = np.nan_to_num(RD.X[prev].reindex(codes).values.astype(float))
        r = ret.loc[t].reindex(codes).fillna(0.0).values
        results.append(factor_attr(wp.reindex(codes).fillna(0.0).values, wb.reindex(codes).fillna(0.0).values,
                                   X, RD.FR.loc[t].values.astype(float), r))
        dates.append(str(t.date()))
    return results, dates
