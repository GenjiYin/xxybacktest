"""Brinson 归因 · 指标层。每个指标一个函数,用 @indicator 登记。客户加指标 = 写一个函数,加一行装饰器。

所有指标函数的签名都一样:f(res, ctx) -> pandas 表

  res  一个列表,每个交易日一个元素,是 brinson.calc.brinson 的返回值再加一个 "date"(这一天的日期)。常用键:
         date            日期
         RP, RB          这一天"昨日持仓"赚的收益、基准的收益(标量)
         alloc, sel, inter  三个效应,形状 (K,),每个行业一个数
         cash_alloc      现金配置(标量,BHB 时恒为 0)
         Wp, Wb, Rp, Rb  形状 (K,),行业权重和行业收益率
  ctx  一个字典,放"把数字变成有名字的表"所需要的东西:
         names    list,长度 K    行业中文名,顺序和 alloc / sel / inter 一致
         actual   Series          回测每天的真实收益(索引是日期)。比 RP 多出的部分是交易、手续费、没配对上的那一天
         bench_report  Series 或不给  回测报告的基准日收益(索引是日期)。给了,分解树的基准收益和回测报告一致,重建基准与它的差单列为"基准口径差"
         res_bhb, res_bf  同 res  同一段区间分别用 BHB、BF 口径算的结果("BHB 与 BF 对比"用到;入口函数总会给)
6 个函数覆盖图表方案里的收益归因图:收益分解树、累计收益与超额、行业明细、三效应累计曲线、BHB 与 BF 对比、交易及其他。
"""
import numpy as np
import pandas as pd
from ..common.registry import Registry

from .calc import link_frongello

REG = Registry()                 # 这个归因的指标登记表
INDICATORS = REG.items           # {指标名: {"fn": 函数, "tier": 分层}}
indicator = REG.indicator        # 装饰器:@indicator("指标名", "必须有")
run_all = REG.run_all            # run_all(res, ctx, tiers=("必须有", "应该有")):缺数据直接报错,每个指标必须返回 DataFrame





def _col(res, key):
    """把每天的某个键叠成数组:标量键得到 (T,),行业键得到 (T, K)。"""
    return np.array([d[key] for d in res])


@indicator("收益分解树", "必须有")
def return_tree(res, ctx):
    """返回表:每个项目一行 × 2 列(层级、收益)。全部是整段区间的复利累计收益,和回测报告同一口径,每一层加起来等于上一层。
      总收益 = 持仓收益 + 交易及其他
      持仓收益 = 基准收益 + 主动收益
      BF(默认):主动收益 = 配置 + 现金配置 + 选择(含交互)+ 基准口径差,和报告页的三段一一对应
      BHB:     主动收益 = 配置 + 选择 + 交互 + 基准口径差,现金摊在各行业配置里
    总收益是回测每天收益的复利,和回测报告的累计收益一致。持仓收益是"昨日持仓"每天收益的复利。
    交易及其他 = 总收益 - 持仓收益,包含成交价和收盘价的差、手续费、建仓当天。
    三个效应用递推连接(brinson.calc.link_frongello)算出,加起来严格等于 持仓复利累计 - 重建基准复利累计。
    基准收益:ctx 里给了 bench_report 就用回测报告的基准;重建基准(用成分股和权重算)和它的差记在"基准口径差",
    没给就用重建基准,没有这一行。"""
    idx = pd.DatetimeIndex([d["date"] for d in res])
    L = link_frongello(res)
    hold, rebuilt = float(np.prod(1 + _col(res, "RP")) - 1), float(np.prod(1 + _col(res, "RB")) - 1)
    total = float(np.prod(1 + ctx["actual"].reindex(idx).fillna(0.0).values) - 1)
    rep = ctx.get("bench_report")
    bench = float(np.prod(1 + rep.reindex(idx).fillna(0.0).values) - 1) if rep is not None else rebuilt
    rows = [("总收益", 0, total), ("持仓收益", 1, hold), ("交易及其他", 1, total - hold),
            ("基准收益", 2, bench), ("主动收益", 2, hold - bench),
            ("配置效应", 3, float(L["alloc"][-1].sum()))]
    if ctx.get("method", "BF") == "BF":                      # BF 的惯例:交互并入选择(两者系数相同,相加 = Wp·ΔR)
        rows.append(("选择效应", 3, float(L["sel"][-1].sum()) + float(L["inter"][-1].sum())))
    else:
        rows.append(("选择效应", 3, float(L["sel"][-1].sum())))
        rows.append(("交互效应", 3, float(L["inter"][-1].sum())))
    if L["cash_alloc"][-1] != 0:
        rows.append(("现金配置", 3, float(L["cash_alloc"][-1])))
    if rep is not None:
        rows.append(("基准口径差", 3, rebuilt - bench))
    return pd.DataFrame(rows, columns=["项目", "层级", "收益"]).set_index("项目")


@indicator("累计收益与超额", "必须有")
def cumulative_curve(res, ctx):
    """返回表:每个交易日一行 × 4 列(组合持仓累计、基准累计、累计超额、回测实际累计),给了 bench_report 再多一列"报告基准累计"。
    都是复利累计,小数。累计超额 = 组合持仓累计 - 基准累计(重建基准)。回测实际累计和回测报告里的累计收益一致。"""
    idx = pd.DatetimeIndex([d["date"] for d in res])
    p, b = np.cumprod(1 + _col(res, "RP")) - 1, np.cumprod(1 + _col(res, "RB")) - 1
    act = np.cumprod(1 + ctx["actual"].reindex(idx).fillna(0.0).values) - 1
    df = pd.DataFrame({"组合持仓累计": p, "基准累计": b, "累计超额": p - b, "回测实际累计": act}, index=idx)
    if ctx.get("bench_report") is not None:
        df["报告基准累计"] = np.cumprod(1 + ctx["bench_report"].reindex(idx).fillna(0.0).values) - 1
    return df


@indicator("行业明细", "必须有")
def industry_table(res, ctx):
    """返回表:每个行业一行 × 6 列(平均组合权重、平均基准权重、配置、选择、交互、合计)。
    三个效应是整段区间的递推累计(brinson.calc.link_frongello 最后一天的值);合计 = 三项之和;按合计的绝对值从大到小排。
    所有行的合计加起来 = 持仓复利累计 - 重建基准复利累计(BF 口径下还要加上现金配置)。"""
    L = link_frongello(res)
    A, S, X = L["alloc"][-1], L["sel"][-1], L["inter"][-1]
    df = pd.DataFrame({"平均组合权重": _col(res, "Wp").mean(axis=0), "平均基准权重": _col(res, "Wb").mean(axis=0),
                       "配置": A, "选择": S, "交互": X, "合计": A + S + X}, index=ctx["names"])
    return df.reindex(df["合计"].abs().sort_values(ascending=False).index)


@indicator("三效应累计曲线", "应该有")
def effects_over_time(res, ctx):
    """返回表:每个交易日一行 × 6 列(累计配置、累计选择、累计交互、合计、逐日相加、逐日相加的差)。
    三个累计效应用递推连接(brinson.calc.link_frongello)算出,三项相加严格等于真实累计超额,所以"合计"就是真实累计超额。
    "逐日相加"是把每天的三效应直接加起来,留作对比;"逐日相加的差" = 逐日相加 - 合计,是简单相加漏掉的复利部分。
    现金配置(BF 口径才有)并入累计配置。"""
    idx = pd.DatetimeIndex([d["date"] for d in res])
    L = link_frongello(res)
    A, S, X = L["alloc"].sum(axis=1) + L["cash_alloc"], L["sel"].sum(axis=1), L["inter"].sum(axis=1)
    naive = np.cumsum(_col(res, "RP") - _col(res, "RB"))
    return pd.DataFrame({"累计配置": A, "累计选择": S, "累计交互": X, "合计": L["E"], "逐日相加": naive,
                         "逐日相加的差": naive - L["E"]}, index=idx)


@indicator("BHB 与 BF 配置对比", "应该有")
def bhb_vs_bf(res, ctx):
    """返回表:每个行业一行 × 3 列(配置 BHB、配置 BF、差),最后一行是"现金配置"(BHB 恒为 0,BF 是现金相对基准的配置)。
    都是整段区间的递推累计。两种口径各行业的配置不同,但加起来(含现金行)都等于同一个数。
    要求 ctx["res_bhb"]、ctx["res_bf"] 是同一区间分别用 method="BHB"、"BF" 算的结果。"""
    L1, L2 = link_frongello(ctx["res_bhb"]), link_frongello(ctx["res_bf"])      # 两个口径都显式取,不依赖入口选了哪个 method
    df = pd.DataFrame({"配置 BHB": L1["alloc"][-1], "配置 BF": L2["alloc"][-1]}, index=ctx["names"])
    df.loc["现金配置"] = [L1["cash_alloc"][-1], L2["cash_alloc"][-1]]
    df["差"] = df["配置 BF"] - df["配置 BHB"]
    return df


@indicator("交易及其他逐日", "应该有")
def trade_other_daily(res, ctx):
    """返回表:每个交易日一行 × 3 列(回测实际、昨日持仓收益、交易及其他)。
    交易及其他 = 回测实际 - 昨日持仓收益。调仓日的差通常较大:卖出按开盘价成交,和"昨日持仓整天持有"不一样。"""
    idx = pd.DatetimeIndex([d["date"] for d in res])
    act, hold = ctx["actual"].reindex(idx).fillna(0.0).values, _col(res, "RP")
    return pd.DataFrame({"回测实际": act, "昨日持仓收益": hold, "交易及其他": act - hold}, index=idx)


