"""行业名称(本地版)。本地 exposure 表用的就是 31 个申万一级行业的中文列名。
没有行业的股票(哑变量全为 0)放进"未分类",计算层要求每只股票恰好属于一个行业。"""
from ..local.factors import INDUSTRY_KEYS

INDUSTRY = {k: k for k in INDUSTRY_KEYS}      # 列名 -> 显示名(本地两者相同)

UNCLASSIFIED = "未分类"
KEYS = list(INDUSTRY) + [UNCLASSIFIED]                       # 行业顺序,第 K 列是"未分类",和 G 矩阵的列一致
NAMES = [INDUSTRY.get(k, k) for k in KEYS]                   # 对应的中文名
