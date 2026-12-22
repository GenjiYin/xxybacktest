"""Barra 归因 · 入口函数。一行调用,算出波动归因和因子收益归因的全部指标。

    from barra import run_barra_attribution
    result = run_barra_attribution(perf.result.positions, benchmark="000300.SH")
    result["因子风险贡献(含主动风险)"]      # 每个指标一张 DataFrame
    result.meta["口径说明"]                  # 口径说明,随结果带上
    result.warnings                          # 警告

调用方只给回测持仓、基准、起止日期。风险数据(cerm1)、基准权重、个股收益都由模块自己从平台读,需要在 AIStudio 上运行。
规则(契约):输入不合法就报错(common.validate.InputError);每次都对账,没对上报 ReconciliationError,不返回结果;
指标缺数据就报错;缺特异风险的权重超过阈值(默认 5%)给警告,不补数,占比写进 meta。
"""
import numpy as np
import pandas as pd

from ..common import AttributionResult, ReconciliationError
from ..common import validate as V
from ..common.data import drift_bench, holdings_weights, load_index_weights, stock_returns, weights_on, prev_trading_day
from . import calc as vc
from . import indicators as vi
from .names import FACTOR_CN, STYLE_KEYS
from .risk_data import RiskData, factor_attr_days

SPEC_WARN = 0.05          # 缺特异风险的权重占组合权重绝对值之和超过这个比例就警告(契约第 5 点)
RECON_TOL = 1e-9          # 波动率恒等式的容许误差(正常是 1e-16 量级)
LINK_TOL = 1e-12          # 因子收益归因单日、多期恒等式的容许误差(正常是 1e-15 量级)


def _reconcile(risk, label):
    """对账线:每套分解的各因子贡献加特异贡献等于总波动率。返回最大差;没过报 ReconciliationError。"""
    worst = 0.0
    for side in ("total", "bench", "active"):
        r = risk[side]
        got = float(r["contrib"].sum() + r["spec"])
        worst = max(worst, abs(got - r["sigma"]))
        if abs(got - r["sigma"]) >= RECON_TOL:
            raise ReconciliationError(f"{label} 的 {side}:贡献之和 {got} 不等于总波动率 {r['sigma']}")
    return worst


def run_barra_attribution(positions, benchmark, start=None, end=None, *, step=5, compare_lag=21, fix_cov=True,
                          tiers=("必须有", "应该有"), spec_warn=SPEC_WARN):
    """做 Barra 归因。

    参数
      positions    回测持仓表 perf.result.positions:date、instrument、current_qty、hold_percent 四列。hold_percent 是占总净值的小数(含现金)
      benchmark    基准指数代码,例如 "000300.SH"。cn_stock_index_weight 里有的指数都能用,没有的报错
      start, end   区间,默认是持仓的第一天和最后一天;start 不早于 2020-01-02
      step         "风险贡献随时间变化"每隔几个交易日取一个点(默认 5)
      compare_lag  "与上期对比"的上期 = 最后一天往前数几个交易日(默认 21)
      fix_cov      协方差读入后是否再乘一次 √252(平台表少乘了一次;数据方修了表以后传 False)
      tiers        跑哪几层指标,默认"必须有"和"应该有";要全跑传 ("必须有", "应该有", "可扩展")
      spec_warn    缺特异风险的权重占比超过它就警告,默认 5%
    返回 AttributionResult(tables、meta、warnings)。"""
    if not (isinstance(step, int) and step >= 1 and isinstance(compare_lag, int) and compare_lag >= 1):
        raise V.InputError("step 和 compare_lag 必须是 ≥ 1 的整数")
    pos = V.check_positions(positions)
    floor = V.data_start("exposure")
    s, e, warns = V.check_dates(pos, start, end, floor=floor, floor_name="风险数据")
    if start is None:                                          # 默认从第一个持仓日的前一个交易日开始,建仓当天的收益才会算进去
        first_hold = s
        s = prev_trading_day(first_hold)
        if s < floor:
            s = first_hold
            warns.append(f"持仓从 {first_hold.date()} 开始,贴近风险数据起点,建仓当天的收益没有算进归因")
    V.check_benchmark(benchmark, s, e)
    V.check_data_range(e)
    pos = pos[(pos["date"] >= s) & (pos["date"] <= e)]
    W = {d: w for d, w in holdings_weights(pos).items() if s <= d <= e}
    dates = sorted(W)
    BW = load_index_weights(benchmark, s, e)
    codes = sorted(set(pos["instrument"]) | set().union(*[set(x.index) for x in BW.values()]))
    RD = RiskData(codes, s, e, fix_cov)
    lack = [d for d in dates if d not in RD.X or d not in RD.S or d not in RD.F]
    if lack:
        tip = ""
        try:
            from ..api import _risk_model_floor

            m = _risk_model_floor()
            if m is not None and dates and pd.Timestamp(dates[0]) < pd.Timestamp(m):
                tip = (f";本地风险模型最早能算 {pd.Timestamp(m).date()}"
                       f"(因子协方差要 20 天历史、特异风险要 40 天),请把归因起点放到这之后")
        except Exception:
            pass
        raise V.InputError(
            f"风险数据缺这些持仓日:{[str(d.date()) for d in lack[:5]]}{' …' if len(lack) > 5 else ''}{tip}")
    cache = {}

    def risk_on(d):
        """某一天的三套分解和整理好的数组(缓存,同一天只算一次)。"""
        if d not in cache:
            arr = RD.arrays(d, W[d], weights_on(BW, d))
            cache[d] = (vc.run_risk(arr["p"], arr["b"], arr["X"], arr["F"], arr["s"]), arr)
        return cache[d]

    T, T0 = dates[-1], dates[max(0, len(dates) - 1 - compare_lag)]
    sampled = dates[::-1][::step][::-1]
    risk_T, arr_T = risk_on(T)
    risk_T0, _ = risk_on(T0)
    series = [(str(d.date()), risk_on(d)[0]) for d in sampled]
    # ---- 对账一:每个采样日、每套分解 ----
    worst_vol = max(_reconcile(risk_on(d)[0], str(d.date())) for d in set(sampled) | {T, T0})
    # ---- 未覆盖的权重:缺特异风险(只跳过特异项)、缺暴露度 ----
    share = lambda key: max((risk_on(d)[0]["total"][key] / max(float(np.abs(risk_on(d)[1]["p"]).sum()), 1e-12)) for d in sampled)
    spec_share, fac_share = share("uncovered_spec"), share("uncovered_factor")
    if spec_share > spec_warn:
        warns.append(f"缺特异风险的股票占组合权重 {spec_share:.1%}(阈值 {spec_warn:.0%}):这部分没有进特异风险项,总波动率偏低;不补数,请自行判断")
    if fac_share > spec_warn:
        warns.append(f"缺暴露度的股票占组合权重 {fac_share:.1%}(阈值 {spec_warn:.0%}):这部分没有进因子部分")
    # ---- 因子收益归因(昨天的持仓和暴露,配今天的收益)----
    ret = stock_returns(codes, s, e)
    cal = [d for d in ret.index if d >= s]
    fdays, _ = factor_attr_days(RD, ret, W, drift_bench(BW, ret, cal), cal)
    worst_day = max(d["gap"] for d in fdays)
    L = vc.link_factor(fdays)
    if worst_day >= LINK_TOL or L["gap"] >= LINK_TOL:
        raise ReconciliationError(f"因子收益归因对账没过:单日最大差 {worst_day:.1e},多期连接最大差 {L['gap']:.1e}")
    names = [FACTOR_CN.get(f, f) for f in RD.factors]
    ctx = {"factors": names, "is_style": np.array([f in STYLE_KEYS for f in RD.factors]), "F": arr_T["F"], "codes": arr_T["codes"],
           "a": arr_T["p"] - arr_T["b"], "s": arr_T["s"], "prev_risk": risk_T0, "series": series, "factor_days": fdays}
    tables = vi.run_all(risk_T, ctx, tiers)
    wsum = float(arr_T["p"].sum())
    notes_vol = ["风险是模型的事前预测:因子协方差用 t 日之前 252 个交易日的因子收益、半衰期 90 天做 EWMA 估计并年化,市场波动骤升时实际风险可能更大,主动风险(跟踪误差)尤其明显。",
             f"组合含现金(最后一天股票权重之和 {wsum:.2f}),现金的因子暴露、风险和收益按 0 计,所以波动率反映含现金组合的真实风险;没有计入无风险利率。",
             "行业因子对主动风险的贡献可能为负:行业因子对冲了一部分风险,不是算错。",
             "没有单列市场因子:本地 factor_return 的 country(市场)并进了 31 个行业因子(行业哑变量每行加起来等于 1),所以行业贡献里含有市场整体的风险。",
             "个股特异风险由 specific_return(u)的 EWMA 标准差估出(半衰期 90 天、年化);历史不足 40 天的股票用当日截面中位数补,不补会让组合波动率被系统性低估。",
             "基准权重用 index_weight 的当日快照(真实自由流通市值口径);因子收益归因的基准权重在两次快照之间随个股涨跌漂移。"]
    notes_factor = ["配对规则:今天的收益由昨天收盘的持仓赚来,用 t-1 日的权重和暴露度,配 t 日的因子收益和个股收益。",
                    "选择效应 = 主动权重 × 个股特异收益,是因子解释不了的那部分,也就是选股贡献,不是误差。",
                    "三块(风格、行业、选择)相加严格等于真实累计超额,多期用递推连接;多加一天数据,前面各天的结果不变。",
                    "因子收益取本地 factor_return 表(平台回归产物),模块不重新估计;换另一份因子收益,分项会变、合计不变。",
                    "这里的基准收益是用成分股重建的,所以主动收益与回测报告基准算出的数相差一个“基准口径差”(见收益分解树)。",
                    f"组合含现金(最后一天股票权重之和 {wsum:.2f}),现金的暴露和收益按 0 计;没有暴露度的股票(ETF、新股等)暴露按 0 计,收益全部记入选择效应。",
                    "个股收益用复权价(close × adjust_factor)算,除权日不会出现假跌;停牌日按前值填充(收益 0)。"]
    meta = {"基准": benchmark, "区间": [str(s.date()), str(e.date())], "本期": str(T.date()), "上期": str(T0.date()), "采样点数": len(series),
            "股票权重之和_本期": wsum, "未覆盖特异风险权重占比": spec_share, "未覆盖暴露度权重占比": fac_share,
            "因子个数": len(RD.factors), "风格因子": [FACTOR_CN.get(f, f) for f in RD.factors if f in STYLE_KEYS],
            "因子归因": {"交易日数": len(fdays), "单日恒等式最大差": worst_day, "多期连接最大差": L["gap"]},
            "对账": {"波动率恒等式最大差": worst_vol, "因子收益归因单日最大差": worst_day, "多期连接最大差": L["gap"]},
            "口径说明": notes_vol + notes_factor, "口径说明_分组": {"波动归因": notes_vol, "因子收益归因": notes_factor}}
    return AttributionResult(tables=tables, meta=meta, warnings=warns)
