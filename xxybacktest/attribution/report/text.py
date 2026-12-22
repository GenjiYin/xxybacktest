"""解读层:每张图一句结论,样本不够时再加一句提示。句子全是模板,空位由指标表填入;
策略名、基准名、区间、样本长度都取自 meta,文字里不写死任何一份回测的内容。
阈值放在 THRESHOLDS,可以在 AttrReport(..., thresholds={...}) 里覆盖。"""

from .factors import rank_active

THRESHOLDS = {"style": 0.5,      # 风格暴露偏离基准多少个标准差算"明显偏离"
              "conc": 0.30,      # 单个因子 CR 占比超过它算"风险集中"
              "short_days": 60}  # 区间短于这么多个交易日,提示样本不足


SCOPE = {"总风险": "总资产口径", "主动风险": "主动管理口径"}      # 风险表里的两个口径在页面上的名字(下拉选项、解读文字都用它)


def _fmt(s, f="{:+.2f}"):
    return "、".join(f"{n} {f.format(v)}" for n, v in s.items())


def interpret(i, m, th):
    """返回 {"factor_return"|"month"|"yearly": (结论, 提示或 None),
            "exposure"|"factor_contrib": {"total"|"active": (结论, 提示)}(两个口径各一条),
            "risk": {(口径, 因子类型): (结论, 提示)}}。i 是输入表(见 AttrReport),m 是 meta,th 是阈值。"""
    B = m["benchmark"]
    out = {}
    L, n = m["month_label"], m["month_days"]
    short = f"区间只有 {n} 个交易日,结论容易随区间变化。" if n < th["short_days"] else ""
    # 风格因子暴露(逐日轨迹):按每日主动暴露绝对值的平均排序
    ed = i["exposure_daily"]
    P, Bn = ed["portfolio"], ed["benchmark"]
    A = P - Bn
    order = rank_active(P, Bn)
    top3 = list(order.index[:3])
    big = int((order >= th["style"]).sum())
    base = "默认只显示前 5 个,其余点图例呼出。" + short
    out["exposure"] = {
        "active": (f"主动暴露(区间均值)最大:{_fmt(A.mean()[top3])};{big} 个风格超过 {th['style']}。", base),
        "total": (f"实线是组合暴露,虚线是基准({B})暴露;主动暴露最大的风格:{'、'.join(top3)}。", base)}
    # 因子收益:区间累计
    fr = i["factor_return"].set_index("因子")["区间累计收益(%)"]
    out["factor_return"] = (f"{L}市场奖励 {_fmt(fr.nlargest(2), '{:+.2f}%')},惩罚 {_fmt(fr.nsmallest(2), '{:+.2f}%')}。", "每日因子收益复利累乘。" + short)
    # 因子收益贡献:区间累计,两个口径
    fc = i["factor_contrib"].set_index("因子")
    out["factor_contrib"] = {}
    for mode, col, how in (("total", "总资产口径(%)", "组合暴露 × 因子收益"), ("active", "主动口径(%)", "(组合暴露 − 基准暴露) × 因子收益")):
        ct = fc[col]
        out["factor_contrib"][mode] = (f"{L}风格因子累计贡献合计 {ct.sum():+.2f}%;最大拖累 {ct.idxmin()} {ct.min():+.2f}%,最大贡献 {ct.idxmax()} {ct.max():+.2f}%。",
                                       f"每日贡献 = {how},每个因子分别复利累乘,合计与真实累计收益不严格相等。" + short)
    r = i["risk"]
    out["risk"] = {}
    for ck, col, tot, what in (("总风险", "总风险", float(r["sigma"]["组合波动率"]), "总波动率"), ("主动风险", "主动风险", float(r["sigma"]["跟踪误差"]), "跟踪误差")):
        for gk, names, scale in (("风格因子", i["style"], 1.0), ("行业因子", i["industry"], 100.0)):
            cr = r["cr"].loc[names, col] * 100
            top1 = cr.idxmax()
            share = cr[top1] / (tot * 100)
            e = float(r["exposure"].loc[top1, "主动" if col == "主动风险" else "组合"]) * scale
            tail = "风险集中在它身上。" if share > th["conc"] else "风险比较分散。"
            out["risk"][(ck, gk)] = (f"{SCOPE[ck]}下,{gk}合计 CR {cr.sum():.1f} 个百分点(占{what} {cr.sum() / (tot * 100):.0%});最大的 {top1} 占 {share:.0%}(暴露 {e:+.2f}),{tail}",
                                    "风险是模型的事前预测,只考虑风险,不考虑收益。")
    s = i["brinson_month"]["summary"].set_index("收益")["百分点"]
    a, c, sel = float(s["行业配置收益"]), float(s["现金配置收益"]), float(s["选择收益"])
    tot6 = a + c + sel
    n = m["month_days"]
    note6 = f"区间只有 {n} 个交易日,单个行业持仓少,选择收益容易被个别股票左右。" if n < th["short_days"] else None
    out["month"] = {"active": (f"{m['month_range']} 主动收益 {tot6:+.2f} 个百分点:配置(含现金){a + c:+.2f}({(a + c) / tot6:.0%}),选择 {sel:+.2f}({sel / tot6:.0%})。", note6)}
    st = i["brinson_month"].get("summary_total")
    if st is not None:
        st = st.set_index("收益")["百分点"]
        b0, a0, c0, s0 = (float(st[k]) for k in ("基准收益", "行业配置收益", "现金配置收益", "选择收益"))
        out["month"]["total"] = (f"{m['month_range']} 组合收益 {b0 + a0 + c0 + s0:+.2f} 个百分点:"
                                 f"基准收益 {b0:+.2f},配置(含现金){a0 + c0:+.2f},选择 {s0:+.2f}(主动 {a0 + c0 + s0:+.2f})。", note6)
    else:                                                                    # 手拼输入没给总资产表,文案退回主动口径
        out["month"]["total"] = out["month"]["active"]
    y = i["brinson_yearly"].set_index("年度")
    a_y, s_y = y["配置收益"], y["选择收益"]
    partial = [k for k in y.index if "(" in str(k)]
    notes = ([f"{'、'.join(partial)} 不满一年。"] if partial else []) + ([m["yearly_note"]] if m.get("yearly_note") else [])
    if len(y) == 1:                                        # 只有一年:直接给数,不做"几年中几年"的统计
        out["yearly"] = {"active": (f"主动收益 {a_y.iloc[0] + s_y.iloc[0]:+.2f} 个百分点:配置(含现金){a_y.iloc[0]:+.2f},选择 {s_y.iloc[0]:+.2f}。", "".join(notes) or None)}
    else:
        both = list(y[(a_y < 0) & (s_y < 0)].index)
        out["yearly"] = {"active": (f"{len(y)} 个年度:配置为正 {int((a_y > 0).sum())} 年,选择为正 {int((s_y > 0).sum())} 年"
                                    + (f";两项同时为负:{'、'.join(map(str, both))}。" if both else "。"), "".join(notes) or None)}
    if "组合收益" in y.columns:                                              # 总资产口径(手拼输入可能没有这几列)
        b_y, at, st_, r_y = y["基准收益"], y["配置收益(总)"], y["选择收益(总)"], y["组合收益"]
        if len(y) == 1:
            out["yearly"]["total"] = (f"组合收益 {r_y.iloc[0]:+.2f} 个百分点:基准收益 {b_y.iloc[0]:+.2f},配置(含现金){at.iloc[0]:+.2f},选择 {st_.iloc[0]:+.2f}。", "".join(notes) or None)
        else:
            out["yearly"]["total"] = (f"{len(y)} 个年度:组合收益 " + "、".join(f"{k} {v:+.1f}%" for k, v in r_y.items())
                                      + f";基准收益为正 {int((b_y > 0).sum())} 年,选择为正 {int((st_ > 0).sum())} 年。", "".join(notes) or None)
    else:
        out["yearly"]["total"] = out["yearly"]["active"]
    return out
