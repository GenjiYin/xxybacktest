"""指标登记。两个归因各有一张登记表,写法一样:一个函数加一行装饰器 = 一个指标。

    reg = Registry()
    @reg.indicator("总波动率与跟踪误差", "必须有")
    def f(a, b): ...            # 返回 pandas DataFrame

reg.run_all(a, b) 把登记过的指标按分层跑一遍,返回 {指标名: DataFrame}。
规则(契约第 7 点):每个指标返回 DataFrame,不返回字典或数字;指标缺数据就报错,不静默跳过;默认只跑"必须有"和"应该有"两层。"""
import pandas as pd

TIERS = ("必须有", "应该有", "可扩展")
DEFAULT_TIERS = ("必须有", "应该有")


class IndicatorError(RuntimeError):
    """某个指标算不出来。"""


class Registry:
    def __init__(self):
        self.items = {}          # {指标名: {"fn": 函数, "tier": 分层}}

    def indicator(self, name, tier):
        """装饰器:把一个函数登记成指标。参数 name 是指标名(同时是表的标题),tier 是分层("必须有"/"应该有"/"可扩展")。"""
        if tier not in TIERS:
            raise ValueError(f"分层必须是 {TIERS} 之一,收到 {tier!r}")

        def deco(f):
            self.items[name] = {"fn": f, "tier": tier}
            return f
        return deco

    def run_all(self, a, b, tiers=DEFAULT_TIERS):
        """跑登记过的指标。a、b 是指标函数的两个参数(波动归因是 risk、ctx;Brinson 是 res、ctx)。
        参数 tiers:要跑哪几层;只跑客户新加的就传 ("可扩展",)。
        返回 {指标名: DataFrame}。任何一个指标出错、或返回的不是 DataFrame,都直接报错,并写明是哪个指标。"""
        out = {}
        for name, m in self.items.items():
            if m["tier"] not in tiers:
                continue
            try:
                v = m["fn"](a, b)
            except Exception as e:
                raise IndicatorError(f"指标「{name}」算不出来:{type(e).__name__}: {e}") from e
            if not isinstance(v, pd.DataFrame):
                raise IndicatorError(f"指标「{name}」返回了 {type(v).__name__},必须返回 DataFrame")
            out[name] = v
        return out
