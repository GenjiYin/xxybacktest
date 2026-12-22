"""画图层(一):把指标表变成 bigquant.charts 的 Chart 对象。分年度图和下拉的切换是页面里自己写的,见 page.py。"""
import math

from bigquant import charts

RED, BLUE, ORANGE, GREEN = "#E74C3C", "#2a78d6", "#eb6834", "#1baf7a"
GREY = "#8a8f98"


def _bar(df, x, ys, title, h=300, colors=None, **kw):
    series = [{"key": y, **({"color": colors[k], "signed": False} if colors else {})} for k, y in enumerate(ys)]
    return charts.Chart({"type": "bar", "x": x, "series": series, "title": title, **kw}, df.to_dict("records"), height=h)


def build_charts(i, m, T):
    """返回 dict:factor_return 一张图,factor_contrib = {"total": 图, "active": 图};风格因子暴露的逐日折线是页面里自己写的,见 page.py;risk = {下拉的键: (图, 结论, 提示)};month = (汇总图, 分行业堆叠图, 主动权重图)。
    T 是 text.interpret 的返回值,下拉里每个组合的结论取自它。"""
    L = m["month_label"]
    fc = i["factor_contrib"]
    out = {
        "factor_return": _bar(i["factor_return"].round(4), "因子", ["区间累计收益(%)"], f"风格因子区间累计收益(%):{L},每日因子收益复利累乘", 300, [RED]),
        "factor_contrib": {mode: _bar(fc[["因子", col]].round(4), "因子", [col], f"风格因子区间累计收益贡献(%):{L},每日贡献复利累乘({name})", 300, [RED])
                           for mode, col, name in (("total", "总资产口径(%)", "总资产口径"), ("active", "主动口径(%)", "主动管理口径"))},
    }
    r, panels = i["risk"], {}
    for (ck, gk), (txt, note) in T["risk"].items():
        col, ecol = ("主动风险", "主动") if ck == "主动风险" else ("总风险", "组合")
        names, scale = (i["style"], 1.0) if gk == "风格因子" else (i["industry"], 100.0)
        cr = r["cr"].loc[names, col] * 100
        sh = cr if gk == "风格因子" else cr.reindex(cr.abs().sort_values(ascending=False).index[:12])   # 行业太多,只画贡献绝对值最大的 12 个
        rows = [{"因子": n, "CR 风险贡献": round(float(v), 2), "MCR 边际风险贡献": round(float(r["mcr"].loc[n, col]) * 100, 2), "暴露": round(float(r["exposure"].loc[n, ecol]) * scale, 2)}
                for n, v in sh.sort_values(ascending=False).items()]
        step_r = 0.5 if gk == "风格因子" else 5
        L = math.ceil(max(max(abs(x["CR 风险贡献"]), abs(x["MCR 边际风险贡献"])) for x in rows) / 3) * 3
        R = math.ceil(max(abs(x["暴露"]) for x in rows) / step_r) * step_r
        lab = ("主动" if col == "主动风险" else "组合") + ("暴露" if gk == "风格因子" else "权重(百分点)") + "(右轴)"
        ch = charts.Chart({"type": "bar", "x": "因子", "signed": False, "range": [-L, L], "range_right": [-R, R], "title": f"{gk}:暴露、MCR、CR",
                           "series": [{"key": "CR 风险贡献", "color": BLUE, "signed": False}, {"key": "MCR 边际风险贡献", "color": ORANGE, "signed": False},
                                      {"key": "暴露", "label": lab, "color": GREEN, "signed": False, "axis": "right"}]}, rows, height=360)
        panels[("总资产口径(组合自身)" if ck == "总风险" else "主动管理口径", gk)] = (ch, txt, note)
    out["risk"] = panels
    bm = i["brinson_month"]
    out["month"] = (_bar(bm["summary"].round(3), "收益", ["百分点"], "主动收益拆分:配置、现金、选择(百分点)", 300, [RED]),
                    _bar(bm["industry"].round(4), "行业", ["配置收益", "选择收益"], "分行业主动收益:配置与选择(百分点,堆叠)", 340, [BLUE, ORANGE], stacked=True, rotate=45),
                    _bar(bm["industry"].round(4), "行业", ["主动权重"], "分行业主动权重(策略 − 基准,百分点,正为超配)", 300, [GREEN], rotate=45))
    # 总资产口径:同一套图,换成"从 0 起算",三段加起来是组合自身的累计收益(不是超额)
    if bm.get("summary_total") is not None and bm.get("industry_total") is not None:
        bt = bm["summary_total"]
        it = bm["industry_total"]
        out["month_total"] = (_bar(bt.round(3), "收益", ["百分点"], "组合收益拆分:基准、配置(含现金)、选择(百分点;蓝色最后一根为合计 = 组合累计收益)", 300, [RED]),
                              _bar(it.round(4), "行业", ["基准收益", "配置收益", "选择收益"], "分行业收益贡献:基准收益、配置、选择(百分点,堆叠)", 340, [GREY, BLUE, ORANGE], stacked=True, rotate=45),
                              _bar(it.round(4), "行业", ["组合权重"], "分行业权重(策略自身,百分点,含现金)", 300, [GREEN], rotate=45))
    return out
