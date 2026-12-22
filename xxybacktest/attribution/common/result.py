"""入口函数的返回值。"""
from dataclasses import dataclass, field


class ReconciliationError(AssertionError):
    """对账没过:各部分加起来不等于总数。入口函数每次都会对账,没过就报错,不返回结果。"""


@dataclass
class AttributionResult:
    """一次归因的结果。
    tables    {指标名: DataFrame}。每个指标一张表,形状和列的含义见各指标函数的说明
    meta      dict。区间、基准、采样日、对账结果,以及 "口径说明"(list[str],展示层原样显示)
    warnings  list[str]。不影响结果、但调用方应该知道的事(例如缺特异风险的权重超过阈值)"""
    tables: dict
    meta: dict
    warnings: list = field(default_factory=list)

    def __getitem__(self, name):
        return self.tables[name]

    def __contains__(self, name):
        return name in self.tables
