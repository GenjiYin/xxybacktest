"""Brinson 归因 · 入口函数。一行调用,算出配置、现金、选择三个效应(BF)和收益分解树等全部指标。

    from brinson import run_brinson_attribution
    from common import inputs_from_perf
    x = inputs_from_perf(perf)
    result = run_brinson_attribution(x["positions"], x["daily"], benchmark="000300.SH", report=x["report"])
    result["收益分解树"]                      # 每个指标一张 DataFrame
    result.meta["口径说明"]                   # 口径说明,随结果带上
    result.warnings                           # 警告

调用方只给回测的持仓、每日收益、基准、起止日期。基准权重、个股收益、行业归属由模块自己从平台读,需要在 AIStudio 上运行。
规则(契约):输入不合法就报错(common.validate.InputError);每次都对账,没对上报 ReconciliationError,不返回结果;指标缺数据就报错。
"""
import numpy as np
import pandas as pd

from ..common import AttributionResult, ReconciliationError
from ..common import validate as V
from ..common.data import prev_trading_day
from . import indicators as bi
from .calc import link_frongello
from .names import NAMES
from .return_data import ReturnData, run_period

DAY_TOL = 1e-12          # 单日三效应之和 = 主动收益 的容许误差(正常是 1e-17 量级)
LINK_TOL = 1e-12         # 多期递推 = 真实累计超额 的容许误差(正常是 1e-16 量级)
TREE_TOL = 1e-12         # 收益分解树每一层加起来的容许误差


def _frame(df, cols, name):
    """检查一张带 date 的表并整理:有要求的列、日期转成时间戳、数值列转成数。"""
    if not isinstance(df, pd.DataFrame):
        raise V.InputError(f"{name} 必须是 DataFrame,收到 {type(df).__name__}")
    miss = [c for c in cols if c not in df.columns]
    if miss:
        raise V.InputError(f"{name} 缺少列 {miss};需要 {list(cols)}")
    d = df[list(cols)].copy()
    d["date"] = pd.to_datetime(d["date"])
    for c in cols[1:]:
        d[c] = pd.to_numeric(d[c], errors="coerce")
    return d


def run_brinson_attribution(positions, daily, benchmark, start=None, end=None, *, report=None, method="BF", tiers=("必须有", "应该有")):
    """做 Brinson 归因。

    参数
      positions  回测持仓表 perf.result.positions:date、instrument、current_qty、hold_percent 四列
      daily      回测每日收益,两列 date、today_return(小数)
      benchmark  基准指数代码,例如 "000300.SH"。cn_stock_index_weight 里有的指数都能用,没有的报错
      start, end 区间。默认从第一个持仓日的前一个交易日,到最后一个持仓日。归因是“昨天的持仓配今天的收益”,所以 start 当天的收益不计入,
                 start 的下一个交易日起才算;要把建仓当天算进来,start 就取建仓日的前一个交易日。start 不早于 2020-01-02
      report     可选。回测报告的基准日收益,两列 date、benchmark_returns。给了,收益分解树的基准收益和回测报告一致,
                 重建基准与它的差单列为"基准口径差";没给就用重建基准并给警告
      method     "BF"(默认)或 "BHB"。BF 把配置改成相对基准总收益、现金少持的部分单列;
                 BHB 把现金摊在各行业配置里。两个口径的对比指标总会同时给
      tiers      跑哪几层指标,默认"必须有"和"应该有"
    返回 AttributionResult(tables、meta、warnings)。"""
    if method not in ("BHB", "BF"):
        raise V.InputError(f"method 只能是 'BHB' 或 'BF',收到 {method!r}")
    pos = V.check_positions(positions)
    floor = V.data_start("brinson")                            # 日线/指数权重/行业表的起点,比风险表早
    s, e, warns = V.check_dates(pos, start, end, floor=floor,
                                floor_name="Brinson 数据(日线/指数权重/行业分类)")
    if start is None:                                          # 默认从第一个持仓日的前一个交易日开始,建仓当天的收益才会算进去
        first_hold = s
        s = prev_trading_day(first_hold)
        if s < floor:
            s = first_hold
            warns.append(f"持仓从 {first_hold.date()} 开始,贴近数据起点,建仓当天的收益没有算进归因")
    dly = _frame(daily, ("date", "today_return"), "daily")
    dly = dly[(dly["date"] >= s) & (dly["date"] <= e)].dropna()
    if dly.empty:
        raise V.InputError(f"daily 在 {s.date()} 到 {e.date()} 之间没有数据")
    rep = None
    if report is not None:
        rep = _frame(report, ("date", "benchmark_returns"), "report")
        rep = rep[(rep["date"] >= s) & (rep["date"] <= e)].dropna()
        if rep.empty:
            raise V.InputError(f"report 在 {s.date()} 到 {e.date()} 之间没有数据")
    else:
        warns.append("没有给回测报告的基准日收益(report):基准收益用我们按成分股重建的,与回测报告的基准可能有口径差(沪深300 一例差 0.76 个百分点)")
    V.check_benchmark(benchmark, s, e)
    V.check_data_range(e, "index_weight")
    pos = pos[(pos["date"] >= s) & (pos["date"] <= e)]
    rd = ReturnData(pos, dly, benchmark, str(s.date()), str(e.date()), report=rep)
    res_bhb, res_bf = run_period(rd, "BHB"), run_period(rd, "BF")
    res = res_bf if method == "BF" else res_bhb
    # ---- 对账一:每天三效应之和 = 主动收益 ----
    worst_day = max(d["gap"] for d in res_bhb + res_bf)
    if worst_day >= DAY_TOL:
        raise ReconciliationError(f"单日三效应之和不等于主动收益,最大差 {worst_day:.1e}")
    # ---- 对账二:多期递推 = 真实累计超额(两个口径) ----
    gaps = [link_frongello(x)["gap"] for x in (res_bhb, res_bf)]
    if max(gaps) >= LINK_TOL:
        raise ReconciliationError(f"多期连接不等于真实累计超额,最大差 {max(gaps):.1e}")
    ctx = {"names": NAMES, "actual": rd.actual, "bench_report": rd.bench_report,
           "res_bhb": res_bhb, "res_bf": res_bf, "method": method}
    tables = bi.run_all(res, ctx, tiers)
    # ---- 对账三:收益分解树每一层加起来 ----
    worst_tree = 0.0
    if "收益分解树" in tables:
        v = tables["收益分解树"]["收益"]
        checks = [v["总收益"] - v["持仓收益"] - v["交易及其他"], v["持仓收益"] - v["基准收益"] - v["主动收益"]]
        eff = sum(v[k] for k in ("配置效应", "选择效应", "交互效应", "现金配置", "基准口径差") if k in v.index)
        checks.append(v["主动收益"] - eff)
        worst_tree = max(abs(c) for c in checks)
        if worst_tree >= TREE_TOL:
            raise ReconciliationError(f"收益分解树有一层加不起来,最大差 {worst_tree:.1e}")
    cash_avg = float(1 - np.mean([x.sum() for x in rd.W.values()]))
    notes = ["配对规则:今天的收益由昨天收盘后的持仓赚来,所以 t 日的归因用 t-1 日的权重和行业、t 日的个股收益。",
             "整个收益归因是复利口径,总收益和回测报告一致;多期用递推连接,三个效应相加严格等于真实累计超额(多加一天数据,前面各天的结果不变)。",
             f"组合含现金(平均约 {cash_avg:.0%}),现金收益按 0 计。{'BHB 口径下现金少持的部分分摊在各行业的配置效应里,市场下跌时配置为正、上涨时为负。' if method == 'BHB' else 'BF 口径把现金配置单列。'}",
             "组合没持有、或基准里没有的行业:选择和交互记 0,全部归配置(与 Morningstar 公开方法论一致)。",
             "基准权重取 index_weight 的当日快照(真实自由流通市值口径),两次快照之间按个股涨跌漂移;重建基准与回测报告的基准有口径差,在分解树里单列为“基准口径差”。" if rep is not None
             else "基准收益是用成分股重建的,没有与回测报告对齐;基准权重取 index_weight 当日快照,两次快照之间按个股涨跌漂移。",
             "交易及其他 = 总收益 − 持仓收益,包含成交价与收盘价的差、手续费、建仓当天,没有再往下拆。",
             "行业分类固定为 31 个申万一级行业(exposure 表的哑变量),没有行业归属的标的(例如 ETF)放进“未分类”,其收益全部记入配置与选择之外的部分。"]
    meta = {"基准": benchmark, "区间": [str(s.date()), str(e.date())], "交易日数": len(res), "方法": method,
            "平均现金比例": cash_avg, "对账": {"单日三效应最大差": worst_day, "多期连接最大差": max(gaps), "收益分解树最大差": worst_tree},
            "口径说明": notes}
    return AttributionResult(tables=tables, meta=meta, warnings=warns)
