# -*- coding: utf-8 -*-
"""本地风险模型:补齐原包依赖平台 cerm1、而本地数据里没有的两张表。

  因子协方差 F   cn_stock_cerm1_factor_covariance  -> 用 factor_return 的 EWMA 估
  个股特异风险 s cn_stock_cerm1_specific_risk      -> 用 specific_return 的 u 的 EWMA 标准差估

估计口径(和 Barra 的常规做法一致,也和原包「风险是事前预测」的说法对齐):
  · 因子协方差:用 t 日**之前** 252 个交易日的因子收益(不含 t 当天),半衰期 90 天,
    权重 w_j = 0.5^(lag/90) 归一化,cov = Σ w_j f_j f_jᵀ × 252(年化,方差口径);
    不做去均值(Barra 的因子协方差按 E[ffᵀ] 算)。算完做一次特征值截断,保证半正定。
  · 特异风险:同样 90 天半衰期、252 天窗口,对 u 做 EWMA 标准差 × √252(年化,标准差口径)。
    历史不足 40 天的股票,用当天截面中位数补(记为填补,数量写进 meta);
    不补的话新股整只票的特异风险会缺,组合波动率被系统性低估。

结果缓存在 cache/ 下,第一次约 10 秒,之后直接读。
"""
from __future__ import annotations

import json
import os

import numpy as np
import pandas as pd

from . import provider
from .factors import FACTORS

CACHE = os.environ.get("XXY_ATTRIB_CACHE") or os.path.join(
    os.path.expanduser("~"), ".xxybacktest", "cache")
COV_NPZ = os.path.join(CACHE, "factor_cov.npz")
SRISK_FILL_PQ = os.path.join(CACHE, "specific_risk_filled.parquet")
META_JSON = os.path.join(CACHE, "risk_meta.json")

HALFLIFE = 90          # 半衰期(交易日)
WINDOW = 252           # 回看窗口(交易日)
MIN_OBS = 40           # 特异风险最少观测天数
SQRT252 = np.sqrt(252.0)


def _ewma_weights(n):
    lag = np.arange(n)[::-1]           # 最后一行的 lag = 0(最近)
    w = 0.5 ** (lag / HALFLIFE)
    return w / w.sum()


def _psd(cov):
    """特征值截断:负特征值置 0 再重建,保证 xᵀFx ≥ 0。"""
    vals, vecs = np.linalg.eigh(cov)
    if vals.min() >= 0:
        return cov
    vals = np.clip(vals, 0.0, None)
    return (vecs * vals) @ vecs.T


def build(force=False, start="2020-01-01", end=None):
    """把两张缺失的风险表估出来并落盘。返回 (cov 字典, 特异风险 DataFrame)。"""
    os.makedirs(CACHE, exist_ok=True)
    if not force and os.path.exists(COV_NPZ) and os.path.exists(SRISK_FILL_PQ):
        return load()

    end = end or pd.Timestamp.today().strftime("%Y-%m-%d")
    fr = provider.factor_return(start, end)[FACTORS]
    T, K = fr.shape
    print(f"[risk] 因子收益 {T} 天 × {K} 个因子,估 EWMA 协方差(窗口 {WINDOW}、半衰期 {HALFLIFE})…")

    X = fr.values.astype(np.float64)
    cov = {}
    for i, d in enumerate(fr.index):
        lo = max(0, i - WINDOW)
        seg = X[lo:i]                       # 严格用 t 之前的数据,不用当天
        if len(seg) < 20:
            continue
        w = _ewma_weights(len(seg))
        c = (seg * w[:, None]).T @ seg * 252.0
        cov[int(pd.Timestamp(d).strftime("%Y%m%d"))] = _psd(c).astype(np.float32)
    np.savez_compressed(COV_NPZ, **{str(k): v for k, v in cov.items()})
    print(f"[risk] 协方差 {len(cov)} 个交易日 -> {COV_NPZ}")

    u = provider.specific_return(start, end)
    print(f"[risk] 特异收益 {u.shape[0]} 天 × {u.shape[1]} 只,估 EWMA 标准差…")
    sd = u.ewm(halflife=HALFLIFE, min_periods=MIN_OBS).std() * SQRT252
    sd.index.name = "date"

    # 新股/长期停牌:历史不够 40 天 -> 用当天截面中位数补
    med = sd.median(axis=1)
    filled = sd.apply(lambda row: row.fillna(med.get(row.name, np.nan)), axis=1)
    filled = filled.ffill()
    miss = float(sd.isna().values.mean())
    filled.astype("float32").to_parquet(SRISK_FILL_PQ)
    with open(META_JSON, "w", encoding="utf-8") as f:
        json.dump({"天": int(sd.shape[0]), "股票": int(sd.shape[1]), "原始缺失比例": miss,
                   "半衰期": HALFLIFE, "窗口": WINDOW, "最少观测": MIN_OBS}, f, ensure_ascii=False, indent=1)
    print(f"[risk] 特异风险 {sd.shape[0]} 天 × {sd.shape[1]} 只,原始缺失 {miss:.1%},已按当日截面中位数补")
    return cov, filled


def load():
    z = np.load(COV_NPZ)
    cov = {int(k): z[k] for k in z.files}
    return cov, pd.read_parquet(SRISK_FILL_PQ)


class RiskTables:
    """给 barra/risk_data.py 用的容器:cov[YYYYMMDD] + 特异风险矩阵(按日期/股票取)。"""

    def __init__(self, force=False):
        self.cov, self.srisk = build(force=force)
        self.srisk.index = pd.to_datetime(self.srisk.index)

    def F(self, date):
        key = int(pd.Timestamp(date).strftime("%Y%m%d"))
        if key not in self.cov:
            raise KeyError(f"{pd.Timestamp(date).date()} 没有因子协方差(历史不足 20 天)")
        return self.cov[key].astype(np.float64)

    def S(self, date):
        d = pd.Timestamp(date)
        if d not in self.srisk.index:
            raise KeyError(f"{pd.Timestamp(d).date()} 没有特异风险")
        return self.srisk.loc[d]


_TABLES = None


def tables(force=False) -> RiskTables:
    global _TABLES
    if _TABLES is None:
        _TABLES = RiskTables(force=force)
    return _TABLES
