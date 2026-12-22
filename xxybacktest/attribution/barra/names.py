"""因子名和中文名(本地版)。

原版用的是 cerm1/Barra 的因子代码(SIZE、BETA、AGRIFOREST……),本地数据的因子是
10 个 z_ 开头的风格因子 + 31 个申万一级行业中文列,清单统一放在 local/factors.py。
行业因子是 0/1 哑变量,不在 STYLE 里就算行业。
"""
from ..local.factors import INDUSTRY_CN, STYLE_CN, STYLE_KEYS

STYLE = STYLE_CN
INDUSTRY = INDUSTRY_CN
FACTOR_CN = {**STYLE, **INDUSTRY}
STYLE_KEYS = list(STYLE_KEYS)
