"""两个归因共用的部分:平台数据读取(data)、输入校验(validate)、指标登记(registry)、结果对象(result)、回测结果取数(perf)。"""
from .perf import inputs_from_perf
from .registry import IndicatorError, Registry
from .result import AttributionResult, ReconciliationError
from .validate import InputError

__all__ = ["inputs_from_perf", "IndicatorError", "Registry", "AttributionResult", "ReconciliationError", "InputError"]
