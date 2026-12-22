# -*- coding: utf-8 -*-
"""
config —— 全局数据路径：init() 设一次，后面不用再传 data_path

用法:
    import xxybacktest as xb
    xb.init(r"D:/Desktop/最新回测框架/data")

    ctx = xb.run_backtest(initialize, handle_data, "2019-04-30", "2026-12-08")
    ls  = xb.list_strategies()

路径解析优先级（高 → 低）:
    显式传入的 data_path > init() 设置的全局路径 > 环境变量 > "./data"
环境变量依次读 XXY_DATA_PATH、XXY_DATA、XXYDB_PATH。
"""

from __future__ import annotations

import os
from pathlib import Path

DEFAULT_DATA_PATH = "./data"
_ENV_KEYS = ("XXY_DATA_PATH", "XXY_DATA", "XXYDB_PATH")

_data_path = None


def init(data_path=None, *, check=True):
    """设置全局数据目录，之后 run_backtest / 策略库 / 归因 / 因子分析都不必再传 data_path。

    参数:
        data_path: 数据目录（xxydb 根目录），str 或 Path
        check:     True 时校验目录存在，路径写错立刻报错

    返回:
        str — 规范化后的绝对路径
    """
    global _data_path
    if data_path is None or not str(data_path).strip():
        raise ValueError("init(data_path) 需要传入数据目录路径")
    p = Path(data_path).expanduser()
    if check and not p.is_dir():
        raise FileNotFoundError(f"数据目录不存在: {p}")
    _data_path = str(p.resolve())
    return _data_path


def get_data_path():
    """返回 init() 设置的全局路径；没设过返回 None。"""
    return _data_path


def resolve_data_path(data_path=None):
    """统一解析数据路径：显式传参 > init() > 环境变量 > './data'。"""
    if data_path is not None and str(data_path).strip():
        return str(data_path)
    if _data_path:
        return _data_path
    for key in _ENV_KEYS:
        v = os.environ.get(key)
        if v:
            return v
    return DEFAULT_DATA_PATH


def reset():
    """清空全局路径（测试用）。"""
    global _data_path
    _data_path = None
