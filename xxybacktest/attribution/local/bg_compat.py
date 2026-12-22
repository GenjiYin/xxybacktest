# -*- coding: utf-8 -*-
"""`bigquant.charts` 的本地替身。

原包的画图层直接用平台的 `bigquant.charts`(Chart / Tiles / Selector + 私有模块
`charts._echarts.option`),这套东西只在 BigQuant 平台里有,本地 vnpy 环境的
bigquant 只带了 bigtrader 和 cli。这里实现 report/ 用得到的那一小块:

  Chart(declaration, rows, height)   .declaration / .rows,和平台对象同形
  _echarts.option(declaration, rows) 把声明式描述翻译成 ECharts option
  ASSETS                              ECharts 的 CDN 地址(本地已有缓存,实际不联网)

只实现了「竖向柱状图 / 折线图 + 左轴右轴 + 堆叠」这一族,原包 report/ 只用这些。
display/ 里的 Tiles、Selector 没有实现,调用会给出明确报错。
"""
from __future__ import annotations

import sys
import types

import numpy as np

# 同一概念同一颜色:正红负绿(国内习惯),其余用固定调色板
POS, NEG = "#E74C3C", "#1BAF7A"
PALETTE = ["#2a78d6", "#eb6834", "#1baf7a", "#9b59b6", "#d4a017",
           "#17a2b8", "#c0392b", "#7f8c8d", "#d35400", "#34495e"]
CDN = "https://cdn.jsdelivr.net/npm/echarts@5/dist/echarts.min.js"


class Chart:
    """和平台 bigquant.charts.Chart 同形的轻量对象。"""

    def __init__(self, declaration, rows, height=None):
        self.declaration = dict(declaration)
        self.rows = list(rows)
        self.height = height

    def option(self):
        return option(self.declaration, self.rows)

    def __repr__(self):
        return f"<Chart {self.declaration.get('type')} {self.declaration.get('title')!r} rows={len(self.rows)}>"


def _num(v):
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if np.isnan(f) else f


def option(decl, rows):
    """把声明翻译成 ECharts option。

    decl 里用到的字段
      type       "bar" / "line"
      x          横轴取哪一列(类目)
      series     [{"key","label","color","signed","axis","type","unit"}]
      title      图内标题
      stacked    True = 同组堆叠
      rotate     横轴标签旋转角度
      range      左轴 [min, max];range_right 右轴 [min, max]
      signed     True = 按数值正负上色
    """
    xkey = decl.get("x")
    cats = [str(r.get(xkey)) for r in rows] if xkey else [str(i + 1) for i in range(len(rows))]
    ss = decl.get("series") or []
    has_right = any(s.get("axis") == "right" for s in ss)
    signed_all = bool(decl.get("signed", False))
    stacked = bool(decl.get("stacked", False))
    unit = next((s.get("unit") for s in ss if s.get("unit")), "%")

    series, names = [], []
    for k, s in enumerate(ss):
        key = s.get("key")
        name = s.get("label") or str(key)
        names.append(name)
        data = [_num(r.get(key)) for r in rows]
        color = s.get("color") or PALETTE[k % len(PALETTE)]
        signed = bool(s.get("signed", signed_all))
        item = {"name": name, "type": s.get("type", decl.get("type", "bar")), "data": data}
        if stacked:
            item["stack"] = "total"
        if s.get("axis") == "right":
            item["yAxisIndex"] = 1
        if item["type"] == "line":
            item["symbol"] = "none"
            item["lineStyle"] = {"width": 2, "color": color}
            item["itemStyle"] = {"color": color}
        elif signed:
            item["itemStyle"] = {"color": _fn_color()}
        else:
            item["itemStyle"] = {"color": color, "borderColor": "#fff", "borderWidth": 0.5}
        if stacked and len(rows) <= 12:
            item["label"] = {"show": True, "position": "inside", "color": "#fff",
                             "fontSize": 11, "formatter": "{c}"}
        series.append(item)

    yaxis = [{"type": "value", "axisLabel": {"fontSize": 11}, "splitLine": {"lineStyle": {"color": "#eee"}}}]
    r = decl.get("range")
    if r:
        yaxis[0]["min"], yaxis[0]["max"] = r[0], r[1]
    if has_right:
        y2 = {"type": "value", "position": "right", "axisLabel": {"fontSize": 11}, "splitLine": {"show": False}}
        rr = decl.get("range_right")
        if rr:
            y2["min"], y2["max"] = rr[0], rr[1]
        yaxis.append(y2)

    grid_top = 52 if len(ss) > 1 else 20
    return {
        "title": {"text": decl.get("title", ""), "left": "center", "top": 2,
                  "textStyle": {"fontSize": 12, "fontWeight": "normal", "color": "#333"}},
        "legend": {"data": names, "top": 24, "itemWidth": 12, "itemHeight": 8,
                   "itemGap": 10, "textStyle": {"fontSize": 11}, "show": len(ss) > 1},
        "tooltip": {"trigger": "axis", "axisPointer": {"type": "shadow"}, "confine": True,
                    "textStyle": {"fontSize": 12}},
        "grid": {"left": 52, "right": 52 if has_right else 16, "top": grid_top, "bottom": 46 if decl.get("rotate") else 28},
        "xAxis": {"type": "category", "data": cats,
                  "axisLabel": {"fontSize": 11, "interval": 0, "rotate": decl.get("rotate", 0) or 0},
                  "axisTick": {"show": False}},
        "yAxis": yaxis[0] if len(yaxis) == 1 else yaxis,
        "series": series,
    }


def _fn_color():
    """按正负上色的函数 ECharts 支持 callback,但序列化成 JSON 会被丢掉,
    所以改用 visualMap 更稳;这里保留接口,统一由 _signed_colors 处理。"""
    return POS


def option_with_sign(decl, rows):
    """带正负配色的版本:给每条 series 预先算好颜色数组(避免用 JS 回调)。"""
    o = option(decl, rows)
    ss = decl.get("series") or []
    signed_all = bool(decl.get("signed", False))
    for k, (s, ser) in enumerate(zip(ss, o["series"])):
        if not bool(s.get("signed", signed_all)) or s.get("color"):
            continue
        ser["data"] = [{"value": v, "itemStyle": {"color": POS if (v or 0) >= 0 else NEG}} if v is not None else None
                       for v in ser["data"]]
    return o


def install():
    """把替身挂到 bigquant 包上(不覆盖 bigquant 本身,只补 charts 子模块)。

    没装 bigquant 时自己造一个空壳,保证 `import xxybacktest` 不因为缺这个可选依赖而失败。
    """
    try:
        import bigquant
    except ImportError:
        bigquant = types.ModuleType('bigquant')
        sys.modules['bigquant'] = bigquant

    if getattr(bigquant, "_xxy_charts_shim", False):
        return

    charts = types.ModuleType("bigquant.charts")
    charts.Chart = Chart
    charts.ASSETS = {"echarts": CDN}

    class _Unsupported:
        def __init__(self, *a, **k):
            raise NotImplementedError(
                f"本地替身只实现了 report/ 需要的 Chart;{type(self).__name__} 属于 display/ 那一套,"
                "需要的话再单独补")

    charts.Tiles = type("Tiles", (_Unsupported,), {})
    charts.Selector = type("Selector", (_Unsupported,), {})

    ech = types.ModuleType("bigquant.charts._echarts")
    ech.option = option_with_sign
    charts._echarts = ech

    sys.modules["bigquant.charts"] = charts
    sys.modules["bigquant.charts._echarts"] = ech
    bigquant.charts = charts
    bigquant._xxy_charts_shim = True
