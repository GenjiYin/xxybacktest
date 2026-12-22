"""
G1 + G2 + G3: 收益率序列处理 + 绩效指标计算 + 绩效展示

G1: 将回测主循环记录的原始净值比数据转为 pandas Series，
    并获取基准指数收益率序列。
G2: 基于 empyrical 库计算各类绩效指标（alpha, beta, sharpe 等），
    以及自算指标（SQN, roto, win_ratio, R2, information_ratio）。
G3: 在 Notebook 中展示回测曲线和绩效指标表。
    默认用 plotly 交互图（可框选缩放 / 悬停读数 / 时间轴滑块），
    未装 plotly 或显式指定时回退 matplotlib 静态图。
"""

import numpy as np
import pandas as pd
import empyrical as ep

from .data import Data


def _safe(value):
    """将 NaN / Inf 置为 0。"""
    if value is None or np.isnan(value) or np.isinf(value):
        return 0.0
    return float(value)


class Performance:
    @staticmethod
    def analyse(context):
        # 1. 策略收益率序列处理
        raw = pd.DataFrame(
            context.performance.returns,
            columns=["trade_date", "returns"],
        )
        raw["trade_date"] = pd.to_datetime(raw["trade_date"])
        raw = raw.set_index("trade_date")

        # 净值比 → 涨跌幅（1.02 → 0.02）
        returns = raw["returns"] - 1

        # 2. 基准收益率序列
        benchmark = context.trade.benchmark
        if benchmark is not None:
            # index_bar 中代码带后缀（如 000001.SH），裸代码需补 .SH
            if "." not in benchmark:
                benchmark = benchmark + ".SH"
            start_date = context.trade.start_time
            end_date = context.trade.end_time
            index_df = Data.get_index_daily(benchmark, start_date, end_date)
            index_df["trade_date"] = pd.to_datetime(index_df["trade_date"])
            index_df = index_df.set_index("trade_date")
            bench_returns = index_df["pct_chg"] / 100  # 百分比 → 小数
        else:
            bench_returns = None

        # 3. 写回 context
        context.performance.returns = returns
        context.performance.bench_returns = bench_returns

        # 4. 绩效指标计算 (G2)
        indicators = Performance._compute_indicators(
            returns, bench_returns, context
        )
        context.performance.indicators = indicators

    @staticmethod
    def _compute_indicators(returns, bench_returns, context):
        """计算全部绩效指标，返回 dict。"""
        ind = {}

        # --- empyrical 指标 ---
        ind["annual_return"] = _safe(ep.annual_return(returns, period="daily"))
        ind["cagr"] = _safe(ep.cagr(returns, period="daily"))
        ind["annual_volatility"] = _safe(
            ep.annual_volatility(returns, period="daily")
        )
        ind["sharpe"] = _safe(ep.sharpe_ratio(returns, period="daily"))
        ind["sortino"] = _safe(ep.sortino_ratio(returns, period="daily"))
        ind["calmar"] = _safe(ep.calmar_ratio(returns, period="daily"))
        ind["omega"] = _safe(ep.omega_ratio(returns))
        ind["max_drawdown"] = _safe(ep.max_drawdown(returns))
        ind["downside_risk"] = _safe(
            ep.downside_risk(returns, period="daily")
        )

        # alpha / beta 需要基准
        if bench_returns is not None and len(bench_returns) > 0:
            # 对齐日期（取交集）
            aligned = pd.DataFrame({
                "r": returns,
                "b": bench_returns,
            }).dropna()

            if len(aligned) > 1:
                r_aligned = aligned["r"]
                b_aligned = aligned["b"]
                alpha, beta = ep.alpha_beta(
                    r_aligned, b_aligned, period="daily"
                )
                ind["alpha"] = _safe(alpha)
                ind["beta"] = _safe(beta)

                # information_ratio：手动计算（empyrical 无此函数）
                # IR = mean(active_return) / std(active_return)
                active = r_aligned - b_aligned
                active_std = active.std()
                if active_std != 0:
                    ind["info_ratio"] = _safe(active.mean() / active_std)
                else:
                    ind["info_ratio"] = 0.0

                # R² — 策略收益率对基准收益率的回归 R²
                ss_res = ((r_aligned - b_aligned) ** 2).sum()
                ss_tot = ((r_aligned - r_aligned.mean()) ** 2).sum()
                if ss_tot != 0:
                    ind["R2"] = _safe(1 - ss_res / ss_tot)
                else:
                    ind["R2"] = 0.0
            else:
                ind["alpha"] = 0.0
                ind["beta"] = 0.0
                ind["info_ratio"] = 0.0
                ind["R2"] = 0.0
        else:
            ind["alpha"] = 0.0
            ind["beta"] = 0.0
            ind["info_ratio"] = 0.0
            ind["R2"] = 0.0

        # --- 自算指标 ---
        trade_num = context.performance.trade_num
        win = context.performance.win
        trade_returns = context.logs.trade_returns

        # win_ratio
        if trade_num > 0:
            ind["win_ratio"] = win / trade_num
        else:
            ind["win_ratio"] = 0.0
        context.performance.win_ratio = ind["win_ratio"]

        # roto — 总收益率 = total_value / starting_cash - 1
        starting_cash = context.portfolio.starting_cash
        if starting_cash != 0:
            ind["roto"] = context.portfolio.total_value / starting_cash - 1
        else:
            ind["roto"] = 0.0

        # SQN = sqrt(trade_num) * mean(trade_returns) / std(trade_returns)
        if trade_num > 1 and len(trade_returns) > 1:
            tr_arr = np.array(trade_returns, dtype=float)
            tr_std = tr_arr.std(ddof=1)
            if tr_std != 0:
                ind["sqn"] = _safe(
                    np.sqrt(trade_num) * tr_arr.mean() / tr_std
                )
            else:
                ind["sqn"] = 0.0
        else:
            ind["sqn"] = 0.0

        ind["trade_num"] = trade_num

        return ind

    # ------------------------------------------------------------------
    # G3: 绩效展示（Notebook 内调用）
    # ------------------------------------------------------------------

    @staticmethod
    def _series(context):
        """整理绘图用的四条序列：策略净值、基准净值、仓位、回撤。"""
        returns = context.performance.returns
        bench_returns = context.performance.bench_returns

        cum_strategy = (1 + returns).cumprod()

        cum_bench = None
        if bench_returns is not None and len(bench_returns) > 0:
            cum_bench = (1 + bench_returns).cumprod()

        raw_ratio = pd.DataFrame(
            context.performance.position_ratio,
            columns=["trade_date", "ratio"],
        )
        raw_ratio["trade_date"] = pd.to_datetime(raw_ratio["trade_date"])
        raw_ratio = raw_ratio.set_index("trade_date")
        pos_ratio = raw_ratio["ratio"]

        cum_max = cum_strategy.cummax()
        drawdown = (cum_strategy - cum_max) / cum_max

        return cum_strategy, cum_bench, pos_ratio, drawdown

    @staticmethod
    def plot(context, engine="plotly", write_html=None, show=True, renderer=None):
        """展示回测曲线与绩效指标表。

        参数
        ----
        engine : "plotly" | "matplotlib"
            默认 plotly —— 可框选缩放、悬停读数精确到日（YYYY-MM-DD）、
            带 1月/3月/6月/今年/全部 快捷区间按钮和底部时间滑块，
            并自动标注最大回撤的起止日期。
            plotly 未安装时自动回退 matplotlib 静态图。
        write_html : str | None
            额外把交互图另存为独立 HTML（默认不生成，图直接内嵌在
            Notebook 输出单元格里）。
        show : bool
            是否立即显示。False 时只返回 figure，方便自己再调布局。
        renderer : str | None
            一般不用给。图会走 mime bundle 内嵌在输出框里。
            如果输出框空白（多见于很老的经典 Notebook 6），
            试 renderer="notebook"；JupyterLab / VSCode 用默认即可。

        返回
        ----
        plotly.graph_objects.Figure（engine="plotly" 时）；否则 None。
        """
        if engine == "plotly":
            try:
                fig = Performance._build_plotly(context)
            except ImportError:
                print("[提示] 未安装 plotly，已回退 matplotlib。pip install plotly")
                fig = None
            if fig is not None:
                if write_html:
                    fig.write_html(write_html, include_plotlyjs="cdn")
                    print(f"[已保存] {write_html}")
                if show:
                    Performance._display(fig, renderer=renderer)
                Performance._show_table(context)
                return fig

        Performance._plot_mpl(context)
        Performance._show_table(context)
        return None

    @staticmethod
    def _display(fig, renderer=None):
        """把 figure 内嵌渲染到 Notebook 输出单元格。

        走 plotly 的 mime bundle（application/vnd.plotly.v1+json），
        这是 JupyterLab / VSCode / Notebook 7 都原生支持的方式，
        图直接出现在当前 cell 的输出框里，不弹窗、不落地文件。
        """
        try:
            from IPython import get_ipython
            from IPython.display import display
        except ImportError:
            print(
                "[提示] 未安装 IPython，图不会自动显示。"
                "可自行 fig.show() 或 Performance.plot(ctx, write_html='x.html')。"
            )
            return

        if get_ipython() is None:
            # 纯脚本环境：不主动弹浏览器，把 figure 交给调用方
            print(
                "[提示] 当前不在 Notebook 内核中，图未自动显示。"
                "可自行 fig.show() 或 Performance.plot(ctx, write_html='x.html')。"
            )
            return

        if renderer:
            fig.show(renderer=renderer)
        else:
            display(fig)

    @staticmethod
    def _build_plotly(context):
        """构建三联动子图的 plotly 交互图。"""
        from plotly.subplots import make_subplots
        import plotly.graph_objects as go

        cum_strategy, cum_bench, pos_ratio, drawdown = Performance._series(context)

        fig = make_subplots(
            rows=3,
            cols=1,
            shared_xaxes=True,
            vertical_spacing=0.07,
            row_heights=[0.56, 0.18, 0.26],
        )

        # 上图：累计净值
        fig.add_trace(
            go.Scatter(
                x=cum_strategy.index,
                y=cum_strategy.values,
                name="策略",
                mode="lines",
                line=dict(color="#d62728", width=1.8),
                hovertemplate="%{y:.4f}<extra>策略</extra>",
            ),
            row=1,
            col=1,
        )

        if cum_bench is not None:
            fig.add_trace(
                go.Scatter(
                    x=cum_bench.index,
                    y=cum_bench.values,
                    name="基准",
                    mode="lines",
                    line=dict(color="#1f77b4", width=1.2),
                    opacity=0.85,
                    hovertemplate="%{y:.4f}<extra>基准</extra>",
                ),
                row=1,
                col=1,
            )

        # 中图：持仓占比
        fig.add_trace(
            go.Scatter(
                x=pos_ratio.index,
                y=pos_ratio.values,
                name="持仓占比",
                mode="lines",
                line=dict(color="#2ca02c", width=1),
                fill="tozeroy",
                fillcolor="rgba(44,160,44,0.25)",
                hovertemplate="%{y:.1%}<extra>持仓</extra>",
            ),
            row=2,
            col=1,
        )

        # 下图：回撤
        fig.add_trace(
            go.Scatter(
                x=drawdown.index,
                y=drawdown.values,
                name="回撤",
                mode="lines",
                line=dict(color="#d62728", width=1),
                fill="tozeroy",
                fillcolor="rgba(214,39,40,0.25)",
                hovertemplate="%{y:.2%}<extra>回撤</extra>",
            ),
            row=3,
            col=1,
        )

        # 标出最大回撤那个点，并把"从哪天高点跌到哪天低点"一并写上，
        # 省得回撤归因时还要自己去翻日期
        mdd = float(drawdown.min())
        if mdd < 0:
            trough = drawdown.idxmin()
            before = cum_strategy.loc[:trough]
            peak_val = before.max()
            # 同一净值高点可能多次出现，取离谷底最近的那次作为回撤起点
            peak = before[before == peak_val].index[-1]
            fig.add_trace(
                go.Scatter(
                    x=[trough],
                    y=[mdd],
                    mode="markers",
                    marker=dict(color="#a32d2d", size=9, symbol="x"),
                    showlegend=False,
                    hoverinfo="skip",
                ),
                row=3,
                col=1,
            )
            # 标注用 layout annotation 而不是 trace 的 text：
            # 否则底部 rangeslider 缩略图里会重复渲染一遍这段文字
            fig.add_annotation(
                x=trough,
                y=mdd,
                xref="x3",
                yref="y3",
                text=(
                    f"最大回撤 {mdd:.2%}<br>"
                    f"{peak:%Y-%m-%d} → {trough:%Y-%m-%d}"
                ),
                showarrow=False,
                xanchor="right",
                yanchor="bottom",
                xshift=-6,
                yshift=4,
                font=dict(size=11, color="#a32d2d"),
                bgcolor="rgba(255,255,255,0.75)",
            )

        fig.update_layout(
            height=780,
            hovermode="x unified",
            template="plotly_white",
            dragmode="zoom",
            margin=dict(l=64, r=28, t=64, b=48),
            legend=dict(
                orientation="h",
                yanchor="bottom",
                y=1.015,
                xanchor="right",
                x=1,
            ),
            font=dict(
                family="Microsoft YaHei, SimHei, Arial, sans-serif",
                size=12,
            ),
        )

        fig.update_yaxes(title_text="净值", row=1, col=1)
        fig.update_yaxes(
            title_text="仓位", tickformat=".0%", range=[0, 1.05], row=2, col=1
        )
        fig.update_yaxes(title_text="回撤", tickformat=".0%", row=3, col=1)

        # 日期轴：刻度用纯数字（默认会显示 "Apr 2022" 这种英文月份），
        # 悬停必须精确到日——否则回撤分析根本对不上是哪一天。
        # 区间缩放到月内时，刻度自动改用 年-月-日。
        for row in (1, 2, 3):
            fig.update_xaxes(
                row=row,
                col=1,
                hoverformat="%Y-%m-%d",
                tickformat="%Y-%m",
                tickformatstops=[
                    dict(dtickrange=[None, 86400000], value="%Y-%m-%d"),
                    dict(dtickrange=[86400000, 2592000000], value="%Y-%m-%d"),
                    dict(dtickrange=[2592000000, None], value="%Y-%m"),
                ],
            )

        # 顶部快捷区间按钮（放在第一个子图左上角，避开 y 轴标题）
        fig.update_xaxes(
            rangeselector=dict(
                buttons=[
                    dict(count=1, label="1月", step="month", stepmode="backward"),
                    dict(count=3, label="3月", step="month", stepmode="backward"),
                    dict(count=6, label="6月", step="month", stepmode="backward"),
                    dict(count=1, label="今年", step="year", stepmode="todate"),
                    dict(step="all", label="全部"),
                ],
            ),
            row=1,
            col=1,
        )

        # 底部时间滑块
        fig.update_xaxes(
            rangeslider=dict(visible=True, thickness=0.055),
            row=3,
            col=1,
        )

        return fig

    @staticmethod
    def _plot_mpl(context):
        """matplotlib 静态版（回退路径，也是老版本行为）。"""
        import matplotlib.pyplot as plt
        import matplotlib.ticker as mticker

        # 配置中文字体（Windows: SimHei / Microsoft YaHei）
        plt.rcParams["font.sans-serif"] = ["SimHei", "Microsoft YaHei", "Arial Unicode MS"]
        plt.rcParams["axes.unicode_minus"] = False  # 负号正常显示

        cum_strategy, cum_bench, pos_ratio, drawdown = Performance._series(context)

        fig, axes = plt.subplots(3, 1, figsize=(12, 10),
                                 gridspec_kw={"height_ratios": [3, 1, 1]},
                                 sharex=True)

        # 上图：累计净值
        ax1 = axes[0]
        ax1.plot(cum_strategy.index, cum_strategy.values,
                 label="策略", color="#d62728", linewidth=1.5)
        if cum_bench is not None:
            ax1.plot(cum_bench.index, cum_bench.values,
                     label="基准", color="#1f77b4", linewidth=1.2, alpha=0.8)
        ax1.set_ylabel("累计净值")
        ax1.set_title("回测绩效")
        ax1.legend(loc="upper left")
        ax1.grid(True, alpha=0.3)
        ax1.axhline(y=1.0, color="grey", linestyle="--", linewidth=0.8)

        # 中图：持仓占比
        ax2 = axes[1]
        ax2.fill_between(pos_ratio.index, pos_ratio.values, 0,
                         color="#2ca02c", alpha=0.4)
        ax2.plot(pos_ratio.index, pos_ratio.values,
                 color="#2ca02c", linewidth=0.8)
        ax2.set_ylabel("持仓占比")
        ax2.set_ylim(-0.05, 1.05)
        ax2.yaxis.set_major_formatter(mticker.PercentFormatter(xmax=1.0))
        ax2.grid(True, alpha=0.3)

        # 下图：回撤曲线
        ax3 = axes[2]
        ax3.fill_between(drawdown.index, drawdown.values, 0,
                         color="#d62728", alpha=0.3)
        ax3.plot(drawdown.index, drawdown.values,
                 color="#d62728", linewidth=0.8)
        ax3.set_ylabel("回撤")
        ax3.set_xlabel("日期")
        ax3.yaxis.set_major_formatter(mticker.PercentFormatter(xmax=1.0))
        ax3.grid(True, alpha=0.3)

        plt.tight_layout()
        plt.show()

    @staticmethod
    def _show_table(context):
        """展示绩效指标表。"""
        indicators = context.performance.indicators

        # 指标名称中英文映射 + 格式化
        rows = [
            ("总收益率",      "roto",              "{:.2%}"),
            ("年化收益率",    "annual_return",     "{:.2%}"),
            ("CAGR",          "cagr",              "{:.2%}"),
            ("年化波动率",    "annual_volatility", "{:.2%}"),
            ("最大回撤",      "max_drawdown",      "{:.2%}"),
            ("夏普比率",      "sharpe",            "{:.4f}"),
            ("索提诺比率",    "sortino",           "{:.4f}"),
            ("卡尔玛比率",    "calmar",            "{:.4f}"),
            ("Omega",         "omega",             "{:.4f}"),
            ("Alpha",         "alpha",             "{:.4f}"),
            ("Beta",          "beta",              "{:.4f}"),
            ("信息比率",      "info_ratio",        "{:.4f}"),
            ("下行风险",      "downside_risk",     "{:.2%}"),
            ("R²",            "R2",                "{:.4f}"),
            ("SQN",           "sqn",               "{:.4f}"),
            ("交易次数",      "trade_num",         "{:.0f}"),
            ("胜率",          "win_ratio",         "{:.2%}"),
        ]

        col_name = []
        col_value = []
        for label, key, fmt in rows:
            val = indicators[key] if key in indicators else 0.0
            col_name.append(label)
            col_value.append(fmt.format(val))

        df_display = pd.DataFrame({"指标": col_name, "值": col_value})

        try:
            from IPython.display import display
            display(df_display.style.hide(axis="index").set_properties(
                **{"text-align": "left"}
            ))
        except ImportError:
            print(df_display.to_string(index=False))
