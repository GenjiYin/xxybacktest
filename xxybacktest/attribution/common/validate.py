"""输入校验。不合法就报错(InputError),错误信息写明哪里不对、怎么改。校验分两层:
  纯数据检查(check_positions、check_dates):不读库,可以离线测;
  数据检查(check_benchmark、check_data_range):要读本地 parquet(原来是平台表)。

本地版:数据起点从各表实际的最早日期取(不再写死 2020-01-02),而且分两套:
Barra 看风险表,Brinson 看日线/指数权重/行业表——后者通常早一年,不该被前者的晚起点拖住。
"""
import re

import pandas as pd

from ..local import provider

_floor_cache: dict = {}


def data_start(kind="exposure"):
    """这类归因能用的最早日期。

    kind="exposure"  Barra 要的 exposure 能用的起点(因子收益/特异收益另算,由上层取最晚)
    kind="brinson"   Brinson 要的 daily_bar / index_weight / 行业表能用的起点

    按 (kind, 数据根) 缓存:换了数据目录会自然失效,不会拿到上一个目录的日期。
    """
    key = (kind, str(provider.DATA_ROOT))
    if key in _floor_cache:
        return _floor_cache[key]

    if kind == "exposure":
        r = provider._range("exposure")
        d = pd.Timestamp(r[0]) if (r and r[2]) else pd.Timestamp("2020-01-02")
    else:
        parts = []
        for t in ("daily_bar", "index_weight"):              # 收益与基准权重:必需
            r = provider._range(t)
            if r and r[2]:
                parts.append(pd.Timestamp(r[0]))
        ind = []                                             # 行业:两张表谁早用谁(实现里会合并)
        for t in ("stock_industry_component", "exposure"):
            r = provider._range(t)
            if r and r[2]:
                ind.append(pd.Timestamp(r[0]))
        if ind:
            parts.append(min(ind))
        d = max(parts) if parts else pd.Timestamp("2020-01-02")

    _floor_cache[key] = d
    return d
LEVERAGE_TOL = 1.01                          # 单日权重之和超过它就当作加杠杆,杠杆没测过,报错
NEED_COLS = ("date", "instrument", "current_qty", "hold_percent")


class InputError(ValueError):
    """输入不合法。"""


def _ts(x, name):
    try:
        return pd.Timestamp(x)
    except Exception as e:
        raise InputError(f"{name} 不是日期:{x!r}") from e


def check_positions(positions):
    """检查回测持仓表。通过则返回整理后的副本(date 转成时间戳),不通过报 InputError。
    要求:是 DataFrame、有 date / instrument / current_qty / hold_percent 四列、不为空、hold_percent 是数、没有负权重(不支持做空)、
    每天权重之和不超过 1(杠杆没测过)。current_qty = 0 的行不参与检查(卖出当天的残留)。"""
    if not isinstance(positions, pd.DataFrame):
        raise InputError(f"positions 必须是 DataFrame(回测结果 perf.result.positions),收到 {type(positions).__name__}")
    miss = [c for c in NEED_COLS if c not in positions.columns]
    if miss:
        raise InputError(f"positions 缺少列 {miss};需要 {list(NEED_COLS)}")
    if positions.empty:
        raise InputError("positions 是空表:回测没有持仓")
    p = positions[list(NEED_COLS)].copy()
    p["date"] = pd.to_datetime(p["date"])
    p["hold_percent"] = pd.to_numeric(p["hold_percent"], errors="coerce")
    p["current_qty"] = pd.to_numeric(p["current_qty"], errors="coerce")
    live = p[p["current_qty"] > 0]
    if live.empty:
        raise InputError("positions 里没有 current_qty > 0 的行:回测全程空仓,没有可归因的持仓")
    if live["hold_percent"].isna().any() or live["instrument"].isna().any():
        raise InputError("positions 里持仓行的 hold_percent 或 instrument 有空值")
    if live.duplicated(["date", "instrument"]).any():
        raise InputError("positions 里同一天同一只股票出现多行")
    if (live["hold_percent"] < 0).any():
        raise InputError("positions 里有负的 hold_percent:不支持做空(股票账户不能卖空)")
    day_sum = live.groupby("date")["hold_percent"].sum()
    if (day_sum > LEVERAGE_TOL).any():
        d = day_sum.idxmax()
        raise InputError(f"{d.date()} 的权重之和是 {day_sum.max():.3f},超过 1:加杠杆的组合没测过,暂不支持")
    return p


def check_dates(positions, start, end, floor=None, floor_name="风险数据"):
    """检查起止日期,返回 (start, end, 警告列表)。start、end 可以是 None(用持仓的第一天和最后一天)。
    要求:start 不早于数据起点、start < end、区间内有持仓。positions 必须是 check_positions 的返回值。

    floor 由调用方给(Barra 传 data_start("exposure"),Brinson 传 data_start("brinson")),
    这样同一个函数不会被"Barra 晚两年的起点"绑住。"""
    if floor is None:
        floor = data_start("exposure")
    live = positions[positions["current_qty"] > 0]
    s = _ts(start, "start") if start is not None else live["date"].min()
    e = _ts(end, "end") if end is not None else live["date"].max()
    if s < floor:
        src = "start" if start is not None else "持仓的第一天"
        raise InputError(f"{src} {s.date()} 早于{floor_name}起点 {floor.date()}。回测从更早开始的话,调用时传 start=\"{floor.date()}\","
                         "归因只算这一天以后的部分(这一天的收益不计入,从下一个交易日起算)")
    if s >= e:
        raise InputError(f"start {s.date()} 必须早于 end {e.date()}")
    inside = live[(live["date"] >= s) & (live["date"] <= e)]
    if inside.empty:
        raise InputError(f"{s.date()} 到 {e.date()} 之间没有持仓;持仓的日期范围是 {live['date'].min().date()} 到 {live['date'].max().date()}")
    warns = []
    first = live["date"].min()
    if first > s + pd.Timedelta(days=10):
        warns.append(f"持仓从 {first.date()} 才开始,比 start {s.date()} 晚了 {(first - s).days} 天;"
                     "如果是回测报告文件把持仓表截断过(只留最近 3000 行),请直接用 perf.result.positions")
    return s, e, warns


def check_code(benchmark):
    """基准代码只能是字母、数字和点(例如 000300.SH),会被放进 SQL,所以先过滤。"""
    if not isinstance(benchmark, str) or not re.fullmatch(r"[0-9A-Za-z.]{3,20}", benchmark):
        raise InputError(f"benchmark 必须是指数代码,例如 '000300.SH',收到 {benchmark!r}")


def check_benchmark(benchmark, start, end, query=None):
    """检查基准:指数权重表里有它,并且权重数据覆盖 [start, end]。
    参数 query 是可选的取数函数(sql, a, b) -> DataFrame(d0, d1, n),本地版默认不传,
    直接读 index_weight;传了就用传进来的那个(离线测试/换数据源时用)。
    表里没有、或区间超出它的数据范围,都报 InputError,并写明数据的起止日期。"""
    check_code(benchmark)
    if query is not None:
        df = query(f"SELECT min(date) AS d0, max(date) AS d1, count(*) AS n FROM cn_stock_index_weight "
                   f"WHERE instrument = '{benchmark}'", "2000-01-01", str(pd.Timestamp.today().date()))
        n = int(df["n"].iloc[0])
        if n == 0:
            raise InputError(f"基准 {benchmark} 不在指数权重表里;可用 SELECT DISTINCT instrument 查有哪些指数")
        d0, d1 = pd.Timestamp(df["d0"].iloc[0]), pd.Timestamp(df["d1"].iloc[0])
    else:
        try:
            d0, d1, n = provider.index_weight_range(benchmark)
        except Exception as e:
            raise InputError(f"读 index_weight 失败:{e}") from e
        if n == 0:
            raise InputError(f"基准 {benchmark} 不在指数权重表里;可用 {provider.available_indexes()[:20]} 等")
    if start < d0:
        raise InputError(f"基准 {benchmark} 的权重数据从 {d0.date()} 才开始,start {start.date()} 太早")
    if end > d1 + pd.Timedelta(days=45):
        raise InputError(f"基准 {benchmark} 的权重数据到 {d1.date()} 为止,end {end.date()} 超出")


def check_data_range(end, table="exposure", query=None):
    """检查数据覆盖到 end。

    table 指定用哪张表的最新日期做上限:Barra 用 exposure,Brinson 用 index_weight
    (Brinson 不依赖风险表,不该被后者晚两年的起点或缺失卡住)。
    参数 query 同 check_benchmark,可选的取数函数;表不存在就直接放行,让缺表在用到时再说。
    """
    if query is not None:
        d1 = pd.Timestamp(query("SELECT max(date) AS d1", "2020-01-01", str(pd.Timestamp.today().date()))["d1"].iloc[0])
    else:
        r = provider._range(table)
        if not r or not r[2]:
            return
        d1 = pd.Timestamp(r[1])
    if end > d1:
        raise InputError(f"{table} 只到 {d1.date()},end {end.date()} 超出;请把 end 改到 {d1.date()} 之前")
