"""收益归因的两种切法:最近一段(默认 30 天)按行业、分年度。

每天用前一日收盘持仓配当日个股收益做一次 Brinson(默认 BF,可用 method 换成 BHB),再用 GRAP 连接成一期。
先算一遍逐日结果(daily_bf),再从里面切出最近一段和每个自然年,所以整个区间只取一次数。
单位:输出表里的收益和权重都是百分点(×100)。
"""
import numpy as np
import pandas as pd

from ..brinson.calc import brinson, link_grap, link_grap_total
from ..brinson.names import NAMES

DAY_TOL = 1e-12          # 单日配置 + 选择 + 现金 = 主动收益 的容许误差
LINK_TOL = 1e-12         # GRAP 连接 = 真实累计超额 的容许误差
EPS = 1e-9               # 配置和选择都小于这个数的行业不画


def daily_bf(rd, first, last, method="BF"):
    """逐日 Brinson。rd 是 ReturnData;收益日从 first 的下一个交易日算到 last。

    参数  method  "BF"(默认)或 "BHB"。报告默认 BF:组合带现金时配置项相对基准总收益计,
                现金少持的那部分单列,语义比 BHB 清楚(见 calc.effects 的说明)。
    返回 [dict],每个是 brinson(..., method) 的返回值加 "date";每天对账,没过就报错。"""
    days = [d for d in rd.cal if first < d <= last]
    if not days:
        raise ValueError(f"{first.date()} 到 {last.date()} 之间没有可归因的交易日")
    out = []
    for prev, t in zip([first] + days[:-1], days):
        a = rd.day(prev, t)
        e = brinson(a["wp"], a["wb"], a["r"], a["G"], method)
        if e["gap"] >= DAY_TOL:
            raise AssertionError(f"{t.date()} 当天配置、选择、现金之和不等于主动收益,差 {e['gap']:.1e}")
        e["date"] = t
        out.append(e)
    return out


def _link(items):
    L = link_grap(items)
    # 只写 gap >= TOL 挡不住 NaN:nan >= x 恒为 False,对账会被静默放过(NaN 一路漂到页面上)
    if not np.isfinite(L["gap"]) or L["gap"] >= LINK_TOL:
        raise AssertionError(f"GRAP 连接不等于真实累计超额,差 {L['gap']:.1e}")
    return L


def _link_total(items):
    """总资产口径的连接。对账的是「各段之和 = 组合累计收益」,不是超额。"""
    L = link_grap_total(items)
    if not np.isfinite(L["gap"]) or L["gap"] >= LINK_TOL:
        raise AssertionError(f"总资产口径连接后各段之和不等于组合累计收益,差 {L['gap']:.1e}")
    return L


def recent_window(days_res, window_days):
    """取最后一天往前 window_days 个自然日之后的逐日结果(期初 = 不晚于 last − window_days 的最近交易日,它的收益不计入)。"""
    last = days_res[-1]["date"]
    cut = last - pd.Timedelta(days=window_days)
    sel = [d for d in days_res if d["date"] > cut]
    return sel if len(sel) < len(days_res) else days_res


def month_tables(items):
    """最近一段:两个口径的汇总和分行业表。

    返回 (summary, industry, meta, total)
      summary  DataFrame[收益, 百分点]  主动管理口径:行业配置收益、现金配置收益、选择收益,三项相加 = 主动收益
      industry DataFrame[行业, 配置收益, 选择收益, 主动权重, 基准收益, 组合权重]
               主动口径看前三列;基准收益、组合权重给总资产口径用。行按两项合计从大到小排,现金也在表里
      meta     {"first","last","days","E"}
      total    {"summary": DataFrame[收益, 百分点](基准收益/行业配置/现金配置/选择,相加 = 组合累计收益),
                "industry": DataFrame[行业, 基准收益, 配置收益, 选择收益, 组合权重](全部行业,按合计从大到小)}
    权重是这段时间每天的日均:主动权重 = 策略 − 基准(正为超配),组合权重 = 策略自身"""
    L, T = _link(items), _link_total(items)
    wp, wb = np.mean([d["Wp"] for d in items], axis=0), np.mean([d["Wb"] for d in items], axis=0)
    tab = pd.DataFrame({"行业": list(NAMES) + ["现金"], "配置收益": list(L["alloc"]) + [L["cash_alloc"]], "选择收益": list(L["sel"]) + [0.0],
                        "主动权重": list(wp - wb) + [(1 - wp.sum()) - (1 - wb.sum())],
                        "基准收益": list(T["bench"]) + [0.0], "组合权重": list(wp) + [1 - wp.sum()]})
    tab = tab[(tab["配置收益"].abs() + tab["选择收益"].abs()) > EPS].copy()
    tab = tab.assign(_s=tab["配置收益"] + tab["选择收益"]).sort_values("_s", ascending=False).drop(columns="_s").reset_index(drop=True)
    summary = pd.DataFrame({"收益": ["行业配置收益", "现金配置收益", "选择收益"], "百分点": [float(L["alloc"].sum()), L["cash_alloc"], float(L["sel"].sum())]})
    tot = pd.DataFrame({"行业": list(NAMES) + ["现金"], "基准收益": list(T["bench"]) + [0.0],
                        "配置收益": list(T["alloc"]) + [T["cash_alloc"]], "选择收益": list(T["sel"]) + [0.0],
                        "组合权重": list(wp) + [1 - wp.sum()]})
    tot["_s"] = tot["基准收益"] + tot["配置收益"] + tot["选择收益"]
    tot = tot[tot["_s"].abs() > EPS].sort_values("_s", ascending=False).drop(columns="_s").reset_index(drop=True)
    summary_t = pd.DataFrame({"收益": ["基准收益", "行业配置收益", "现金配置收益", "选择收益", "组合收益"],
                              "百分点": [float(T["bench"].sum()), float(T["alloc"].sum()), T["cash_alloc"], float(T["sel"].sum()), T["total"]]})
    meta = {"first": items[0]["date"], "last": items[-1]["date"], "days": len(items), "E": L["E"], "total": T["total"]}
    for t in (summary, tab, tot, summary_t):
        t[t.columns[1:]] = (t[t.columns[1:]] * 100).round(4)
    return summary, tab, meta, {"summary": summary_t, "industry": tot}


def yearly_table(days_res):
    """分年度:每个自然年单独连接,每年一行。不满一年的年度标签带起止日期。
    返回 DataFrame[年度, 配置收益, 选择收益, 累计超额, 基准收益, 配置收益(总), 选择收益(总), 组合收益](百分点)。
    主动口径看 配置+选择(=累计超额);总资产口径看 基准收益+配置(总)+选择(总)(=组合收益)。
    两套共用同一批 GRAP 系数(见 calc.link_grap_total),所以配置、现金、选择在主动/总资产两套里逐位相同,
    差别只在总资产多出一列「基准收益」;带"累计超额"和"组合收益"两列是为了让各自能自证闭合。"""
    by = {}
    for d in days_res:
        by.setdefault(d["date"].year, []).append(d)
    rows = []
    for y, items in sorted(by.items()):
        L, T = _link(items), _link_total(items)
        d0, d1 = items[0]["date"], items[-1]["date"]
        full = d0.month == 1 and d1.month == 12 and d0.day <= 10 and d1.day >= 20
        rows.append({"年度": f"{y}" if full else f"{y}({d0.month}/{d0.day}–{d1.month}/{d1.day})",
                     "配置收益": round((float(L["alloc"].sum()) + L["cash_alloc"]) * 100, 4), "选择收益": round(float(L["sel"].sum()) * 100, 4),
                     "累计超额": round(L["E"] * 100, 4),
                     "基准收益": round(float(T["bench"].sum()) * 100, 4),
                     "配置收益(总)": round((float(T["alloc"].sum()) + T["cash_alloc"]) * 100, 4),
                     "选择收益(总)": round(float(T["sel"].sum()) * 100, 4),
                     "组合收益": round(float(T["total"]) * 100, 4)})
    return pd.DataFrame(rows)
