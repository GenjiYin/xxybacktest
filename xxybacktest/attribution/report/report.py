"""AttrReport:拿到指标表和 meta,出仪表盘页面和每张图一句解读。

    rep = AttrReport(inputs, meta)            # inputs、meta 通常来自 build_inputs;也可以自己拼,格式见下
    rep.show()                                # notebook 里显示
    rep.explain()                             # 只要文字:[(节标题, 结论, 提示或 None), ...]
    rep.save("归因报告.html")                  # 存成自包含 HTML,打开时不访问外网
    AttrReport(inputs, meta, thresholds={"style": 0.8})   # 覆盖解读用的阈值,见 text.THRESHOLDS

inputs 的键
  exposure_daily  {"dates": [日期字符串], "portfolio": DataFrame, "benchmark": DataFrame}  最近一段每天的风格因子暴露(行是日期,列是因子)
  factor_return   DataFrame[因子, 区间累计收益(%)]        最近一段每日因子收益复利累乘
  factor_contrib  DataFrame[因子, 总资产口径(%), 主动口径(%)]  最近一段每日贡献复利累乘:总资产 = 组合暴露 × 因子收益,主动 = (组合 − 基准暴露) × 因子收益
  risk            {"cr","exposure","mcr","sigma"}         barra 结果里同名的指标表:cr、mcr 的行是因子,列是总风险/主动风险;exposure 的列是组合/基准/主动;sigma 是 Series[组合波动率, 基准波动率, 跟踪误差]
  style, industry 因子名列表
  brinson_month   {"summary": DataFrame[收益, 百分点](行业配置收益/现金配置收益/选择收益), "industry": DataFrame[行业, 配置收益, 选择收益, 主动权重, 基准收益, 组合权重]}
                  可选 "summary_total" / "industry_total":同一段的总资产口径(基准收益/配置/选择,合计=组合累计收益);没有就只出主动口径
  brinson_yearly  DataFrame[年度, 配置收益, 选择收益]
                  可选 基准收益 / 配置收益(总) / 选择收益(总) / 组合收益 四列,有则分年度图也能切口径
meta 的键:benchmark, asof, month_label, month_range, month_days, yearly_label;可选 strategy(没有或 None 时标题里写"组合")、yearly_note
"""
import html as _html

from .charts_build import build_charts
from .page import render_html
from .text import SCOPE, THRESHOLDS, interpret

NEED_INPUTS = ("exposure_daily", "factor_return", "factor_contrib", "risk", "style", "industry", "brinson_month", "brinson_yearly")
NEED_META = ("benchmark", "asof", "month_label", "month_range", "month_days", "yearly_label")
DEFAULT_WHO = "组合"      # meta 里没有策略名(或是 None)时,标题和图名里用它


class AttrReport:
    def __init__(self, inputs, meta, thresholds=None):
        miss = [k for k in NEED_INPUTS if k not in inputs] + [f"meta.{k}" for k in NEED_META if k not in meta]
        if miss:
            raise ValueError(f"缺少 {miss}")
        self.i, self.m = inputs, {**meta, "strategy": meta.get("strategy") or DEFAULT_WHO}
        self.th = {**THRESHOLDS, **(thresholds or {})}
        self.text = interpret(inputs, self.m, self.th)
        self.charts = build_charts(inputs, self.m, self.text)

    def explain(self):
        """[(节标题, 结论, 提示或 None)]。风险那一节每个口径、因子类型的组合各一条。"""
        t, m = self.text, self.m
        out = [(f"因子暴露 · {k}", *t["exposure"][v]) for k, v in (("主动管理口径", "active"), ("总资产口径", "total"))]
        out += [("因子收益", *t["factor_return"])]
        out += [(f"因子收益贡献 · {k}", *t["factor_contrib"][v]) for k, v in (("主动管理口径", "active"), ("总资产口径", "total"))]
        out += [(f"CR、MCR、暴露 · {SCOPE[ck]} · {gk}", *v) for (ck, gk), v in t["risk"].items()]
        out += [(f"Brinson({m['month_label']}) · 主动管理口径", *t["month"]["active"]),
                (f"Brinson({m['month_label']}) · 总资产口径", *t["month"]["total"]),
                (f"Brinson({m['yearly_label']}) · 主动管理口径", *t["yearly"]["active"]),
                (f"Brinson({m['yearly_label']}) · 总资产口径", *t["yearly"]["total"])]
        return out + ([("口径说明", m["basis_note"], None)] if m.get("basis_note") else [])

    def to_html(self):
        return render_html(self.i, self.m, self.text, self.charts)

    def save(self, path):
        with open(path, "w", encoding="utf-8") as f:
            f.write(self.to_html())
        return path

    def show(self, height=980):
        """notebook 里显示:自包含页面放进 iframe(srcdoc),不依赖外网。需要 IPython。"""
        from IPython.display import HTML, display
        h = self.to_html()
        fit = ("<script>(function(){function f(){try{window.frameElement.style.height=(document.documentElement.scrollHeight+4)+'px'}catch(e){}}"
               "addEventListener('load',f);if(window.ResizeObserver)new ResizeObserver(f).observe(document.body);setInterval(f,800)})()</script>")
        i = h.rindex("</body>")
        display(HTML(f'<iframe style="width:100%;height:{height}px;border:1px solid #ddd;border-radius:8px" srcdoc="{_html.escape(h[:i] + fit + h[i:], quote=True)}"></iframe>'))
