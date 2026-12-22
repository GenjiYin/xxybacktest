# -*- coding: utf-8 -*-
"""本地数据读取层:把原包里对平台(`bigquant.dai` + cn_stock_* 表)的读取,
换成对用户本地数据目录下 parquet 的读取。函数名和返回形状保持一致,
上层(common/barra/brinson/report)只改 import,不改逻辑。

数据目录不写死在包内:优先用 ``attribute(ctx)`` 从回测继承来的 ``data_path``,
其次 ``XXY_DATA`` / ``XXYDB_PATH`` 环境变量,最后回落 ``./data``
(与本框架 ``Data.init_db`` / 模拟交易模块的默认值一致)。

和平台版的对应关系
  cn_stock_index_weight           -> index_weight(instrument=指数, member_code=成分股, weight)
  cn_stock_bar1d                  -> daily_bar(close × adjust_factor = 复权价)
  cn_stock_cerm1_factor_exposure  -> exposure(10 个 z_ 风格 + 31 个申万行业哑变量)
  cn_stock_cerm1_factor_return    -> factor_return(另有 country 列,见 local/factors.py 的说明)
  cn_stock_cerm1_specific_risk    -> 本地没有,用 specific_return 的 u 估(见 local/risk_model.py)
  cn_stock_cerm1_factor_covariance-> 本地没有,用 factor_return 的 EWMA 估(见 local/risk_model.py)

所有函数都走 xxydb(它就是本地 duckdb),数据根目录可以用环境变量 XXY_DATA 覆盖。
"""
from __future__ import annotations

import os
import threading
from pathlib import Path

import numpy as np
import pandas as pd

from .factors import FACTORS, INDUSTRY_KEYS, MARKET_COL, STYLE_KEYS, SW_ALIAS

_override_root = None  # set_root() 显式指定的数据根目录

_lock = threading.Lock()
_db = None
_cache: dict = {}
_tables: set | None = None


def _default_root() -> str:
    """默认数据根：init() 全局路径 > 环境变量 > ./data（运行时求值，不在 import 时固定）。"""
    try:
        from ...config import get_data_path

        p = get_data_path()
        if p:
            return p
    except Exception:
        pass
    return os.environ.get("XXY_DATA") or os.environ.get("XXYDB_PATH") or "./data"


def _data_root() -> str:
    """当前生效的数据根目录：set_root() > init() 全局路径 > 环境变量 > ./data。"""
    return _override_root if _override_root else _default_root()


def __getattr__(name):
    # 兼容旧代码 provider.DATA_ROOT：每次访问都动态解析，而不是 import 时固定
    if name == "DATA_ROOT":
        return _data_root()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def set_root(path):
    """换数据根目录(新开一个连接,清掉进程内缓存)。"""
    global _override_root, _db, _tables
    p = str(Path(path).resolve())
    if p == str(Path(_data_root()).resolve()) and _db is not None:
        return p
    with _lock:
        if _db is not None:
            try:
                _db.close()
            except Exception:
                pass
            _db = None
        _override_root = p
        _cache.clear()
        _tables = None
    return p


def db():
    """懒加载一个连接(进程内复用)。"""
    global _db
    with _lock:
        if _db is None:
            try:
                from xxydb import xxydb
            except ImportError as e:  # pragma: no cover
                raise ImportError(
                    "归因模块需要 xxydb 读取本地数据表,当前环境没有装。\n"
                    "  pip install xxydb"
                ) from e
            root = _data_root()
            if not Path(root).exists():
                raise FileNotFoundError(
                    f"归因的数据目录不存在:{root}\n"
                    f"  指定方式:attribute(ctx, data=\"你的数据目录\")、环境变量 XXY_DATA、\n"
                    f"  回测时 run_backtest(data_path=...)、或者启动时 xxybacktest.init(data_path) —— "
                    f"归因会直接沿用。")
            _db = xxydb(path=root)
        return _db


def has_table(name: str) -> bool:
    """数据目录里有没有这张表(结果按连接缓存)。"""
    global _tables
    if _tables is None:
        try:
            _tables = {str(t) for t in db().tables()}
        except Exception:
            _tables = set()
    return name in _tables


def sql(q: str) -> pd.DataFrame:
    return db().query(q).df()


def _q_window(table: str, cols: str, start, end, where: str = "") -> pd.DataFrame:
    """按日期窗口取表。start/end 含两端。"""
    a, b = str(pd.Timestamp(start).date()), str(pd.Timestamp(end).date())
    cond = f"date BETWEEN '{a}' AND '{b}'" + (f" AND {where}" if where else "")
    return sql(f"SELECT {cols} FROM {table} WHERE {cond}")


def _codes_in(codes) -> str:
    codes = sorted({str(c) for c in codes})
    return "(" + ",".join(f"'{c}'" for c in codes) + ")"


# ---------------------------------------------------------------------------------------------
# 交易日历
# ---------------------------------------------------------------------------------------------
def trading_days(start, end) -> pd.DatetimeIndex:
    a, b = str(pd.Timestamp(start).date()), str(pd.Timestamp(end).date())
    df = sql(f"SELECT date FROM trading_days WHERE date BETWEEN '{a}' AND '{b}' AND market_code = 'CN' ORDER BY date")
    return pd.DatetimeIndex(pd.to_datetime(df["date"]))


def prev_trading_day(date):
    """date 之前最近的一个交易日(不含 date 本身)。"""
    d = pd.Timestamp(date)
    a = str((d - pd.Timedelta(days=30)).date())
    b = str((d - pd.Timedelta(days=1)).date())
    df = sql(f"SELECT max(date) AS d FROM trading_days WHERE date BETWEEN '{a}' AND '{b}' AND market_code = 'CN'")
    if df.empty or pd.isna(df["d"].iloc[0]):
        raise ValueError(f"{d.date()} 之前 30 天内没有交易日")
    return pd.Timestamp(df["d"].iloc[0])


# ---------------------------------------------------------------------------------------------
# 指数成分权重
# ---------------------------------------------------------------------------------------------
def load_index_weights(index_code, start, end):
    """{日期: Series(成分股 -> 权重)}。本地表每天都有快照(权重是真实自由流通市值口径),
    不用像平台那样往前多读一个月的月度快照。"""
    key = ("idxw", index_code, str(pd.Timestamp(start).date()), str(pd.Timestamp(end).date()))
    if key in _cache:
        return _cache[key]
    df = _q_window("index_weight", "date, member_code AS code, weight", start, end,
                   where=f"instrument = '{index_code}'")
    if df.empty:
        raise ValueError(f"index_weight 里没有 {index_code} 在 {start} ~ {end} 的权重")
    df["date"] = pd.to_datetime(df["date"])
    out = {d: g.set_index("code")["weight"].astype(float) for d, g in df.groupby("date")}
    _cache[key] = out
    return out


def index_weight_range(index_code):
    """(最早日期, 最晚日期, 行数),给输入校验用。"""
    df = sql(f"SELECT min(date) AS d0, max(date) AS d1, count(*) AS n FROM index_weight WHERE instrument = '{index_code}'")
    return pd.Timestamp(df["d0"].iloc[0]), pd.Timestamp(df["d1"].iloc[0]), int(df["n"].iloc[0])


def available_indexes():
    return sql("SELECT DISTINCT instrument FROM index_weight ORDER BY instrument")["instrument"].tolist()


# ---------------------------------------------------------------------------------------------
# 个股收益(复权)
# ---------------------------------------------------------------------------------------------
def stock_returns(codes, start, end) -> pd.DataFrame:
    """交易日 × 股票 的日收益。用 close × adjust_factor 算,除权日不会出现假跌;
    停牌日用前值填充(收益 0)。区间第一天没有前收,是空值。"""
    codes = sorted({str(c) for c in codes})
    key = ("ret", tuple(codes[:3]), len(codes), str(pd.Timestamp(start).date()), str(pd.Timestamp(end).date()))
    if key in _cache:
        return _cache[key]
    df = _q_window("daily_bar", "date, instrument, close * adjust_factor AS adj", start, end,
                   where=f"instrument IN {_codes_in(codes)}")
    df["date"] = pd.to_datetime(df["date"])
    px = df.pivot(index="date", columns="instrument", values="adj").sort_index().ffill()
    ret = px.pct_change()
    _cache[key] = ret
    return ret


def adjusted_price(codes, start, end) -> pd.DataFrame:
    codes = sorted({str(c) for c in codes})
    df = _q_window("daily_bar", "date, instrument, close * adjust_factor AS adj", start, end,
                   where=f"instrument IN {_codes_in(codes)}")
    df["date"] = pd.to_datetime(df["date"])
    return df.pivot(index="date", columns="instrument", values="adj").sort_index()


# ---------------------------------------------------------------------------------------------
# 风险模型输入:暴露、因子收益、特异收益
# ---------------------------------------------------------------------------------------------
def _factor_cols() -> str:
    return ", ".join(f'"{c}"' for c in FACTORS)


def exposure(codes, start, end) -> pd.DataFrame:
    """date, instrument, 41 个因子列。没有 exposure 表时返回空表(上层降级,不抛错)。"""
    if not has_table("exposure"):
        return pd.DataFrame(columns=["date", "instrument", *FACTORS])
    df = _q_window("exposure", "date, instrument, " + _factor_cols(), start, end,
                   where=f"instrument IN {_codes_in(codes)}")
    df["date"] = pd.to_datetime(df["date"])
    return df


def _range(table):
    if not has_table(table):
        return None
    df = sql(f"SELECT min(date) AS d0, max(date) AS d1, count(*) AS n FROM {table}")
    return pd.Timestamp(df["d0"].iloc[0]), pd.Timestamp(df["d1"].iloc[0]), int(df["n"].iloc[0])


def exposure_range():
    return _range("exposure")


def factor_return_range():
    """因子收益表的起止(实测比 exposure 晚几天:2020-01-13 vs 2020-01-10)。"""
    return _range("factor_return")


def specific_return_range():
    return _range("specific_return")


def factor_return(start, end) -> pd.DataFrame:
    """行是日期、列是 41 个因子(小数)。行业因子已经并进 country(市场),见 local/factors.py。"""
    df = _q_window("factor_return", "date, " + MARKET_COL + ", " + _factor_cols(), start, end)
    df["date"] = pd.to_datetime(df["date"])
    df = df.set_index("date").sort_index()
    for c in FACTORS:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    ind = df[INDUSTRY_KEYS].add(df[MARKET_COL].astype(float), axis=0)
    out = pd.concat([df[STYLE_KEYS], ind], axis=1)[FACTORS]
    return out


def factor_return_raw(start, end) -> pd.DataFrame:
    df = _q_window("factor_return", "date, " + MARKET_COL + ", " + _factor_cols(), start, end)
    df["date"] = pd.to_datetime(df["date"])
    return df.set_index("date").sort_index()


def specific_return(start, end) -> pd.DataFrame:
    """date × instrument,值是特异收益 u。"""
    df = _q_window("specific_return", "date, instrument, u", start, end)
    df["date"] = pd.to_datetime(df["date"])
    return df.pivot(index="date", columns="instrument", values="u").sort_index()


def _sw_industry_map(codes, start, end) -> dict | None:
    """申万一级行业分类,{日期: Series(股票 -> 行业)}。没有这张表返回 None。

    表里跨了申万 2021 改版,老名字先用 SW_ALIAS 映射到新名字;映射后仍不在 31 个行业里的
    (含 ETF、未上市)统一记"未分类"——Brinson 的 G 矩阵要求每行恰好一个 1。
    """
    if not has_table("stock_industry_component"):
        return None
    df = _q_window("stock_industry_component",
                   "date, instrument, industry_level1_name AS ind", start, end,
                   where=f"instrument IN {_codes_in(codes)}")
    if df.empty:
        return {}
    df["date"] = pd.to_datetime(df["date"])
    ind = df["ind"].fillna("").replace("", "未分类").replace(SW_ALIAS)
    df["ind"] = ind.where(ind.isin(INDUSTRY_KEYS), "未分类")
    return {d: g.drop_duplicates("instrument").set_index("instrument")["ind"]
            for d, g in df.groupby("date")}


def industry_map(codes, start, end) -> dict:
    """{日期: Series(股票 -> 行业)}。

    两个口径用"取并集"的方式拼,而不是二选一:
      * ``exposure`` 的 31 个申万一级哑变量(与 Barra 因子分解的口径一致,优先);
      * ``stock_industry_component`` 的申万一级分类(两套都是申万一级,名字能对上)。

    为什么要并:早期 exposure 只覆盖 3600 只左右,小盘股常不在里面;那几天如果只用
    exposure,整份持仓会变成"未分类",配置效应就废了。反过来只有申万表、没有 exposure
    时(开源用户的常见情况),就全靠申万表。两者都没有才报错。
    """
    sw = _sw_industry_map(codes, start, end)

    if has_table("exposure"):
        df = exposure(codes, start, end)
        if not df.empty:
            dums = df[INDUSTRY_KEYS]
            ind = dums.idxmax(axis=1).where(dums.sum(axis=1) > 0, "未分类")
            df = df.assign(ind=ind.values)
            out = {}
            for d, g in df.groupby("date"):
                s = g.set_index("instrument")["ind"]
                if sw and d in sw:
                    # exposure 判成"未分类"的,用申万表补;申万表也没有的才留未分类
                    s = s.where(s != "未分类", sw[d].reindex(s.index))
                out[d] = s.fillna("未分类")
            if sw:
                for d, s in sw.items():     # exposure 整天缺的日子,用申万表兜住
                    if d not in out:
                        out[d] = s
            return out

    if sw:
        return sw

    raise ValueError(
        "Brinson 归因需要行业分类,但数据目录里既没有 exposure 也没有 "
        "stock_industry_component 表。\n"
        "  行业表是必须的:配置效应 = (行业权重 - 基准行业权重) × 行业收益。\n"
        "  补一张任选其一即可:exposure(含 31 个申万一级哑变量)、"
        "stock_industry_component(date/instrument/industry_level1_name)。\n"
        f"  当前数据目录:{_data_root()}")
