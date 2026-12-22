"""报告的输入层:从回测持仓一路算到展示层要的指标表。需要平台数据,在 AIStudio 上运行。

    inputs, meta, warns = build_inputs(positions, "000300.SH")

分三块,每块都复用封装里已有的计算:
  风险页(因子暴露、CR、MCR、波动率)  barra.run_barra_attribution,只取最后一段区间(默认 45 个自然日),因为页面只看最新一个截面
  风格因子的暴露、收益、贡献(最近一段)  cerm1 暴露度和因子收益表 × 每天前一日收盘的组合权重、基准权重(report.factors),窗口和 Brinson 的最近一段相同
  Brinson(最近一段、分年度)           brinson.ReturnData + report.periods(逐日 BF(默认)或 BHB,GRAP 连接)
"""
import pandas as pd

from ..barra import run_barra_attribution
from ..barra.names import FACTOR_CN, INDUSTRY, STYLE_KEYS
from ..brinson.return_data import ReturnData
from ..common import validate as V
from ..local import provider
from .factors import compound, contributions, style_daily
from .periods import daily_bf, month_tables, recent_window, yearly_table

BENCH_NAMES = {"000300.SH": "沪深300", "000905.SH": "中证500", "000852.SH": "中证1000", "000016.SH": "上证50", "932000.CSI": "中证2000"}
BASIS_NOTE = ("口径:这里的主动收益 = 重建的组合收益 − 重建的基准收益。"
              "组合收益由前一交易日收盘持仓乘当日个股收益算出,不含手续费、印花税、滑点,也不是次日开盘成交价;"
              "基准收益由成分股权重重建,月内权重随个股涨跌漂移。"
              "因此与回测报告的收益、指数实际收益都有差距,各项之和不能与回测的超额逐项对账。")
YEARLY_NOTE = None                      # 口径说明在页面 Brinson 一栏的「口径说明」里显示一次,分年度默认不再重复


def window_factors(rd, items):
    """最近一段里每天的风格因子暴露(组合、基准)和因子收益。items 是 recent_window 的结果(逐日 BF),rd 是 ReturnData。
    t 日用 t-1 日收盘的权重和暴露,配 t 日的因子收益。返回 factors.style_daily 的 dict(列是 STYLE_KEYS)。"""
    ts = [d["date"] for d in items]
    pairs = [(rd.cal[rd.cal.index(t) - 1], t) for t in ts]
    prevs = [p for p, _ in pairs]
    codes = sorted(set().union(*[set(rd.W.get(p, pd.Series(dtype=float)).index) | set(rd.BWD[p].index) for p in prevs]))
    a, b = str(prevs[0].date()), str(ts[-1].date())
    ex = provider.exposure(codes, a, b)
    ex["date"] = pd.to_datetime(ex["date"])
    X = {d: g.set_index("instrument")[STYLE_KEYS] for d, g in ex.groupby("date")}
    fr = provider.factor_return(a, b)
    return style_daily(rd.W, rd.BWD, X, fr, pairs, STYLE_KEYS)


def build_inputs(positions, benchmark, *, strategy=None, month_days=30, risk_window_days=45, yearly_note=YEARLY_NOTE, bench_name=None, method="BF"):
    """从回测持仓算出报告要的全部指标表。

    参数
      positions         回测持仓表 perf.result.positions(date、instrument、current_qty、hold_percent)
      benchmark         基准指数代码,例如 "000300.SH"
      strategy          策略名,只用于标题和图名;默认 None,显示为"组合"
      month_days        「最近一段」的长度,自然日,默认 30
      risk_window_days  风险页只看最后一个截面,往前取多少自然日做它的上期对比,默认 45
      yearly_note       分年度图的口径提示,要换成自己的说明就传;传 None 不显示
      bench_name        基准的中文名,不传就查内置的几个常用指数,查不到用代码
      method            Brinson 口径 "BF"(默认)或 "BHB"。BF 把现金配置单列;BHB 分摊在各行业配置里,
                        报告的「现金配置收益」会变成 0。两种口径合计都等于主动收益。
    返回 (inputs, meta, warnings),可直接交给 AttrReport(inputs, meta)。"""
    pos = V.check_positions(positions)
    live = pos[pos["current_qty"] > 0]
    first, last = live["date"].min(), live["date"].max()
    warns = []
    ds = V.data_start("exposure")                                           # 风险页要用 Barra,起点由 exposure 决定
    if first < ds:
        warns.append(f"持仓从 {first.date()} 开始,早于风险数据起点 {ds.date()}:归因从 {ds.date()} 起算(这一天的收益不计入),更早的部分没有算")
        first = ds
        pos = pos[pos["date"] >= first]
        live = pos[pos["current_qty"] > 0]
    if first >= last or live.empty:
        raise V.InputError("持仓只有一天,没有收益可归因")
    # 1. 风险页
    rs = max(first, last - pd.Timedelta(days=risk_window_days), ds)
    rb = run_barra_attribution(pos, benchmark, start=str(rs.date()))
    T = rb.tables
    style = list(rb.meta["风格因子"])
    ex = T["因子暴露(组合、基准、主动)"]
    # 2. Brinson
    daily = pd.DataFrame({"date": [last], "today_return": [0.0]})           # ReturnData 要这张表,但归因里没用到它
    # 往前多读 45 天:指数权重每月才更新,月内要从月初的快照开始按个股涨跌漂移;从首个持仓日才开始读,首日的基准权重就是没漂移过的月初值
    rd = ReturnData(pos, daily, benchmark, str((first - pd.Timedelta(days=45)).date()), str(last.date()))
    res = daily_bf(rd, first, last, method)
    items = recent_window(res, month_days)
    summary, ind, mm, total = month_tables(items)
    # 3. 风格因子:最近一段(和 Brinson 同一个窗口)的逐日暴露、累计因子收益、累计贡献
    fd = window_factors(rd, items)
    fnames = [FACTOR_CN[k] for k in STYLE_KEYS]
    fd = {**fd, **{k: fd[k].set_axis(fnames, axis=1) for k in ("xp", "xb", "fr")}}
    contrib = contributions(fd["xp"], fd["xb"], fd["fr"]) * 100
    inputs = {
        "exposure_daily": {"dates": [str(d.date()) for d in fd["dates"]], "portfolio": fd["xp"], "benchmark": fd["xb"]},
        "factor_return": pd.DataFrame({"因子": fnames, "区间累计收益(%)": (compound(fd["fr"]) * 100).round(4).values}),
        "factor_contrib": pd.DataFrame({"因子": fnames, "总资产口径(%)": contrib["total"].round(4).values, "主动口径(%)": contrib["active"].round(4).values}),
        "risk": {"cr": T["因子风险贡献(含主动风险)"], "exposure": ex, "mcr": T["边际风险贡献"], "sigma": T["总波动率与跟踪误差"]["值"]},
        "style": style, "industry": list(INDUSTRY.values()),
        "brinson_month": {"summary": summary, "industry": ind, "summary_total": total["summary"], "industry_total": total["industry"]},
        "brinson_yearly": yearly_table(res)[["年度", "配置收益", "选择收益", "基准收益", "配置收益(总)", "选择收益(总)", "组合收益"]],
    }
    meta = {"strategy": strategy, "benchmark": bench_name or BENCH_NAMES.get(benchmark, benchmark), "asof": str(last.date()), "method": method,
            "month_label": f"近 {month_days} 天", "month_range": f"{mm['first'].date()} 至 {mm['last'].date()}", "month_days": mm["days"],
            "yearly_label": "分年度", "basis_note": BASIS_NOTE, **({"yearly_note": yearly_note} if yearly_note else {})}
    return inputs, meta, warns + list(rb.warnings)
