"""Barra 归因 · 指标层(波动归因 + 因子收益归因)。每个指标一个函数,用 @indicator 登记。客户加指标 = 写一个函数,加一行装饰器。

所有指标函数的签名都一样:f(risk, ctx) -> pandas DataFrame(契约第 7 点:统一返回表,不返回字典或数字)

  risk  barra.calc.run_risk 的返回值,三套分解:
          risk["total"]  组合自己的风险    risk["bench"]  基准自己的风险    risk["active"]  组合相对基准的主动风险
        每一套是 decompose 的返回值,常用键:sigma(总波动率)、x(暴露)、mctr(边际贡献)、contrib(各因子贡献)、spec(特异贡献)
  ctx   一个字典,放"把数字变成有名字的表"所需要的东西:
          factors    list,长度 k       因子中文名,顺序和暴露矩阵的列一致
          is_style   形状 (k,) 的布尔  True = 风格因子,False = 行业因子
          F          形状 (k,k)        年化因子协方差(算因子波动率用)
          codes      形状 (n,)         股票代码,顺序和权重一致
          a          形状 (n,)         主动权重 = 组合权重 - 基准权重
          s          形状 (n,)         个股特异风险(年化标准差)
          prev_risk  同 risk           上期的 run_risk 结果(与上期对比用)
          series     list              [(日期字符串, run_risk 结果), ...],时间序列(随时间变化用)
          factor_days  list            因子收益归因要的逐日结果:每天一个 barra.calc.factor_attr 的返回值(barra.risk_data.factor_attr_days 生成)
        两个因子收益归因指标是"一段区间"的结果,其余指标是"一天的截面";区间指标只读 ctx["factor_days"],不读 risk。
12 个函数覆盖笔记里的 14 个指标(因子风险贡献同时给出总风险和主动风险两列)。
"""
import numpy as np
import pandas as pd
from ..common.registry import Registry

from .calc import group_sums, link_factor

REG = Registry()                 # 这个归因的指标登记表
INDICATORS = REG.items           # {指标名: {"fn": 函数, "tier": 分层}}
indicator = REG.indicator        # 装饰器:@indicator("指标名", "必须有")
run_all = REG.run_all            # run_all(risk, ctx, tiers=("必须有", "应该有")):缺数据直接报错,每个指标必须返回 DataFrame





@indicator("总波动率与跟踪误差", "必须有")
def vol_summary(risk, ctx):
    """返回表:3 行(组合波动率、基准波动率、跟踪误差)× 1 列"值",都是年化小数。跟踪误差 = 主动风险的总波动率。"""
    return pd.DataFrame({"值": {"组合波动率": risk["total"]["sigma"], "基准波动率": risk["bench"]["sigma"], "跟踪误差": risk["active"]["sigma"]}})


@indicator("因子与特异占比", "必须有")
def spec_share(risk, ctx):
    """返回表:2 行(总风险、主动风险)× 2 列(因子、特异)。每个数 = 该部分的方差占总方差的比例,每行加起来是 1。"""
    rows = {n: {"因子": r["fvar"] / (r["fvar"] + r["svar"]), "特异": r["svar"] / (r["fvar"] + r["svar"])}
            for n, r in (("总风险", risk["total"]), ("主动风险", risk["active"]))}
    return pd.DataFrame(rows).T


@indicator("因子风险贡献(含主动风险)", "必须有")
def factor_contrib(risk, ctx):
    """返回表:每个因子一行,最后加一行"特异风险";2 列(总风险、主动风险)。
    每个数是该因子对总波动率(或跟踪误差)的贡献,单位同波动率;每一列所有行(含特异)加起来等于该列的总波动率。"""
    df = pd.DataFrame({"总风险": risk["total"]["contrib"], "主动风险": risk["active"]["contrib"]}, index=ctx["factors"])
    df.loc["特异风险"] = [risk["total"]["spec"], risk["active"]["spec"]]
    return df


@indicator("风险构成(风格、行业、特异)", "必须有")
def composition(risk, ctx):
    """返回表:3 行(总风险、基准风险、主动风险)× 3 列(风格、行业、特异),单位同波动率(年化小数)。
    每行三列相加等于该行的总波动率;行业项可能为负(行业因子对冲了一部分风险)。展示层的"风险由什么构成"读它。"""
    return pd.DataFrame({n: group_sums(risk[k], ctx["is_style"]) for n, k in (("总风险", "total"), ("基准风险", "bench"), ("主动风险", "active"))}).T


@indicator("因子暴露(组合、基准、主动)", "必须有")
def exposures(risk, ctx):
    """返回表:每个因子一行 × 3 列(组合、基准、主动)。暴露 = 个股暴露按权重加权求和;主动 = 组合 - 基准。"""
    return pd.DataFrame({"组合": risk["total"]["x"], "基准": risk["bench"]["x"], "主动": risk["active"]["x"]}, index=ctx["factors"])


@indicator("边际风险贡献", "应该有")
def mctr(risk, ctx):
    """返回表:每个因子一行 × 2 列(总风险、主动风险)。含义:该因子的暴露每多放一单位,总波动率(或跟踪误差)增加多少。
    想降风险就减边际贡献大的因子。"""
    return pd.DataFrame({"总风险": risk["total"]["mctr"], "主动风险": risk["active"]["mctr"]}, index=ctx["factors"])


@indicator("因子波动率", "应该有")
def factor_vol(risk, ctx):
    """返回表:每个因子一行 × 1 列"值" = 该因子自己的年化波动率(协方差矩阵对角线开方)。"""
    return pd.DataFrame({"值": np.sqrt(np.diag(ctx["F"]))}, index=ctx["factors"])


@indicator("特异风险贡献到个股", "应该有")
def stock_spec(risk, ctx):
    """返回表:每只股票一行 × 2 列(主动权重、特异贡献),按特异贡献的绝对值从大到小排。
    特异贡献 = 主动权重² × 个股特异方差 / 跟踪误差。缺特异风险的股票特异贡献记 0(规则见决策 10)。"""
    a, s, sig = ctx["a"], ctx["s"], risk["active"]["sigma"]
    c = np.where(np.isnan(s), 0.0, a ** 2 * np.nan_to_num(s) ** 2) / sig
    out = pd.DataFrame({"主动权重": a, "特异贡献": c}, index=ctx["codes"])
    return out.reindex(out.特异贡献.abs().sort_values(ascending=False).index)


@indicator("与上期对比的变化", "应该有")
def compare_prev(risk, ctx):
    """返回表:行同"因子风险贡献";列分两层:本期 / 上期 / 变化,每层下面是总风险和主动风险。变化 = 本期 - 上期。"""
    now, prev = factor_contrib(risk, ctx), factor_contrib(ctx["prev_risk"], ctx)
    return pd.concat({"本期": now, "上期": prev, "变化": now - prev}, axis=1)


@indicator("风险贡献随时间变化", "应该有")
def time_series(risk, ctx):
    """返回表:每个采样日一行 × 4 列(跟踪误差、风格、行业、特异)。后三列相加等于跟踪误差;行业列可能为负。"""
    rows = []
    for date, r in ctx["series"]:
        g = group_sums(r["active"], ctx["is_style"])
        rows.append({"日期": date, "跟踪误差": r["active"]["sigma"], **g})
    return pd.DataFrame(rows).set_index("日期")


@indicator("因子收益归因(汇总)", "必须有")
def factor_return_summary(risk, ctx):
    """返回表:4 行(风格因子、行业因子、选择效应、主动收益)× 1 列"值",整段区间的累计收益(小数)。
    前三项相加严格等于主动收益(多天用 barra.calc.link_factor 递推连接,和真实累计超额对得上)。"""
    L = link_factor(ctx["factor_days"])
    c, st = L["factor"][-1], ctx["is_style"]
    return pd.DataFrame({"值": {"风格因子": float(c[st].sum()), "行业因子": float(c[~st].sum()), "选择效应": float(L["sel"][-1]), "主动收益": float(L["E"][-1])}})


@indicator("因子收益归因(明细)", "应该有")
def factor_return_detail(risk, ctx):
    """返回表:每个因子一行 × 4 列(类别、主动暴露、因子收益、收益贡献),版式同 Bloomberg 的因子归因表。
    主动暴露 = 区间内每天主动暴露的平均;因子收益 = 区间内该因子的累计收益率;收益贡献 = 多天连接后的累计贡献。"""
    days = ctx["factor_days"]
    L = link_factor(days)
    return pd.DataFrame({"类别": np.where(ctx["is_style"], "风格", "行业"),
                         "主动暴露": np.mean([d["x"] for d in days], axis=0),
                         "因子收益": np.prod(1 + np.array([d["f"] for d in days]), axis=0) - 1,
                         "收益贡献": L["factor"][-1]}, index=ctx["factors"])


