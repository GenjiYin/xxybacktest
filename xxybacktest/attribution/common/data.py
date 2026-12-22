"""共用输入层:把回测持仓整理成"每天一份权重",并读取基准权重、个股收益。
(本地版)原版从平台 cn_stock_* 表读,这里改成读 attribute() 定位的数据目录(parquet),
函数名和返回形状不变,计算层不用改。

【配对规则】今天的收益由"昨天收盘后的持仓"赚来,所以 t 日的归因用 t-1 日的权重和暴露,配 t 日的个股收益(见 stock_returns)。
"""
import numpy as np
import pandas as pd

from ..local import provider


def load_index_weights(index_code, start, end):
    """读某个指数的成分权重。

    参数
      index_code  指数代码,例如 "000300.SH"(沪深300)、"000905.SH"(中证500)、"000852.SH"(中证1000)
      start, end  需要覆盖的日期范围,字符串 "2026-05-06" 或日期都行
    返回 {日期: Series},每个 Series 的索引是成分股代码、值是权重(小数,全部加起来约等于 1)。
    说明:本地 index_weight 表每个交易日都有快照,权重是真实自由流通市值口径(不再是月内近似值)。"""
    return provider.load_index_weights(index_code, start, end)


def weights_on(snaps, date):
    """从 load_index_weights 的结果里,取不晚于 date 的最近一期权重。

    参数
      snaps  load_index_weights 的返回值({日期: 权重 Series})
      date   要查哪天,字符串或日期
    返回 一个 Series(索引是股票代码,值是权重)。"""
    return snaps[max(k for k in snaps if k <= pd.Timestamp(date))]


def holdings_weights(positions):
    """把回测的持仓表整理成"每天一份权重"。

    参数
      positions  持仓表,每天每只持仓一行。用到四列:
                 date 日期、instrument 股票代码、current_qty 持有数量、hold_percent 权重
    返回 {日期: Series},Series 的索引是股票代码、值是权重(hold_percent)。
    说明:hold_percent 的分母是总净值(含现金),所以每天权重之和小于 1,差额就是现金,现金暴露按 0 处理。
         current_qty 为 0 的行是"卖出当天的残留",要过滤掉。"""
    pos = positions[positions.current_qty > 0].copy()
    pos["date"] = pd.to_datetime(pos.date)
    return {d: g.set_index("instrument").hold_percent for d, g in pos.groupby("date")}


def stock_returns(codes, start, end):
    """个股日收益表。

    参数
      codes       股票代码列表
      start, end  日期范围
    返回 DataFrame:行是交易日、列是股票,值是**复权**收盘价的日涨跌幅(close × adjust_factor)。
    停牌日价格没变,收益是 0(用前值填充)。区间第一天没有前一天的价格,收益是空值,所以归因从第二个交易日开始。"""
    return provider.stock_returns(codes, start, end)


def drift_bench(BW, ret, cal):
    """基准权重每天更新一次,月内(或两次快照之间)按个股涨跌让权重漂移:
    每天权重 = 前一天权重 × (1 + 个股收益),再归一。快照换新的那天重置。

    参数
      BW   load_index_weights 的返回值
      ret  stock_returns 的返回值
      cal  要算的交易日列表(升序)
    返回 {日期: Series},值是这天收盘后的基准权重。"""
    out, w, last = {}, None, None
    for d in cal:
        snap = weights_on(BW, d)
        if last is None or not (snap.index.equals(last.index) and np.allclose(snap.values, last.values)):
            w = snap / snap.sum()
        else:
            w = w * (1 + ret.loc[d].reindex(w.index).fillna(0.0))
            w = w / w.sum()
        out[d], last = w, snap
    return out


def prev_trading_day(date):
    """某天之前最近的一个交易日。返回 Timestamp。
    用途:归因是"昨天收盘的持仓配今天的收益",所以区间要从建仓日的前一个交易日开始,建仓当天的收益才会算进去。"""
    return provider.prev_trading_day(date)
