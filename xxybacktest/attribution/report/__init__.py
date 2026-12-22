"""绩效归因报告:从回测持仓一行出图和解读。入口 run_report;分步用 build_inputs 取指标表、AttrReport 画图。"""
from .api import run_report
from .inputs import build_inputs
from .report import AttrReport
from .text import THRESHOLDS

__all__ = ["run_report", "build_inputs", "AttrReport", "THRESHOLDS"]
