# -*- coding: utf-8 -*-
"""把本地回测/模拟盘的结果整成归因要的三张表:positions、daily、report。

原包是从大平台的 perf 对象取(common/perf.py)。本地的对应物有两个来源:

  1. 模拟账户(现成的):data/simulation_results/accounts/<account_id>/
       positions.parquet     date, instrument, volume, ratio, ...
       daily_values.parquet  date, nav, daily_return
  2. 直接给持仓表 + 每日收益表(自己跑完回测后传进来,用 from_frames)

基准日收益一律从 data/index_bar 的收盘价算,和回测报告里的基准同源。
"""
from __future__ import annotations

import os

import pandas as pd

from . import provider

def acc_dir() -> str:
    """模拟账户目录。必须现算,不能在 import 时固定——数据根是运行时才确定的。"""
    return os.path.join(provider.DATA_ROOT, "simulation_results", "accounts")


def list_accounts() -> pd.DataFrame:
    """模拟账户清单:account_id、名称、创建时间、起止日期、持仓天数。"""
    base = acc_dir()
    meta = os.path.join(provider.DATA_ROOT, "simulation_accounts", "data.parquet")
    rows = []
    if not os.path.isdir(base):
        return pd.DataFrame(columns=["account_id", "持仓天数", "起", "止"])
    for d in sorted(os.listdir(base)):
        p = os.path.join(base, d, "positions.parquet")
        if not os.path.exists(p):
            continue
        pos = pd.read_parquet(p, columns=["date"])
        rows.append({"account_id": d, "持仓天数": pos["date"].nunique(),
                     "起": str(pd.to_datetime(pos["date"]).min().date()),
                     "止": str(pd.to_datetime(pos["date"]).max().date())})
    out = pd.DataFrame(rows)
    if os.path.exists(meta):
        m = pd.read_parquet(meta)[["account_id", "name", "created_at"]]
        m["created_at"] = pd.to_datetime(m["created_at"]).dt.strftime("%Y-%m-%d")
        out = out.merge(m, on="account_id", how="left")
    return out[["account_id", "name", "created_at", "起", "止", "持仓天数"]]


def benchmark_returns(benchmark, start, end) -> pd.DataFrame:
    """基准日收益(收盘价涨跌幅)。"""
    a, b = str(pd.Timestamp(start).date()), str(pd.Timestamp(end).date())
    df = provider.sql(
        f"SELECT date, close FROM index_bar WHERE instrument = '{benchmark}' "
        f"AND date BETWEEN '{a}' AND '{b}' ORDER BY date")
    if df.empty:
        raise ValueError(f"index_bar 里没有 {benchmark} 的行情")
    df["date"] = pd.to_datetime(df["date"])
    s = df.set_index("date")["close"].astype(float)
    return pd.DataFrame({"date": s.index, "benchmark_returns": s.pct_change().values})


def from_account(account_id, benchmark="000300.SH", start=None, end=None):
    """从模拟账户目录读三张表。返回 dict(positions, daily, report, nav)。

    positions  date / instrument / current_qty / hold_percent(=ratio,占总净值)
    daily      date / today_return(=daily_return)
    report     date / benchmark_returns
    nav        账户净值曲线(只用来和归因结果对照)
    """
    base = os.path.join(acc_dir(), account_id)
    if not os.path.isdir(base):
        others = []
        if os.path.isdir(acc_dir()):
            others = sorted(os.listdir(acc_dir()))[:3]
        raise FileNotFoundError(
            f"没有这个账户目录:{base}\n"
            f"  当前数据目录是 {provider.DATA_ROOT},模拟账户存在它下面的 "
            f"simulation_results/accounts/。\n"
            f"  如果账户在别处:attribute(..., data=\"你的数据目录\") 或设环境变量 XXY_DATA / XXYDB_PATH。"
            + (f"\n  这个目录下现有的账户:{', '.join(others)}" if others else ""))
    pos = pd.read_parquet(os.path.join(base, "positions.parquet"))
    dv = pd.read_parquet(os.path.join(base, "daily_values.parquet"))

    pos = pd.DataFrame({
        "date": pd.to_datetime(pos["date"]),
        "instrument": pos["instrument"].astype(str),
        "current_qty": pd.to_numeric(pos["volume"], errors="coerce"),
        "hold_percent": pd.to_numeric(pos["ratio"], errors="coerce"),
    })
    dv = dv.copy()
    dv["date"] = pd.to_datetime(dv["date"])
    dv = dv.sort_values("date")
    nav = dv.set_index("date")["nav"].astype(float)
    daily = pd.DataFrame({"date": dv["date"].values, "today_return": dv["daily_return"].astype(float).values})

    if start is not None:
        pos = pos[pos["date"] >= pd.Timestamp(start)]
        daily = daily[daily["date"] >= pd.Timestamp(start)]
    if end is not None:
        pos = pos[pos["date"] <= pd.Timestamp(end)]
        daily = daily[daily["date"] <= pd.Timestamp(end)]

    lo, hi = pos["date"].min(), pos["date"].max()
    report = benchmark_returns(benchmark, lo, hi)
    return {"positions": pos, "daily": daily, "report": report, "nav": nav}


def from_frames(positions, daily, benchmark="000300.SH"):
    """自己跑完回测后直接用:positions 要 date/instrument/current_qty/hold_percent,
    daily 要 date/today_return。基准日收益自动从 index_bar 取。"""
    pos = positions.copy()
    pos["date"] = pd.to_datetime(pos["date"])
    dly = daily.copy()
    dly["date"] = pd.to_datetime(dly["date"])
    rep = benchmark_returns(benchmark, pos["date"].min(), pos["date"].max())
    return {"positions": pos, "daily": dly, "report": rep, "nav": None}


def from_performance(performance, benchmark="000300.SH"):
    """接 xxybacktest 的 performance 对象(run_backtest / 模拟盘返回的 ctx.performance)。

    用到它自带的 position_snapshots(date/instrument/volume/ratio)、returns、
    bench_returns(没有就用 index_bar 现算)。这样把 xxybacktest 换成这套归因时,
    策略那边只要把 `perf` 传进来。
    """
    get = performance.get if hasattr(performance, "get") else (lambda k: getattr(performance, k, None))
    snaps = get("position_snapshots")
    if snaps is None:
        raise ValueError("performance 里没有 position_snapshots")
    snaps = pd.DataFrame(snaps)
    pos = pd.DataFrame({
        "date": pd.to_datetime(snaps["date"]),
        "instrument": snaps["instrument"].astype(str),
        "current_qty": pd.to_numeric(snaps["volume"], errors="coerce"),
        "hold_percent": pd.to_numeric(snaps["ratio"], errors="coerce"),
    })
    ret = get("returns")
    if ret is None:
        raise ValueError("performance 里没有 returns(每日收益)")
    ret = pd.Series(ret).astype(float)
    ret.index = pd.to_datetime(ret.index)
    daily = pd.DataFrame({"date": ret.index, "today_return": ret.values}).dropna()

    bench = get("bench_returns")
    if bench is not None and len(bench):
        bench = pd.Series(bench).astype(float)
        bench.index = pd.to_datetime(bench.index)
        rep = pd.DataFrame({"date": bench.index, "benchmark_returns": bench.values})
    else:
        rep = benchmark_returns(benchmark, pos["date"].min(), pos["date"].max())
    return {"positions": pos, "daily": daily, "report": rep, "nav": None}


def exposure_coverage(positions, sample=6):
    """持仓里有多少权重在 exposure 表里有因子暴露。

    返回 dict:按日平均覆盖率、最差一天的覆盖率、没被覆盖的标的及权重。
    ETF / LOF / 货币基金没有 Barra 暴露,这部分权重进不了因子分解,
    只做 Brinson(配置+选择)是成立的,做波动归因就不成立。"""
    codes = sorted(positions["instrument"].unique())
    lo, hi = positions["date"].min(), positions["date"].max()
    if not provider.has_table("exposure"):
        # 没有风险模型数据:覆盖率记 0,让上层只跑 Brinson(开源用户的默认情况)
        w = positions.groupby("instrument")["hold_percent"].sum()
        return {"平均覆盖": 0.0, "最差日覆盖": 0.0, "未覆盖标的": codes,
                "未覆盖权重": 1.0 if w.sum() else 0.0}
    df = provider.exposure(codes, lo, hi)
    have = set(df["instrument"])
    by_date = {d: set(g["instrument"]) for d, g in df.groupby("date")}
    w = positions.groupby("instrument")["hold_percent"].sum()
    miss = [c for c in codes if c not in have]
    per_day = []
    for d, g in positions.groupby("date"):
        tot = g["hold_percent"].sum()
        if tot <= 0:
            continue
        ok = g[g["instrument"].isin(by_date.get(d, set()))]["hold_percent"].sum()
        per_day.append(ok / tot)
    per_day = pd.Series(per_day)
    return {"平均覆盖": float(per_day.mean()) if len(per_day) else 0.0,
            "最差日覆盖": float(per_day.min()) if len(per_day) else 0.0,
            "未覆盖标的": miss, "未覆盖权重": float(w[miss].sum() / w.sum()) if len(miss) else 0.0}

