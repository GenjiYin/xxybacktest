# -*- coding: utf-8 -*-
"""
store —— 策略库三张表的读写层（xxydb.write_data / query）

表结构（都建在 data_path 下，由 xxydb 管理，可直接 SQL 查询）::

    strat_code   策略定义 + 代码快照   1 行 / (strategy_id, code_hash)   不分区
    strat_runs   绩效指标 + 配置       1 行 / run_id                     不分区
    strat_nav    净值序列              1 行 / (run_id, date)             按年分区

写入一律 rewrite=False（增量合并去重）：
  - strat_nav 按年分区，同一年里放着多个 run 的数据，rewrite=True 会整年覆盖，
    把别的 run 冲掉，所以只能用增量合并；
  - strat_code 按 (strategy_id, code_hash) 去重，同一版代码重复保存不会多出行。
"""

import hashlib
import json
import uuid
from datetime import datetime

import pandas as pd

CODE_TABLE = "strat_code"
RUNS_TABLE = "strat_runs"
NAV_TABLE = "strat_nav"

# 三张表的列顺序（同时用于空表兜底，保证查询端列稳定）
CODE_COLUMNS = [
    "strategy_id", "code_hash", "name", "family", "status",
    "code_text", "source", "created_at",
]

RUN_COLUMNS = [
    "run_id", "strategy_id", "code_hash", "name", "family", "status", "tag",
    "source", "params_json",
    "start_date", "end_date", "n_days", "capital", "benchmark",
    "open_tax", "close_tax", "open_commission", "close_commission",
    "min_commission", "slip", "sliptype",
    "total_return", "annual_return", "annual_volatility", "sharpe", "sortino",
    "calmar", "max_drawdown", "alpha", "beta", "info_ratio", "win_ratio",
    "trade_num", "sqn", "n_orders", "n_rejected", "turnover_ann",
    "run_at",
]

NAV_COLUMNS = [
    "run_id", "strategy_id", "date", "nav", "bench_nav", "drawdown", "exposure",
]

# 字段中文说明（只写关键列，其余自动推断）
_CODE_SCHEMA = {
    "strategy_id": {"desc": "策略 ID"},
    "code_hash": {"desc": "代码文本 sha256 前 12 位（按版本去重）"},
    "name": {"desc": "策略名称"},
    "family": {"desc": "策略族（变体共用）"},
    "status": {"desc": "状态：research / candidate / live"},
    "code_text": {"desc": "代码快照（initialize + handle_data 源码）"},
    "source": {"desc": "策略来源链接/说明"},
    "created_at": {"desc": "该代码版本首次入库时间"},
}

_RUNS_SCHEMA = {
    "run_id": {"desc": "回测运行 ID"},
    "strategy_id": {"desc": "策略 ID"},
    "code_hash": {"desc": "对应 strat_code.code_hash"},
    "params_json": {"desc": "本次回测参数（JSON）"},
    "start_date": {"desc": "实际回测起始日"},
    "end_date": {"desc": "实际回测结束日"},
    "total_return": {"desc": "累计收益（roto）"},
    "annual_return": {"desc": "年化收益"},
    "annual_volatility": {"desc": "年化波动"},
    "sharpe": {"desc": "夏普比率"},
    "max_drawdown": {"desc": "最大回撤（负值，与 ctx.performance.indicators 一致）"},
    "info_ratio": {"desc": "信息比率"},
    "turnover_ann": {"desc": "年化换手（成交额/2/平均权益/年数）"},
    "run_at": {"desc": "回测落库时间"},
}

_NAV_SCHEMA = {
    "run_id": {"desc": "回测运行 ID"},
    "date": {"desc": "交易日"},
    "nav": {"desc": "策略累计净值（首日 = 1 + 首日收益）"},
    "bench_nav": {"desc": "基准累计净值"},
    "drawdown": {"desc": "回撤（<=0）"},
    "exposure": {"desc": "持仓市值占比"},
}


def new_run_id(prefix: str = "run") -> str:
    """生成回测运行 ID：run_YYYYMMDD_HHMMSS_xxxxxx"""
    return f"{prefix}_{datetime.now():%Y%m%d_%H%M%S}_{uuid.uuid4().hex[:6]}"


def hash_code(code_text: str) -> str:
    """代码文本 -> 12 位 hash；空代码返回固定占位。"""
    if not code_text:
        return "0" * 12
    return hashlib.sha256(code_text.encode("utf-8")).hexdigest()[:12]


def to_json(obj) -> str:
    """参数等任意对象 -> JSON 字符串（None -> 空串）。"""
    if obj is None:
        return ""
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, default=str)


def sql_str(value) -> str:
    """安全拼 SQL 字符串字面量（单引号转义）。"""
    return "'" + str(value).replace("'", "''") + "'"


# ==============================================================================
# 写
# ==============================================================================
def write_code(db, row: dict):
    """写策略代码快照表（按 strategy_id + code_hash 去重）。"""
    df = pd.DataFrame([{c: row.get(c) for c in CODE_COLUMNS}])
    db.write_data(
        df, id=CODE_TABLE, date_col="created_at",
        partitioning=None, unique_together=["strategy_id", "code_hash"],
        rewrite=False, schema=_CODE_SCHEMA,
    )


def write_run(db, row: dict):
    """写一次回测的指标行（按 run_id 去重）。"""
    df = pd.DataFrame([{c: row.get(c) for c in RUN_COLUMNS}])
    db.write_data(
        df, id=RUNS_TABLE, date_col="run_at",
        partitioning=None, unique_together=["run_id"],
        rewrite=False, schema=_RUNS_SCHEMA,
    )


def write_nav(db, nav_df: pd.DataFrame):
    """写净值序列（长表，按 run_id + date 去重，按年分区）。"""
    df = nav_df.reindex(columns=NAV_COLUMNS).copy()
    db.write_data(
        df, id=NAV_TABLE, date_col="date",
        partitioning="年", unique_together=["run_id", "date"],
        rewrite=False, schema=_NAV_SCHEMA,
    )


# ==============================================================================
# 读
# ==============================================================================
def read_runs(db) -> pd.DataFrame:
    """读全部回测记录；表还不存在时返回空表。"""
    try:
        return db.query(f"SELECT * FROM {RUNS_TABLE}").df()
    except Exception:
        return pd.DataFrame(columns=RUN_COLUMNS)


def read_nav(db, run_id: str) -> pd.DataFrame:
    df = db.query(
        f"SELECT * FROM {NAV_TABLE} WHERE run_id = {sql_str(run_id)} ORDER BY date"
    ).df()
    return df


def read_code(db, strategy_id: str, code_hash: str) -> str:
    df = db.query(
        f"SELECT code_text FROM {CODE_TABLE} "
        f"WHERE strategy_id = {sql_str(strategy_id)} AND code_hash = {sql_str(code_hash)}"
    ).df()
    if df.empty:
        return ""
    return df["code_text"].iloc[0] or ""


def latest_run_id(db, strategy_id: str):
    """某策略最近一次回测的 run_id；没有则返回 None。"""
    try:
        df = db.query(
            f"SELECT run_id FROM {RUNS_TABLE} WHERE strategy_id = {sql_str(strategy_id)} "
            f"ORDER BY run_at DESC LIMIT 1"
        ).df()
    except Exception:  # 表还不存在
        return None
    if df.empty:
        return None
    return df["run_id"].iloc[0]
