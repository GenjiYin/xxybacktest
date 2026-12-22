# -*- coding: utf-8 -*-
"""绩效归因的统一入口。

一行拿到 Barra 风险/收益归因 + Brinson 三效应 + 一份可交互 HTML 报告。

用法::

    from xxybacktest import attribute

    ctx = run_backtest(..., benchmark="000300.SH")
    att = attribute(ctx)                # notebook 里自动生成并内嵌报告(约 43KB)
    att.summary()                       # 终端看结论(四个数 + 三个必看)
    att.report("xx.html")               # 落一份 1.1MB 自包含 HTML
    att.tables["因子收益归因(汇总)"]      # 直接拿表

四个出口: ``summary()`` / ``report()`` / ``save()`` / ``tables``。

数据从哪来
----------
**不用传数据路径。** ``attribute(ctx)`` 自动沿用这次回测的 ``data_path``
(``Data._data_path``);只有单独对一份外部持仓做归因时,才需要 ``data="..."``
或设环境变量 ``XXY_DATA``,都没有就回落 ``./data``(与 ``Data.init_db`` 一致)。

两类数据、两级能力:

===========  ==========================================  ==============================
数据          表                                          能跑什么
===========  ==========================================  ==============================
基础           daily_bar / index_weight / trading_days    Brinson: 配置 / 现金 / 选择(BF)
行业归属       stock_industry_component(申万一级)          给 Brinson 提供行业;没有则用
             或 exposure 的 31 个行业哑变量                exposure 里的那套(口径一致)
风险模型       exposure / factor_return / specific_return Barra: 波动归因 + 因子分解
===========  ==========================================  ==============================

后三张是商业风险模型数据,开源版不带。缺了不报错:自动只跑 Brinson 并给警告,
``check_data()`` 可以随时查看当前数据目录缺什么。

设计要点
--------
* **能力探测 + 自动降级**:缺风险表 → 只跑 Brinson;持仓在 ``exposure`` 的覆盖率低于 5%
  → 同样只跑 Brinson 并给出警告,不抛错——全 ETF 组合仍然能看到配置/选择效应。
* **失败分级**:用法错(没有持仓快照/收益率)直接抛;数据不足降级 + 警告;
  **对账不过永远抛错**——一份看起来对但数字错的报告比没有报告更糟。
* **口径分离**:Barra 的主动收益基于回测真实收益,Brinson 的分解树基于重建持仓
  (昨收 × 当日收益,不含手续费)。两者差值就是交易成本,``summary()`` 会分开标注。
"""
from __future__ import annotations

import html
import warnings
from pathlib import Path

import pandas as pd

from . import local  # noqa: F401  必须最先:给 bigquant.charts 装本地替身
from .local import positions as _pos
from .local import provider as _provider

ECHARTS_CDN = "https://cdn.jsdelivr.net/npm/echarts@6.1.0/dist/echarts.min.js"
DEFAULT_BENCH = "000300.SH"
COVERAGE_MIN = 0.05          # 低于这个覆盖率就不跑 Barra(只剩 Brinson)


# ---------------------------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------------------------
def _norm_bench(code):
    """'000300' -> '000300.SH';已经是带后缀的原样返回。"""
    if not code:
        return None
    code = str(code).strip()
    if "." in code:
        return code
    if code.startswith(("000", "6")):
        return code + ".SH"
    if code.startswith(("3", "0", "8", "4")):
        return code + ".SZ"
    return code


def _in_notebook():
    try:
        from IPython import get_ipython

        shell = get_ipython()
        return shell is not None and shell.__class__.__name__ == "ZMQInteractiveShell"
    except Exception:
        return False


def _swap_echarts(doc, url=ECHARTS_CDN):
    """把报告里内嵌的 ECharts 库换成 CDN 引用,输出从 1.1MB 降到 30KB 左右。"""
    import re

    blocks = list(re.finditer(r"<script[^>]*>(.*?)</script>", doc, re.S))
    if not blocks:
        return doc
    big = max(blocks, key=lambda m: len(m.group(1)))
    if len(big.group(1)) < 200_000:          # 不像完整的库,别乱换
        return doc
    return doc[: big.start()] + f'<script src="{url}"></script>' + doc[big.end():]


def _iframe(doc, height):
    """把一段 HTML 包成 iframe srcdoc 返回。

    裸 div 直接塞进 notebook 输出有两个坑:①VS Code / 深色主题下会被宿主 CSS 串味,
    出现"白底白字"整块看不见;②单元格里同时有别的输出时容易挤成一团。iframe 是独立
    文档,样式和主题都隔离,和 8 图报告走同一套渲染路径。
    """
    head = doc.lstrip()[:300].lower()
    if "<html" not in head:
        doc = ("<!doctype html><html><head><meta charset='utf-8'><style>"
               "html,body{margin:0;padding:0;background:#fff;color:#1f2328;"
               "font:13px/1.6 -apple-system,BlinkMacSystemFont,'Segoe UI',"
               "'PingFang SC','Microsoft YaHei',sans-serif}"
               "body{padding:2px}</style></head><body>" + doc + "</body></html>")
    return (f'<iframe style="width:100%;height:{height}px;border:0;'
            f'border-radius:8px;background:#fff;display:block" '
            f'srcdoc="{html.escape(doc, quote=True)}"></iframe>')


def _data_root(data):
    """数据根目录:显式传入 > 回测用过的目录(Data._data_path) > provider 默认值。"""
    if data:
        return str(data)
    try:
        from ..data import Data

        p = getattr(Data, "_data_path", None)
        if p:
            return str(p)
    except Exception:
        pass
    return None


# ---------------------------------------------------------------------------------------------
# 数据就绪探测:开源版最需要的东西——别人没有你的风险模型数据,得先告诉他缺什么
# ---------------------------------------------------------------------------------------------
_NEEDS = [
    # (表, 中文名, 影响到哪层, 用途)
    ("daily_bar", "日线行情", "both", "算个券日收益(close × adjust_factor,除权日不出假跌)"),
    ("index_weight", "指数成分权重", "both", "算基准的行业权重与基准收益"),
    ("trading_days", "交易日历", "both", "对齐持仓日与收益日"),
    ("exposure", "因子暴露", "barra", "波动归因 + 因子收益分解;也提供行业归属"),
    ("stock_industry_component", "申万行业分类", "brinson", "没有 exposure 时用它的申万一级行业"),
    ("factor_return", "因子收益", "barra", "因子收益归因"),
    ("specific_return", "特异收益", "barra", "估特异风险"),
]


def check_data(data=None, verbose=True):
    """探测归因所需的数据表是否齐备,返回 dict 并打印一张清单。

    ::

        from xxybacktest.attribution import check_data
        check_data()                    # 用 attribute() 会自动定位的同一个目录
        check_data("D:/mydata")

    只想跑 Brinson(配置/现金/选择)时,只需要前 3 张表 + 一张行业表;
    Barra(波动归因/因子分解)额外需要 exposure + factor_return + specific_return,
    这三张是商业风险模型数据,开源用户通常没有——没有就只跑 Brinson,不影响主流程。
    """
    root = _data_root(data)
    if root:
        _provider.set_root(root)
    root = str(_provider.DATA_ROOT)

    if not Path(root).exists():
        out = {"数据目录": root, "Brinson 可跑": False, "Barra 可跑": False, "错误": "目录不存在"}
        if verbose:
            print(f"归因数据检查   数据目录不存在:{root}")
            print("  指定方式:attribute(ctx) 会自动沿用回测的 data_path;")
            print("           也可 attribute(ctx, data=\"你的数据目录\") 或设环境变量 XXY_DATA")
        return out

    have = {}
    for table, cn, layer, _ in _NEEDS:
        ok = _provider.has_table(table)
        span = ""
        if ok:
            try:
                r = _provider._range(table)
                span = f"{pd.Timestamp(r[0]).date()} ~ {pd.Timestamp(r[1]).date()}"
            except Exception:
                span = "读取失败"
        have[table] = {"表": cn, "存在": ok, "区间": span, "层": layer}

    barra_ok = all(have[t]["存在"] for t in ("daily_bar", "index_weight", "trading_days",
                                            "exposure", "factor_return", "specific_return"))
    industry_ok = have["exposure"]["存在"] or have["stock_industry_component"]["存在"]
    brinson_ok = all(have[t]["存在"] for t in ("daily_bar", "index_weight", "trading_days")) and industry_ok

    out = {"数据目录": root, "Brinson 可跑": brinson_ok, "Barra 可跑": barra_ok}

    if verbose:
        print(f"归因数据检查   {root}")
        print("-" * 74)
        for t in ("daily_bar", "index_weight", "trading_days", "stock_industry_component",
                  "exposure", "factor_return", "specific_return"):
            h = have[t]
            flag = "OK  " if h["存在"] else "缺失"
            print(f"  [{flag}] {t:26s} {h['表']:8s} {h['区间']}")
        print("-" * 74)
        print(f"  Brinson(配置/现金/选择)  {'可以' if brinson_ok else '不行'}")
        print(f"  Barra(波动/因子分解)    {'可以' if barra_ok else '不行'}")
        basic_ok = all(have[t]["存在"] for t in ("daily_bar", "index_weight", "trading_days"))
        if not basic_ok:
            lack = [t for t in ("daily_bar", "index_weight", "trading_days") if not have[t]["存在"]]
            print(f"  基础表缺 {'/'.join(lack)}:归因连基准和个股收益都算不出来,先把这三张补上")
        elif not industry_ok:
            print("  行业表缺失:配置效应算不了,补 exposure 或 stock_industry_component 任一张")
        if basic_ok and not barra_ok:
            print("  Barra 三张表(exposure/factor_return/specific_return)属商业风险模型数据,开源版不带;")
            print("  没有也能用:attribute(ctx) 会自动只跑 Brinson 并给出警告")
    return out


_MODEL_FLOOR = {}


def _risk_model_floor():
    """本地风险模型真正能出数的第一天(原始表起点 ≠ 能算起点)。

      · 因子协方差 F:用 t 之前 252 天 EWMA 估,至少 20 天历史才有第一条 → 2020-02-18
      · 特异风险 s:EWM(min_periods=40),至少要 40 天观测 → 2020-03-16

    取两者较晚者。估不出来(缺数据/构缓存失败)返回 None,退回到原始表起点。
    """
    if "v" in _MODEL_FLOOR:
        return _MODEL_FLOOR["v"]
    lo = None
    try:
        from .local import risk_model

        rt = risk_model.tables()
        cov_lo = min(pd.Timestamp(str(k)) for k in rt.cov) if rt.cov else None
        nn = rt.srisk.notna().sum(axis=1)
        sr_lo = nn.index[nn.to_numpy() > 0].min() if len(nn) and nn.max() > 0 else None
        for d in (cov_lo, sr_lo):
            if d is not None:
                lo = d if lo is None else max(pd.Timestamp(lo), pd.Timestamp(d))
    except Exception:
        lo = None
    _MODEL_FLOOR["v"] = lo
    return lo


def _risk_tables_floor():
    """Barra 真正能开始算的第一天 = max(三张表起点, 风险模型可估起点)。

    三张原始表的起点实测 exposure 2020-01-10、因子收益/特异收益 2020-01-13;
    但协方差要 20 天、特异风险要 40 天历史,所以实际最早 2020-03-16。
    任一张表缺失返回 None——缺表就没有风险模型,不值得再谈"起点"。
    """
    lo = None
    for table in ("exposure", "factor_return", "specific_return"):
        r = _provider._range(table)
        if r is None or not r[2]:
            return None
        d = pd.Timestamp(r[0])
        lo = d if lo is None else max(lo, d)
    m = _risk_model_floor()
    if m is not None:
        lo = max(lo, pd.Timestamp(m))
    return lo


def _first_covered_date(pos, floor, min_ratio=0.5):
    """找第一个"持仓权重有 min_ratio 以上落在 exposure 里"的交易日。

    光把 start 挪到风险数据起点是不够的:早期 exposure 只覆盖 3600 只左右,小盘/微盘
    持仓常常不在里面,强行归因会直接报"风险数据缺这些持仓日"。这里按权重占比探测。
    """
    p = pos.copy()
    p["date"] = pd.to_datetime(p["date"]).dt.normalize()
    if floor is not None:
        p = p[p["date"] >= pd.Timestamp(floor)]
    if p.empty:
        return None
    codes = sorted(set(p["instrument"]))
    try:
        exp = _provider.exposure(codes, str(p["date"].min().date()), str(p["date"].max().date()))
    except Exception:
        return None
    if exp is None or exp.empty:
        return None
    covered = exp.groupby(pd.to_datetime(exp["date"]).dt.normalize())["instrument"].agg(set)

    # 还有一道隐性门槛:本地因子协方差用 EWMA 估,要有 20 天历史才有第一条,
    # 所以"表里有数据"不等于"能算"。这一层的可用日期只有 risk_model 知道。
    ok_dates = None
    try:
        from .local import risk_model

        rt = risk_model.tables()
        ok_dates = {pd.Timestamp(str(k)) for k in rt.cov}
        ok_dates &= {pd.Timestamp(x).normalize() for x in rt.srisk.index}
        # 特异风险前 39 行是全 NaN(观测不足),srisk.index 里有这些日期但算不出 s,
        # 必须按"模型真正能出数的第一天"再卡一次,否则探测会挑中一个照样报错的日子。
        mfloor = _risk_model_floor()
        if mfloor is not None:
            ok_dates = {d for d in ok_dates if d >= pd.Timestamp(mfloor)}
    except Exception:
        ok_dates = None

    for d, g in p.groupby("date"):
        if ok_dates is not None and d not in ok_dates:
            continue
        tot = g["hold_percent"].sum()
        if not tot:
            continue
        hit = g.loc[g["instrument"].isin(covered.get(d, set())), "hold_percent"].sum()
        if hit / tot >= min_ratio:
            return d
    return None


def _resolve_source(source, benchmark, strategy):
    """把四种来源统一成 (performance, benchmark, strategy)。"""
    # 1) run_backtest 返回的 ctx
    if hasattr(source, "performance"):
        perf = source.performance
        bench = benchmark
        if str(bench).lower() == "auto":
            bench = getattr(getattr(source, "trade", None), "benchmark", None) or DEFAULT_BENCH
        name = strategy or getattr(getattr(source, "trade", None), "strategy", None) or "组合"
        return perf, _norm_bench(bench), name

    # 2) 直接给 performance
    if hasattr(source, "get") and not isinstance(source, dict) or (
        isinstance(source, dict) and "position_snapshots" in source
    ):
        bench = _norm_bench(DEFAULT_BENCH if str(benchmark).lower() == "auto" else benchmark)
        return source, bench, strategy or "组合"

    # 3) 模拟账户 id
    if isinstance(source, str):
        bench = _norm_bench(DEFAULT_BENCH if str(benchmark).lower() == "auto" else benchmark)
        x = _pos.from_account(source, bench)
        perf = {"position_snapshots": x["positions"].rename(
            columns={"current_qty": "volume", "hold_percent": "ratio"}).to_dict("records"),
            "returns": x["daily"].set_index("date")["today_return"],
            "bench_returns": None}
        return perf, bench, strategy or source

    raise TypeError(
        "source 只支持: run_backtest 返回的 ctx / ctx.performance / 模拟账户 id。"
        f"收到 {type(source).__name__}"
    )


# ---------------------------------------------------------------------------------------------
# 返回对象
# ---------------------------------------------------------------------------------------------
class Attribution:
    """一次归因的全部结果 + 四个出口(summary / report / save / tables)。"""

    def __init__(self, tables, meta, warnings_, coverage, strategy, period, benchmark, layers, method="BF"):
        self.tables = tables
        self.meta = meta
        self.warnings = list(warnings_)
        self.coverage = coverage
        self.strategy = strategy
        self.period = period
        self.benchmark = benchmark
        self.layers = tuple(layers)
        self.method = method          # Brinson 口径,报告和分解树都用它,避免两处不一致
        self._report = None
        self._report_path = None
        self._x = None

    def __repr__(self):
        lo, hi = self.period
        return (f"<Attribution {self.strategy} {pd.Timestamp(lo).date()}~"
                f"{pd.Timestamp(hi).date()} 覆盖 {self.coverage.get('平均覆盖', 0):.1%} "
                f"层 {'+'.join(self.layers)}>")

    # ---- 取数 ----
    def __getitem__(self, name):
        return self.tables[name]

    @property
    def barra(self):
        return self.tables

    # ---- 收益分解(汇总) ----
    def _split(self):
        out = {}
        if "因子收益归因(汇总)" in self.tables:
            v = self.tables["因子收益归因(汇总)"]["值"]
            out.update({"风格": v.get("风格因子"), "行业": v.get("行业因子"),
                        "选股": v.get("选择效应"), "主动": v.get("主动收益")})
        if "收益分解树" in self.tables:
            t = self.tables["收益分解树"]
            col = "收益" if "收益" in t.columns else t.columns[-1]
            for src, key in (("总收益", "B_总"), ("持仓收益", "B_持仓"), ("基准收益", "B_基准"),
                             ("主动收益", "B_主动"), ("交易及其他", "B_交易"),
                             ("配置效应", "B_配置"), ("现金配置", "B_现金"), ("选择效应", "B_选择"),
                             ("交互效应", "B_交互"), ("基准口径差", "B_口径差")):
                if src in t.index:
                    out[key] = float(t.loc[src, col])
        return out

    def split(self):
        """收益分解的原始数字(小数),供二次分析。"""
        return self._split()

    # ---- 出口1:终端结论 ----
    def summary(self, verbose=True):
        s = self._split()
        line = "─" * 62
        print("=" * 62)
        print(f" {self.strategy}   基准 {self.benchmark or '无'}")
        lo, hi = self.period
        head = (f" 归因 {pd.Timestamp(lo).date()} ~ {pd.Timestamp(hi).date()}"
                f"   {self.meta.get('持仓天数', '')}个持仓日")
        if "barra" in self.layers:
            head += f"   覆盖 {self.coverage.get('平均覆盖', 0):.1%}"
        print(head)
        lay = " + ".join("Barra" if x == "barra" else "Brinson" for x in self.layers)
        print(f" 口径 {lay}" + ("" if "barra" in self.layers else
                               "   (没有风险模型数据,只拆配置/现金/选择,不做因子分解)"))
        print("=" * 62)

        if s.get("主动") is not None:
            print(f" 主动收益  {s['主动'] * 100:+.2f}%   [Barra 口径:回测真实收益]")
            print(f"   风格 {s['风格'] * 100:+7.2f}pp   行业 {s['行业'] * 100:+7.2f}pp"
                  f"   选股 {s['选股'] * 100:+7.2f}pp   (三项相加 = 主动收益)")
        if "B_总" in s:
            print(" 分解树   [Brinson 重建口径:昨收持仓 × 当日收益,不含手续费]")
            print(f"   总收益 {s['B_总'] * 100:+.2f}% = 持仓 {s['B_持仓'] * 100:+.2f}%"
                  f" + 交易及其他 {s['B_交易'] * 100:+.2f}%")
            print(f"   持仓 {s['B_持仓'] * 100:+.2f}% = 基准 {s['B_基准'] * 100:+.2f}%"
                  f" + 主动 {s['B_主动'] * 100:+.2f}%")
            if "B_配置" in s:
                # 按当前口径把实际存在的分项都打出来(BF:配置 + 现金 + 选择;BHB:配置 + 选择 + 交互),
                # 不让某一项悄悄漏掉——漏了就会看着"加不起来"。
                parts = [f"配置 {s['B_配置'] * 100:+.2f}"]
                for key, name in (("B_现金", "现金"), ("B_选择", "选择"), ("B_交互", "交互"), ("B_口径差", "基准口径差")):
                    if key in s:
                        parts.append(f"{name} {s[key] * 100:+.2f}")
                print(f"   主动 {s['B_主动'] * 100:+.2f}% = " + " + ".join(parts))
            if s.get("主动") is not None:
                gap = s["主动"] - s["B_主动"]
                print(f"   两口径差 {gap * 100:+.2f}pp  全部来自交易成本/成交价差,不可逐项对账")

        # 三个必看
        print(line)
        if "barra" in self.layers:
            print(f" ① 覆盖率 日均 {self.coverage.get('平均覆盖', 0):.1%}"
                  f" / 最差一天 {self.coverage.get('最差日覆盖', 0):.1%}")
            miss_w = self.coverage.get("未覆盖权重", 0)
            if miss_w > 0.02:
                cs = self.coverage.get("未覆盖标的", [])[:5]
                print(f"    跨期累计未覆盖 {len(self.coverage.get('未覆盖标的', []))} 只、"
                      f"权重 {miss_w:.1%}: {', '.join(cs)}")
        tr = s.get("B_交易")
        if tr is not None:
            print(f" ② 交易及其他 {tr * 100:+.2f}pp  (手续费/滑点/收盘价差,不能与分项逐项对账)")
        rc = {k: v for k, v in (self.meta.get("对账") or {}).items() if isinstance(v, float)}
        if rc:
            worst = max(rc.values())
            print(f" ③ 对账 {'通过' if worst < 1e-9 else '未通过'}  最大误差 {worst:.1e}"
                  f"  ({len(rc)} 条恒等式)")
        if self.warnings:
            print(line)
            for w in self.warnings[:4]:
                print(f" · {w[:70]}")
        print("=" * 62)
        return None                     # 不返回数字,免得 notebook 把 dict 也打出来;要数字用 att.split()

    # ---- 出口2:报告 ----
    def report(self, path=None):
        if self._report is None:
            if "barra" not in self.layers:
                raise ValueError(
                    "HTML 报告的「风格因子与风险」页要用因子暴露数据(exposure 表),"
                    "当前没有风险模型数据,出不了报告。\n"
                    "  纯 Brinson 的结论看 att.summary() 或 att.tables,信息是完整的。")
            from .report import run_report

            x = self._x
            self._report = run_report(x["positions"], self.benchmark, strategy=self.strategy, method=self.method)
        if path:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            self._report.save(path)
            self._report_path = str(path)
        return self._report

    def save(self, out_dir="output"):
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        p = out_dir / f"{self.strategy}_归因报告.html"
        self.report(str(p))
        return p

    # ---- 出口3:notebook 内嵌 ----
    BRINSON_HEIGHT = 380

    def _repr_html_(self, assets="cdn", height=900):
        if "barra" not in self.layers:
            return _iframe(self._html_brinson_only(), self.BRINSON_HEIGHT)
        doc = self.report().to_html()
        if assets == "cdn":
            doc = _swap_echarts(doc)
        return _iframe(doc, height)

    def show(self, fmt="html", assets="cdn"):
        """手动把归因结果显示到 notebook 输出里(不依赖 attribute 的自动显示)。

        fmt="html"      卡片/报告,iframe 渲染(样式最好)
        fmt="markdown"  Markdown 表格,任何前端都能显示(HTML 输出被拦时用这个)
        """
        from IPython.display import HTML, Markdown, display

        if fmt == "markdown":
            display(Markdown(self._markdown_card()))
            return self
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", message=".*IFrame.*")
            display(HTML(self._repr_html_(assets=assets)))
        return self

    def _markdown_card(self):
        """纯 Markdown 版的结论表:不依赖 iframe/HTML 渲染,前端再挑剔也能看见。"""
        s = self._split()
        lo, hi = self.period
        out = [f"**{self.strategy}** ｜ 基准 {self.benchmark or '无'} ｜ "
               f"{pd.Timestamp(lo).date()} ~ {pd.Timestamp(hi).date()}", ""]
        rows = [("总收益", "B_总", "重建持仓口径,不含手续费"),
                ("基准收益", "B_基准", ""),
                ("主动收益", "B_主动", "= 配置 + 现金 + 选择" if "B_现金" in s else "= 配置 + 选择 + 交互"),
                ("　配置效应", "B_配置", "行业权重偏离基准,按相对基准收益计"),
                ("　现金配置", "B_现金", "少持仓位的机会成本"),
                ("　选择效应", "B_选择", "行业内选股" if "B_交互" in s else "行业内选股(含交互)"),
                ("　交互效应", "B_交互", "配置与选择交叉项"),
                ("交易及其他", "B_交易", "手续费/滑点/收盘价差")]
        if any(k in s for k in ("B_总", "B_配置")):
            out += ["| 项目 | 数值 | 说明 |", "|:--|--:|:--|"]
            for cn, key, tip in rows:
                if key in s:
                    out.append(f"| {cn} | {s[key] * 100:+.2f}% | {tip} |")
        elif s.get("主动") is not None:
            out += ["| 项目 | 数值 |", "|:--|--:|",
                    f"| 主动收益 | {s['主动'] * 100:+.2f}% |",
                    f"| 　风格 | {s['风格'] * 100:+.2f}pp |",
                    f"| 　行业 | {s['行业'] * 100:+.2f}pp |",
                    f"| 　选股 | {s['选股'] * 100:+.2f}pp |"]
        if self.warnings:
            out += ["", *[f"> ⚠️ {w}" for w in self.warnings[:3]]]
        return "\n".join(out)

    def _html_brinson_only(self):
        """没有风险数据时的摘要卡:不出 8 图报告,只把 Brinson 的账算给你看。"""
        s = self._split()
        lo, hi = self.period

        def row(k, v, tip=""):
            c = "#c0392b" if v > 0 else ("#2e8b57" if v < 0 else "#666")
            return (f'<tr><td style="padding:5px 10px;color:#555">{k}</td>'
                    f'<td style="padding:5px 10px;text-align:right;font-variant-numeric:tabular-nums;'
                    f'color:{c};font-weight:600">{v * 100:+.2f}%</td>'
                    f'<td style="padding:5px 10px;color:#999;font-size:11px">{tip}</td></tr>')

        rows = ""
        if "B_总" in s:
            rows += row("总收益", s["B_总"], "重建持仓口径,不含手续费")
            rows += row("基准收益", s["B_基准"])
            rows += row("主动收益", s["B_主动"], "= 配置 + 现金 + 选择" if "B_现金" in s else "= 配置 + 选择 + 交互")
        if "B_配置" in s:
            rows += row("　配置效应", s["B_配置"], "行业权重偏离基准,按相对基准收益计")
            if "B_现金" in s:
                rows += row("　现金配置", s["B_现金"], "少持仓位的机会成本")
            rows += row("　选择效应", s["B_选择"], "行业内选股" if "B_交互" in s else "行业内选股(含交互)")
            if "B_交互" in s:
                rows += row("　交互效应", s["B_交互"], "配置与选择交叉项")
        if "B_交易" in s:
            rows += row("交易及其他", s["B_交易"], "手续费/滑点/收盘价差")

        warn = "".join(
            f'<div style="padding:6px 10px;color:#8a6d3b;background:#fcf8e3;'
            f'border-left:3px solid #f0ad4e;margin:4px 0;font-size:12px">{html.escape(w)}</div>'
            for w in self.warnings[:3])

        return f"""<div style="border:1px solid #e3e5e8;border-radius:8px;overflow:hidden;
font:13px/1.6 -apple-system,BlinkMacSystemFont,'Segoe UI','PingFang SC','Microsoft YaHei',sans-serif;
background:#fff;width:100%;box-sizing:border-box">
  <div style="padding:12px 16px;background:#f7f8fa;border-bottom:1px solid #e3e5e8">
    <div style="font-weight:600;font-size:14px;color:#1f2328">{html.escape(self.strategy)}
      <span style="font-weight:400;color:#8b949e;font-size:12px;margin-left:8px">
      基准 {html.escape(str(self.benchmark or '无'))} · {pd.Timestamp(lo).date()} ~ {pd.Timestamp(hi).date()}</span></div>
    <div style="color:#8b949e;font-size:12px;margin-top:2px">
      口径 Brinson(配置/现金/选择)——调用方数据里没有风险模型表,未做因子分解</div>
  </div>
  <table style="width:100%;border-collapse:collapse">{rows}</table>
  <div style="padding:8px 12px">{warn}</div>
</div>"""


# ---------------------------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------------------------
def attribute(source, *, benchmark="auto", start=None, end=None,
              layers=("barra", "brinson"), method="BF", risk_data=None, data=None,
              strict=False, strategy=None, inline="auto", assets="cdn",
              show=None, keep_reports=3):
    """一行做完整归因。

    参数
      source       run_backtest 的 ctx / ctx.performance / 模拟账户 id
      benchmark    "auto" 取 ctx.trade.benchmark,也可显式传 "000905.SH"
      start,end    归因区间,默认持仓首日 ~ 最后持仓日
      layers       要跑的层:"barra" / "brinson"
      method       Brinson 口径 "BF"(默认)或 "BHB"。报告页和分解树用同一个,不会一处 BF 一处 BHB
      risk_data    风险表数据根(等价于 data,保留旧名)
      data         数据根目录。一般不传:自动沿用这次回测的 data_path;
                   没有回测上下文时依次看 data 参数 > 环境变量 XXY_DATA > ./data
      strict       True:覆盖率不足/缺表直接抛错;False:降级 + 警告
      inline       "auto" = notebook 里自动显示;"link" 只打印路径;False 不显示
      assets       "cdn" 内嵌约 43KB(需联网) / "inline" 1.1MB 全自包含
      keep_reports 磁盘上只保留最近 N 份报告,多余的进回收站(仅 save 时生效)

    返回 Attribution。
    """
    root = _data_root(data or risk_data)
    if root:
        _provider.set_root(root)

    perf, bench, name = _resolve_source(source, benchmark, strategy)
    x = _pos.from_performance(perf, bench)
    pos, daily, rep = x["positions"], x["daily"], x["report"]
    lo, hi = pos["date"].min(), pos["date"].max()

    cov = _pos.exposure_coverage(pos)
    warns = []
    tables = {}
    recon = {}
    rb = rr = None

    use_barra = "barra" in layers

    # 先看数据在不在。开源发行版里别人没有商业风险模型数据,这不是"用法错",是缺数据:
    # 降级到只跑 Brinson 并说清楚,而不是甩一个 duckdb 的 binder error。
    if use_barra:
        missing = [t for t in ("exposure", "factor_return", "specific_return")
                   if not _provider.has_table(t)]
        if missing:
            msg = (f"数据目录里没有 {'/'.join(missing)},Barra 波动归因与因子分解用不了,"
                   f"已跳过,只跑 Brinson(配置/现金/选择)。\n"
                   f"  这三张表是商业风险模型数据(因子暴露/因子收益/特异收益),"
                   f"开源版不带;自备后就能跑。\n"
                   f"  查看数据就绪状态:from xxybacktest.attribution import check_data; check_data()")
            if strict:
                raise ValueError(msg)
            warns.append(msg)
            use_barra = False
        elif _risk_tables_floor() is None:
            msg = "风险表存在但没有数据,Barra 归因跳过,只跑 Brinson"
            if strict:
                raise ValueError(msg)
            warns.append(msg)
            use_barra = False

    if use_barra and cov["平均覆盖"] < COVERAGE_MIN:
        msg = (f"因子暴露覆盖仅 {cov['平均覆盖']:.1%}(阈值 {COVERAGE_MIN:.0%}):"
               "波动归因与因子分解不成立,已跳过,只跑 Brinson")
        if strict:
            raise ValueError(msg)
        warns.append(msg)
        use_barra = False

    # 风险数据有起点限制,而且早期覆盖的股票也不全。这里探测"第一个真正能归因的交易日":
    # 三张表都有数据,且当天持仓权重有一半以上在 exposure 里。探测到了就自动从那天算,
    # 探测不到才报错——而不是把一段根本没有风险数据的区间硬算成一份看起来正常的报告。
    #
    # 只在 Barra 要跑的时候裁:纯 Brinson 用 daily_bar/index_weight/行业表,和时间晚两年的
    # 风险表没有关系,不该被一起拖后。
    if use_barra:
        floor = _risk_tables_floor()
        cur_lo = pd.Timestamp(start) if start else pd.Timestamp(pos["date"].min())
        if floor is not None and cur_lo < floor:
            ok = _first_covered_date(pos, floor)
            if ok is None:
                # 这段持仓没有任何一天能被风险数据覆盖 → 属于"数据不足",不是"用法错"。
                # 默认降级成只跑 Brinson,并把原因说清楚;strict=True 才抛。
                msg = (f"风险数据最早只有 {floor.date()},之后也没有一天能让一半以上持仓落在"
                       f"因子暴露表里,Barra 归因跳过,只跑 Brinson(配置/现金/选择)。\n"
                       f"  想跑 Barra:换一段风险数据覆盖更全的区间重跑回测(2020 年年中之后通常没问题)")
                if strict:
                    raise ValueError(msg)
                warns.append(msg)
                use_barra = False
            else:
                warns.append(
                    f"回测从 {cur_lo.date()} 开始,但风险数据最早只有 {floor.date()}、且早期覆盖不全;"
                    f"Barra 已自动从 {ok.date()} 起算,更早的部分没有算")
                start = ok.strftime("%Y-%m-%d")

    if use_barra:
        from .barra import run_barra_attribution

        rb = run_barra_attribution(pos, bench, start=start, end=end)
        tables.update(rb.tables)
        warns += rb.warnings
        recon["波动率恒等式"] = rb.meta["对账"]["波动率恒等式最大差"]
        recon["因子收益·单日"] = rb.meta["因子归因"]["单日恒等式最大差"]
        recon["因子收益·多期"] = rb.meta["因子归因"]["多期连接最大差"]

    if "brinson" in layers:
        from .brinson import run_brinson_attribution

        rr = run_brinson_attribution(pos, daily, bench, start=start, end=end,
                                     report=rep, method=method)
        tables.update(rr.tables)
        warns += rr.warnings
        m = rr.meta["对账"]
        recon["Brinson·单日"] = m["单日三效应最大差"]
        recon["Brinson·多期"] = m["多期连接最大差"]
        recon["分解树"] = m["收益分解树最大差"]

    used = tuple(l for l in layers if l != "barra" or use_barra)
    # 展示的区间要用"实际算了的区间",裁剪过之后不能还显示裁剪前的起点
    eff_lo = pd.Timestamp(start) if start else lo
    eff_hi = pd.Timestamp(end) if end else hi
    att = Attribution(tables, {"对账": recon}, warns, cov, name, (eff_lo, eff_hi), bench, used, method=method)
    att.meta["持仓天数"] = int(pos.loc[pd.to_datetime(pos["date"]) >= eff_lo, "date"].nunique())
    att._x = x

    # notebook 自动显示(生成报告 + 内嵌)
    want = show if show is not None else (inline == "auto" and _in_notebook())
    if want:
        from IPython.display import HTML, display

        if inline == "link":
            p = att.save("output")
            prune_reports("output", keep_reports)
            print(f"归因报告 -> {p}")
        elif "barra" not in att.layers:
            # 纯 Brinson 只有一张结论卡,用 Markdown 输出:不依赖 iframe/HTML 渲染,
            # 任何前端(VS Code / JupyterLab / 终端)都能显示,不会再出现整块空白。
            from IPython.display import Markdown

            display(Markdown(att._markdown_card()))
        else:
            # 注意:必须包 HTML(),直接 display(str) 会被当成 text/plain,iframe 就成了代码
            with warnings.catch_warnings():
                warnings.filterwarnings("ignore", message=".*IFrame.*")
                card = HTML(att._repr_html_(assets=assets))
                try:
                    display(card, clear=True)     # 重跑时覆盖上一次的输出(IPython ≥ 7.14)
                except TypeError:
                    display(card)
    return att


def prune_reports(out_dir="output", keep=3):
    """只保留最近 keep 份报告,其余进回收站(可恢复,不是硬删)。"""
    p = Path(out_dir)
    if not p.exists():
        return []
    files = sorted(p.glob("*_归因报告.html"), key=lambda f: f.stat().st_mtime, reverse=True)
    moved = []
    for f in files[keep:]:
        try:
            from send2trash import send2trash

            send2trash(str(f))
        except Exception:
            try:
                f.unlink()
            except Exception:
                continue
        moved.append(f.name)
    return moved
