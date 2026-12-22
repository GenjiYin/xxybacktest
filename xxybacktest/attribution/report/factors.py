"""风格因子的逐日计算(纯 pandas,不碰平台数据,可离线测试)。

配对规则同 Brinson:t 日的收益由 t-1 日收盘的持仓和暴露赚来,所以 t 日用 t-1 日的权重、暴露,配 t 日的因子收益。
暴露 = Σ 权重 × 个股暴露(现金和没有暴露度的股票按 0)。单位是标准差(暴露)和小数(收益)。
"""
import numpy as np
import pandas as pd

from ..common import validate as V


def style_daily(W, BWD, X, FR, pairs, keys):
    """逐日的组合暴露、基准暴露、因子收益。

    参数
      W      {日期: Series(索引股票、值权重)}  组合权重,hold_percent,含现金所以和小于 1
      BWD    {日期: Series}                    基准权重(已按月内漂移)
      X      {日期: DataFrame(行股票、列因子)} 个股暴露度
      FR     DataFrame(行日期、列因子)         每天的因子收益(小数)
      pairs  [(prev, t)]                       相邻交易日,prev 的持仓配 t 的收益
      keys   因子列名列表
    返回 dict:dates(t 的列表)、xp、xb、fr 三张 DataFrame(行是 t,列是 keys)"""
    xp, xb, fr, dates = [], [], [], []
    for prev, t in pairs:
        if prev not in X:
            raise V.InputError(f"{prev.date()} 没有风险数据(暴露度),无法算当日的风格暴露")
        if t not in FR.index:
            raise V.InputError(f"因子收益表里没有 {t.date()} 这天")
        Xp = X[prev][keys].astype(float).fillna(0.0)
        expo = lambda w: Xp.mul(w.reindex(Xp.index).fillna(0.0), axis=0).sum()
        xp.append(expo(W.get(prev, pd.Series(dtype=float))))
        xb.append(expo(BWD[prev]))
        fr.append(FR.loc[t, keys].astype(float))
        dates.append(t)
    idx = pd.Index(dates)
    mk = lambda rows: pd.DataFrame(rows, index=idx)
    return {"dates": dates, "xp": mk(xp), "xb": mk(xb), "fr": mk(fr)}


def compound(df):
    """逐日值按列复利累乘:Π(1+x) − 1。"""
    return (1 + df).prod() - 1


def contributions(xp, xb, fr):
    """区间累计贡献(小数),两个口径各一列。
    总资产口径:每日贡献 = 组合暴露 × 因子收益
    主动口径:每日贡献 = (组合暴露 − 基准暴露) × 因子收益
    每个因子分别复利累乘,所以各因子加起来与真实累计收益不严格相等。"""
    return pd.DataFrame({"total": compound(xp * fr), "active": compound((xp - xb) * fr)})


def rank_active(xp, xb):
    """按每日主动暴露绝对值的平均,从大到小排序。返回 Series(索引因子)。"""
    return (xp - xb).abs().mean().sort_values(ascending=False)
