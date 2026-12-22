# -*- coding: utf-8 -*-
"""
api —— 策略库对外接口：save_strategy / list_strategies / load_nav / get_code

一次回测跑完，把 ctx 交给 save_strategy，指定 data_path，就把三样东西落进 xxydb：
代码快照（strat_code）、绩效指标（strat_runs）、净值序列（strat_nav）。
"""

import numpy as np
import pandas as pd

from . import store


# ==============================================================================
# 内部工具
# ==============================================================================
def _resolve_data_path(ctx, data_path):
    """路径优先级：显式传入 > ctx 记录的回测路径 > init() 全局路径 > 环境变量 > ./data。"""
    if data_path:
        return str(data_path)
    try:
        p = ctx.data.data_path
    except AttributeError:
        p = None
    if p:
        return str(p)
    from ..config import resolve_data_path

    return resolve_data_path()


def _resolve_code(ctx, code, code_path):
    """代码来源优先级：code= > code_path= > ctx 里记录的回调源码。"""
    if code is not None:
        return code
    if code_path:
        with open(code_path, encoding="utf-8") as f:
            return f.read()
    src = None
    try:
        src = ctx.get("_strategy_source")
    except Exception:
        src = getattr(ctx, "_strategy_source", None)
    return src or ""


def _returns_series(ctx) -> pd.Series:
    """策略日收益序列（pd.Series，DatetimeIndex）。"""
    r = ctx.performance.returns
    if isinstance(r, pd.Series):
        s = r.astype(float).copy()
        s.index = pd.to_datetime(s.index)
        return s.sort_index()
    # 兜底：analyse 之前的原始净值比列表 [[date, ratio], ...]
    raw = pd.DataFrame(list(r), columns=["date", "ratio"])
    raw["date"] = pd.to_datetime(raw["date"])
    s = raw.set_index("date")["ratio"].astype(float) - 1
    return s.sort_index()


def _bench_returns_series(ctx, index):
    """基准日收益序列，对齐到策略日期；没有基准返回 None。"""
    b = ctx.performance.bench_returns
    if b is None:
        return None
    if not isinstance(b, pd.Series):
        b = pd.Series(b)
    if len(b) == 0:
        return None
    b = b.astype(float).copy()
    b.index = pd.to_datetime(b.index)
    b = b[~b.index.duplicated(keep="last")].sort_index()
    return b.reindex(index).fillna(0.0)


def _exposure_series(ctx, index) -> pd.Series:
    """持仓市值占比序列，对齐到策略日期。"""
    raw = ctx.performance.position_ratio
    if raw is None or len(raw) == 0:
        return pd.Series(0.0, index=index)
    df = pd.DataFrame(list(raw), columns=["date", "ratio"])
    df["date"] = pd.to_datetime(df["date"])
    s = df.set_index("date")["ratio"].astype(float)
    s = s[~s.index.duplicated(keep="last")].sort_index()
    return s.reindex(index).ffill().fillna(0.0)


def _orders_frame(ctx) -> pd.DataFrame:
    """订单表；回测未结束时 ctx.order 还是函数，按空表处理。"""
    o = getattr(ctx, "order", None)
    if isinstance(o, pd.DataFrame):
        return o
    return pd.DataFrame(columns=["date", "instrument", "volume", "side", "status", "price", "cost"])


def _build_nav(ctx, returns: pd.Series) -> pd.DataFrame:
    """由收益序列拼出净值长表：date / nav / bench_nav / drawdown / exposure。"""
    idx = returns.index
    nav = (1.0 + returns).cumprod()
    bench = _bench_returns_series(ctx, idx)
    bench_nav = (1.0 + bench).cumprod() if bench is not None else pd.Series(np.nan, index=idx)
    drawdown = nav / nav.cummax() - 1.0
    exposure = _exposure_series(ctx, idx)
    return pd.DataFrame({
        "date": idx.strftime("%Y-%m-%d"),
        "nav": nav.to_numpy(dtype=float),
        "bench_nav": bench_nav.to_numpy(dtype=float),
        "drawdown": drawdown.to_numpy(dtype=float),
        "exposure": exposure.to_numpy(dtype=float),
    })


def _build_run_row(ctx, *, run_id, strategy_id, code_hash, name, family, status,
                   tag, source, params, returns, nav_df):
    """从 ctx 提取标量指标 + 配置，组装 strat_runs 的一行。"""
    ind = dict(ctx.performance.indicators or {})
    orders = _orders_frame(ctx)
    n_orders = int(len(orders))
    filled = orders[orders["status"] == "filled"] if n_orders else orders
    n_rejected = n_orders - int(len(filled))

    capital = float(ctx.portfolio.starting_cash or 0.0)
    nav = nav_df["nav"].to_numpy(dtype=float)
    years = len(returns) / 252.0
    avg_equity = float(nav.mean()) * capital if len(nav) else 0.0
    if n_orders and len(filled):
        traded = float((filled["volume"].abs() * filled["price"]).sum())
    else:
        traded = 0.0
    turnover_ann = traded / 2.0 / avg_equity / years if avg_equity > 0 and years > 0 else 0.0

    def _ind(key, default=0.0):
        v = ind.get(key, default)
        try:
            v = float(v)
        except (TypeError, ValueError):
            return default
        return default if (np.isnan(v) or np.isinf(v)) else v

    acct = ctx.account
    trade = ctx.trade
    return {
        "run_id": run_id,
        "strategy_id": strategy_id,
        "code_hash": code_hash,
        "name": name or strategy_id,
        "family": family or "",
        "status": status or "research",
        "tag": tag or "",
        "source": source or "",
        "params_json": store.to_json(params),
        "start_date": returns.index[0].strftime("%Y-%m-%d") if len(returns) else "",
        "end_date": returns.index[-1].strftime("%Y-%m-%d") if len(returns) else "",
        "n_days": int(len(returns)),
        "capital": capital,
        "benchmark": str(getattr(trade, "benchmark", "") or ""),
        "open_tax": float(getattr(acct, "open_tax", 0.0) or 0.0),
        "close_tax": float(getattr(acct, "close_tax", 0.0) or 0.0),
        "open_commission": float(getattr(acct, "open_commission", 0.0) or 0.0),
        "close_commission": float(getattr(acct, "close_commission", 0.0) or 0.0),
        "min_commission": float(getattr(acct, "min_commission", 0.0) or 0.0),
        "slip": float(getattr(trade, "slip", 0.0) or 0.0),
        "sliptype": str(getattr(trade, "sliptype", "") or ""),
        "total_return": _ind("roto", float(nav[-1] - 1.0) if len(nav) else 0.0),
        "annual_return": _ind("annual_return"),
        "annual_volatility": _ind("annual_volatility"),
        "sharpe": _ind("sharpe"),
        "sortino": _ind("sortino"),
        "calmar": _ind("calmar"),
        "max_drawdown": _ind("max_drawdown"),
        "alpha": _ind("alpha"),
        "beta": _ind("beta"),
        "info_ratio": _ind("info_ratio"),
        "win_ratio": _ind("win_ratio"),
        "trade_num": int(ind.get("trade_num", 0) or 0),
        "sqn": _ind("sqn"),
        "n_orders": n_orders,
        "n_rejected": n_rejected,
        "turnover_ann": float(turnover_ann),
        # 带微秒，保证同一秒内连续保存多次也能按 run_at 排出先后
        "run_at": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S.%f"),
    }


# ==============================================================================
# 对外接口
# ==============================================================================
def save_strategy(ctx, data_path=None, *, strategy_id=None, name=None, params=None,
                  family=None, status="research", source=None, code=None,
                  code_path=None, tag=None, run_id=None) -> str:
    """把一次回测的 ctx 落进策略库（xxydb 三张表），返回 run_id。

    参数
    ----
    ctx : run_backtest 的返回值
    data_path : xxydb 数据目录；不传则用 ctx 里记录的回测数据路径
    strategy_id : 策略 ID（同一策略多次回测用同一个 ID）；默认取 ctx.trade.strategy，再不行用 "unnamed"
    name : 策略名称（中文名）
    params : 本次回测参数 dict（存成 params_json）
    family : 策略族，变体共用（如 "红利"）
    status : research / candidate / live
    source : 策略来源链接或说明
    code : 直接传代码文本；不传时依次用 code_path、ctx 里记录的回调源码
    code_path : 策略 .py 文件路径（读文件做代码快照）
    tag : 本次运行的标签（如 "baseline"、"hold80"）
    run_id : 自定义 run_id；不传自动生成 run_YYYYMMDD_HHMMSS_xxxxxx

    写入内容
    --------
    strat_code  代码快照，按 (strategy_id, code_hash) 去重，代码没变不会多出行
    strat_runs  本次回测的指标 + 配置，按 run_id 去重
    strat_nav   净值序列（date / nav / bench_nav / drawdown / exposure），按年分区

    注意
    ----
    - 代码快照取自 ctx 里记录的 initialize / handle_data 源码；在 notebook 单元里定义的
      回调取不到源码，此时请显式传 code= 或 code_path=，否则 code_text 为空。
    - 保存的是回测结束后的 ctx（已跑完 Performance.analyse），不要在回测中途调用。
    """
    from xxydb import xxydb

    data_path = _resolve_data_path(ctx, data_path)
    strategy_id = strategy_id or str(getattr(ctx.trade, "strategy", "") or "").strip() or "unnamed"

    code_text = _resolve_code(ctx, code, code_path).replace("\r\n", "\n").strip()
    if not code_text:
        print("[提示] 未取到策略代码（回调可能定义在 notebook 单元里），"
              "代码快照将为空；需要留档请显式传 code= 或 code_path=")
    code_hash = store.hash_code(code_text)

    returns = _returns_series(ctx)
    if len(returns) == 0:
        raise ValueError("ctx 里没有收益序列，无法保存策略（回测是否正常跑完？）")
    nav_df = _build_nav(ctx, returns)
    nav_df.insert(0, "strategy_id", strategy_id)
    nav_df.insert(0, "run_id", run_id or store.new_run_id())
    run_id = nav_df["run_id"].iloc[0]

    code_row = {
        "strategy_id": strategy_id,
        "code_hash": code_hash,
        "name": name or strategy_id,
        "family": family or "",
        "status": status or "research",
        "code_text": code_text,
        "source": source or "",
        "created_at": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    run_row = _build_run_row(
        ctx, run_id=run_id, strategy_id=strategy_id, code_hash=code_hash,
        name=name, family=family, status=status, tag=tag, source=source,
        params=params, returns=returns, nav_df=nav_df,
    )

    with xxydb(path=data_path) as db:
        store.write_code(db, code_row)
        store.write_run(db, run_row)
        store.write_nav(db, nav_df)

    return run_id


def list_strategies(data_path=None, strategy_id=None, latest_only=True) -> pd.DataFrame:
    """列出策略库里的回测记录。

    latest_only=True  每个策略只留最近一次回测（看当前水平/排行榜）
    latest_only=False 返回全部 run（看迭代历史）
    data_path 不传时用 init() 设的全局路径
    """
    from xxydb import xxydb
    from ..config import resolve_data_path

    with xxydb(path=resolve_data_path(data_path)) as db:
        runs = store.read_runs(db)
    if runs.empty:
        return runs
    if strategy_id:
        runs = runs[runs["strategy_id"] == strategy_id].copy()
    runs = runs.sort_values(["run_at", "run_id"]).reset_index(drop=True)
    if latest_only:
        runs = runs.groupby("strategy_id", as_index=False).tail(1)
    return runs.sort_values("run_at", ascending=False).reset_index(drop=True)


def load_nav(data_path=None, run_id=None, strategy_id=None) -> pd.DataFrame:
    """读某次回测的净值序列（date / nav / bench_nav / drawdown / exposure）。

    run_id 不传时，取该 strategy_id 最近一次回测；data_path 不传用 init() 的全局路径。
    """
    from xxydb import xxydb
    from ..config import resolve_data_path

    if run_id is None:
        if not strategy_id:
            raise ValueError("run_id 和 strategy_id 至少传一个")
    with xxydb(path=resolve_data_path(data_path)) as db:
        if run_id is None:
            run_id = store.latest_run_id(db, strategy_id)
            if run_id is None:
                raise KeyError(f"策略库里没有策略 {strategy_id!r} 的回测记录")
        return store.read_nav(db, run_id)


def get_code(data_path=None, strategy_id=None, code_hash=None, run_id=None) -> str:
    """取代码快照。

    优先级：code_hash > run_id > strategy_id（取该策略最近一次回测对应的代码版本）。
    data_path 不传用 init() 的全局路径。
    """
    from xxydb import xxydb
    from ..config import resolve_data_path

    with xxydb(path=resolve_data_path(data_path)) as db:
        if code_hash is None:
            try:
                if run_id is not None:
                    df = db.query(
                        f"SELECT strategy_id, code_hash FROM {store.RUNS_TABLE} "
                        f"WHERE run_id = {store.sql_str(run_id)}"
                    ).df()
                elif strategy_id:
                    df = db.query(
                        f"SELECT strategy_id, code_hash FROM {store.RUNS_TABLE} "
                        f"WHERE strategy_id = {store.sql_str(strategy_id)} "
                        f"ORDER BY run_at DESC LIMIT 1"
                    ).df()
                else:
                    raise ValueError("strategy_id / code_hash / run_id 至少传一个")
            except ValueError:
                raise
            except Exception:  # 表还不存在
                df = pd.DataFrame()
            if df.empty:
                raise KeyError("策略库里找不到对应的回测记录")
            strategy_id = df["strategy_id"].iloc[0]
            code_hash = df["code_hash"].iloc[0]
        elif strategy_id is None:
            try:
                df = db.query(
                    f"SELECT DISTINCT strategy_id FROM {store.CODE_TABLE} "
                    f"WHERE code_hash = {store.sql_str(code_hash)}"
                ).df()
            except Exception:  # 表还不存在
                df = pd.DataFrame()
            if df.empty:
                raise KeyError("策略库里找不到对应的代码版本")
            strategy_id = df["strategy_id"].iloc[0]
        return store.read_code(db, strategy_id, code_hash)
